"""One PDF page of an item as a PNG behind a presigned URL (for MCP and agents)."""

import asyncio
import hashlib
from dataclasses import dataclass
from uuid import UUID

from app.modules.library.application.catalogue.common import (
    anonymous_cards,
    load_visible,
)
from app.modules.library.application.catalogue.cover_extract import render_pdf_page
from app.modules.library.domain.access import can_read_content
from app.modules.library.domain.entities import ItemFile
from app.modules.library.domain.enums import FileFormat, ItemKind
from app.modules.library.domain.errors import (
    ItemNotFoundError,
    NotSupportedError,
    PageOutOfRangeError,
    PageRenderUnsupportedError,
)
from app.modules.library.ports.page_render_cache import CachedRender, PageRenderCache
from app.modules.library.ports.unit_of_work import UowFactory
from app.settings import LibrarySettings
from app.shared.actor import Actor
from app.shared.contracts.files import FilePurpose, FilesApi, FileScope

MIN_WIDTH = 256
MAX_WIDTH = 2048
DEFAULT_WIDTH = 1024
PNG = "image/png"
CACHE_DAYS = 7


@dataclass(frozen=True, slots=True)
class PageRenderView:
    """A rendered page: where to fetch the image and how big it is."""

    item_id: UUID
    file_id: UUID
    page: int
    page_count: int
    width: int
    height: int
    content_type: str
    url: str
    byte_size: int


class RenderItemPage:
    """Render one page of a readable PDF; repeated calls only presign the cache."""

    def __init__(
        self,
        *,
        uow_factory: UowFactory,
        files: FilesApi,
        cache: PageRenderCache,
        settings: LibrarySettings,
    ) -> None:
        """Store the collaborators."""
        self.uow_factory = uow_factory
        self.files = files
        self.cache = cache
        self.settings = settings

    async def execute(
        self,
        actor: Actor | None,
        item_id: UUID,
        *,
        page: int,
        file_id: UUID | None = None,
        width: int = DEFAULT_WIDTH,
    ) -> PageRenderView:
        """Page `page` (1-based) at `width` pixels (clamped 256 to 2048)."""
        width = max(MIN_WIDTH, min(width, MAX_WIDTH))
        cards = anonymous_cards(self.settings)
        async with self.uow_factory() as uow:
            item = await load_visible(uow, str(item_id), actor, cards=cards)
            if item.kind is ItemKind.EXTERNAL:
                raise NotSupportedError(support_details="external items have no files")
            stored = item.file(file_id) if file_id else item.primary_file
            if stored is None or not can_read_content(
                item, actor, anonymous_cards=cards
            ):
                raise ItemNotFoundError(support_details="content is not readable")
        if stored.format is not FileFormat.PDF:
            raise PageRenderUnsupportedError(support_details=stored.format.value)
        if page < 1 or (stored.pages is not None and page > stored.pages):
            raise PageOutOfRangeError(params={"page": page})
        key = await self._key(item_id, stored, page, width)
        cached = await self.cache.get(key)
        if cached is not None and await self.files.get(cached.file_id) is not None:
            return await self._view(item_id, stored, page, cached)
        cached = await self._render(item_id, stored, page, width)
        await self.cache.put(key, cached)
        return await self._view(item_id, stored, page, cached)

    async def _key(self, item_id: UUID, stored: ItemFile, page: int, width: int) -> str:
        version = stored.sha256 or await self.files.sha256(stored.file_id) or ""
        digest = hashlib.sha256(version.encode()).hexdigest()[:16]
        return f"{item_id}:{stored.file_id}:{digest}:{page}:{width}"

    async def _render(
        self, item_id: UUID, stored: ItemFile, page: int, width: int
    ) -> CachedRender:
        ref = await self.files.get(stored.file_id)
        if ref is None:
            raise ItemNotFoundError(support_details=f"no file {stored.file_id}")
        data = await self.files.read_bytes(stored.file_id)
        count, rendered = await asyncio.to_thread(render_pdf_page, data, page, width)
        if rendered is None:
            raise PageOutOfRangeError(params={"page": page, "pages": count})
        image, w, h = rendered
        saved = await self.files.store_bytes(
            owner_id=ref.owner_id,
            scope=FileScope.LIBRARY,
            purpose=FilePurpose.LIBRARY_COVER,
            name=f"{item_id}-p{page}-w{width}.png",
            data=image,
            expires_days=CACHE_DAYS,
        )
        return CachedRender(saved.id, count, w, h, PNG, len(image))

    async def _view(
        self, item_id: UUID, stored: ItemFile, page: int, cached: CachedRender
    ) -> PageRenderView:
        url = await self.files.download_url(
            cached.file_id, inline=True, ttl_seconds=self.settings.reader_url_seconds
        )
        return PageRenderView(
            item_id=item_id,
            file_id=stored.file_id,
            page=page,
            page_count=cached.page_count,
            width=cached.width,
            height=cached.height,
            content_type=cached.content_type,
            url=url,
            byte_size=cached.byte_size,
        )
