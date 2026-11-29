"""RenderItemPage: a PDF page as a cached PNG, behind the GetItemText visibility."""

import io
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from app.modules.library.application.catalogue import render_page as module
from app.modules.library.application.catalogue.render_page import RenderItemPage
from app.modules.library.domain.entities import Item, ItemFile
from app.modules.library.domain.enums import (
    FileFormat,
    ItemKind,
    ItemLanguage,
    ItemStatus,
    ItemType,
    Visibility,
)
from app.modules.library.domain.errors import (
    ItemNotFoundError,
    PageOutOfRangeError,
    PageRenderUnsupportedError,
)
from app.modules.library.ports.page_render_cache import CachedRender
from app.settings import LibrarySettings
from app.shared.actor import Actor, Role
from app.shared.ids import new_id
from tests.fakes.library.files import FakeFilesApi

import pytest
from PIL import Image

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def make_pdf(pages: int) -> bytes:
    """A small PDF with `pages` blank pages."""
    out = io.BytesIO()
    first = Image.new("RGB", (200, 300), "white")
    rest = [Image.new("RGB", (200, 300), "white") for _ in range(pages - 1)]
    first.save(out, format="PDF", save_all=True, append_images=rest)
    return out.getvalue()


class MemoryCache:
    """Dict-backed render cache."""

    def __init__(self) -> None:
        self.data: dict[str, CachedRender] = {}

    async def get(self, key: str) -> CachedRender | None:
        return self.data.get(key)

    async def put(self, key: str, render: CachedRender) -> None:
        self.data[key] = render


class StubUow:
    """A unit of work that knows one item."""

    def __init__(self, item: Item) -> None:
        self.items = SimpleNamespace(get=self._get, get_by_slug=self._get)
        self.item = item

    async def _get(self, _ref: Any) -> Item:
        return self.item

    async def __aenter__(self) -> "StubUow":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class Setup:
    """An item with one PDF file, the use case and its fakes."""

    def __init__(
        self,
        *,
        fmt: FileFormat = FileFormat.PDF,
        visibility: Visibility = Visibility.LYCEUM,
        pages: int = 3,
    ) -> None:
        self.files = FakeFilesApi()
        self.cache = MemoryCache()
        owner = new_id()
        file_id = self.files.add_file(owner_id=owner, data=make_pdf(pages))
        item_id = new_id()
        self.item = Item(
            id=item_id,
            slug="s",
            kind=ItemKind.BOOK,
            type=ItemType.TEXTBOOK,
            title="T",
            language=ItemLanguage.EN,
            status=ItemStatus.PUBLISHED,
            visibility=visibility,
            created_at=NOW,
            updated_at=NOW,
            files=[
                ItemFile(item_id, file_id, fmt, 10, is_primary=True, sha256="ab" * 32)
            ],
        )
        uow = StubUow(self.item)
        self.use_case = RenderItemPage(
            uow_factory=lambda: uow,  # type: ignore[arg-type, return-value]
            files=self.files,
            cache=self.cache,
            settings=LibrarySettings(),
        )
        self.student = Actor(user_id=new_id(), roles=frozenset({Role.STUDENT}))


def stored_count(setup: Setup) -> int:
    """Files stored beyond the source PDF."""
    return len(setup.files.files) - 1


async def test_renders_page_one_of_a_pdf() -> None:
    setup = Setup()

    view = await setup.use_case.execute(setup.student, setup.item.id, page=1, width=300)

    assert (view.page, view.page_count, view.width) == (1, 3, 300)
    assert view.height == 450
    assert view.content_type == "image/png"
    assert view.byte_size > 0
    assert setup.files.urls[-1][1] == LibrarySettings().reader_url_seconds
    assert stored_count(setup) == 1


async def test_width_is_clamped() -> None:
    setup = Setup()

    low = await setup.use_case.execute(setup.student, setup.item.id, page=1, width=10)
    high = await setup.use_case.execute(
        setup.student, setup.item.id, page=1, width=9999
    )

    assert (low.width, high.width) == (module.MIN_WIDTH, module.MAX_WIDTH)


async def test_cache_hit_does_not_render_again(monkeypatch: pytest.MonkeyPatch) -> None:
    setup = Setup()
    first = await setup.use_case.execute(setup.student, setup.item.id, page=2)

    def boom(*_: object) -> None:
        raise AssertionError("rendered twice")

    monkeypatch.setattr(module, "render_pdf_page", boom)
    second = await setup.use_case.execute(setup.student, setup.item.id, page=2)

    assert second == first
    assert stored_count(setup) == 1


async def test_hidden_item_is_refused() -> None:
    setup = Setup(visibility=Visibility.HIDDEN)

    with pytest.raises(ItemNotFoundError):
        await setup.use_case.execute(setup.student, setup.item.id, page=1)
    assert stored_count(setup) == 0


async def test_page_out_of_range() -> None:
    setup = Setup(pages=2)

    with pytest.raises(PageOutOfRangeError):
        await setup.use_case.execute(setup.student, setup.item.id, page=3)
    with pytest.raises(PageOutOfRangeError):
        await setup.use_case.execute(setup.student, setup.item.id, page=0)


async def test_non_pdf_is_not_rendered() -> None:
    setup = Setup(fmt=FileFormat.EPUB)

    with pytest.raises(PageRenderUnsupportedError):
        await setup.use_case.execute(setup.student, setup.item.id, page=1)
