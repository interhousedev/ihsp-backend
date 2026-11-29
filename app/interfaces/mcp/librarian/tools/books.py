"""Librarian book tools: the book table, the editor, files, status and backfills.

Each tool calls the use case of the matching `/v1/manage/library` route with the
caller as actor, so the rules are the ones of the librarian pages.
"""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.http.v1.library.catalogue.schemas_catalogue import (
    BookInputBody,
    BookPatchBody,
)
from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import SEARCH_LIMIT, WRITE_LIMIT
from app.interfaces.mcp.errors import McpInvalidInputError
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.idempotency import IdempotencyKey, once
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.untrusted import mark_untrusted
from app.interfaces.mcp.upload_fetch import SafeUploadFetcher, parse_hosts
from app.interfaces.mcp.upload_file import ChatGptFile, _wait_ready, decode_base64
from app.modules.library.domain.enums import FileFormat, ItemStatus
from app.shared.contracts.files import FilePurpose, FileScope

from pydantic import Field

READ = "catalogue:read"
WRITE = "catalogue:write"
FILES = "files:write"

BookId = Annotated[UUID, Field(description="Book id (from list_books).")]
Reason = Annotated[str | None, Field(max_length=1000, description="Why (kept).")]
FileId = Annotated[
    UUID | None,
    Field(description="An already uploaded library file of yours (its id)."),
]
FileParam = Annotated[
    ChatGptFile | None, Field(description="A file the user attached in the chat.")
]
FileName = Annotated[
    str | None, Field(description="File name with extension. Required for base64.")
]
Base64 = Annotated[
    str | None, Field(description="The file bytes in base64 (up to 5 MiB decoded).")
]


def _s(value: Any) -> str | None:  # noqa: ANN401 - enum or str
    return None if value is None else str(getattr(value, "value", value))


def _file(view: Any) -> dict[str, Any]:  # noqa: ANN401 - ItemFileView
    return {
        "file_id": str(view.id),
        "format": _s(view.format),
        "is_primary": view.is_primary,
        "pages": view.pages,
        "byte_size": view.byte_size,
        "readable": view.readable,
        "text_status": _s(view.text_status),
    }


def _card(card: Any) -> dict[str, Any]:  # noqa: ANN401 - ItemCardView
    return {
        "id": str(card.id),
        "slug": card.slug,
        "type": _s(card.type),
        "title": card.title,
        "author_label": card.author_label,
        "language": _s(card.language),
        "year_published": card.year_published,
        "page_count": card.page_count,
        "has_text": card.has_text,
    }


def _detail(kit: ToolKit, view: Any) -> dict[str, Any]:  # noqa: ANN401
    card = _card(view.card)
    return {
        **card,
        "status": _s(view.status),
        "status_reason": _s(view.status_reason),
        "status_note": view.status_note,
        "visibility": _s(view.visibility),
        "subtitle": view.subtitle,
        "description": view.description,
        "publisher": view.publisher,
        "isbn": view.isbn,
        "tags": list(view.tags),
        "files": [_file(f) for f in view.files],
        "links": kit.deps.web_links.library_item(view.card.id),
    }


_DETAIL_UNTRUSTED = (
    "title",
    "author_label",
    "subtitle",
    "description",
    "publisher",
    "status_note",
)


async def _stored_file(
    kit: ToolKit,
    *,
    file_id: UUID | None,
    file: ChatGptFile | None,
    name: str | None,
    content_base64: str | None,
    scope: FileScope,
    purpose: FilePurpose,
) -> UUID:
    """The id of an existing file, or of a ready file stored from a URL or base64."""
    given = [file_id is not None, file is not None, content_base64 is not None]
    if sum(given) != 1:
        raise McpInvalidInputError(
            params={"reason": "pass exactly one of file_id, file, content_base64"}
        )
    if file_id is not None:
        return file_id
    if file is not None:
        settings = kit.deps.settings
        fetcher = SafeUploadFetcher(
            allowed_hosts=parse_hosts(settings.mcp.upload_hosts),
            max_bytes=settings.limits.file_max_bytes,
        )
        downloaded = await fetcher.fetch(file.download_url)
        stored_name = (name or file.file_name or "").strip() or downloaded.name
        data = downloaded.data
    else:
        assert content_base64 is not None
        stored_name, data = decode_base64(content_base64, name)
    stored = await kit.deps.files.store_bytes(
        owner_id=current_actor().user_id,
        scope=scope,
        purpose=purpose,
        name=stored_name,
        data=data,
    )
    ref = await _wait_ready(kit, stored.id)
    return ref.id  # type: ignore[no-any-return]


def register(kit: ToolKit) -> None:  # noqa: C901
    """Register the librarian book tools."""
    lib = lazy_library(kit)

    @kit.tool(READ, limit=SEARCH_LIMIT, log=LogSpec(keep=("status", "limit")))
    async def list_books(
        query: Annotated[str | None, Field(max_length=200)] = None,
        status: Annotated[
            ItemStatus | None, Field(description="Only this status.")
        ] = None,
        cursor: Annotated[
            str | None, Field(max_length=500, description="next_cursor of the page.")
        ] = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
    ) -> dict[str, Any]:
        """The book table: every status, newest change first. Pages by cursor."""
        page = await lib.catalogue.list_books.execute(
            current_actor(),
            q=query,
            status=status,
            cursor=cursor,
            limit=limit,
            accept_language=None,
        )
        books = [
            {
                **_card(row.card),
                "status": _s(row.status),
                "visibility": _s(row.visibility),
                "rights": _s(row.rights),
                "text_status": _s(row.text_status),
                "updated_at": row.updated_at.isoformat(),
            }
            for row in page.items
        ]
        result = {"books": books, "next_cursor": page.next_cursor}
        return mark_untrusted(result, "books[].title", "books[].author_label")

    @kit.tool(READ)
    async def get_book_draft(book_id: BookId) -> dict[str, Any]:
        """A book as the editor sees it: detail, saved form data, publish checklist."""
        view = await lib.catalogue.get_book_draft.execute(
            current_actor(), book_id, accept_language=None
        )
        result = {
            "item": _detail(kit, view.item),
            "input": BookInputBody.from_data(view.data).model_dump(mode="json"),
            "checklist": [{"key": c.key, "ok": c.ok} for c in view.checklist],
        }
        return mark_untrusted(result, *(f"item.{field}" for field in _DETAIL_UNTRUSTED))

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(),
    )
    async def create_book(
        book: Annotated[BookInputBody, Field(description="The book form.")],
        idempotency_key: IdempotencyKey = None,
    ) -> dict[str, Any]:
        """Create a draft book (not published). Add a file, then publish_book."""
        actor = current_actor()

        async def create() -> dict[str, Any]:
            view = await lib.catalogue.create_book.execute(
                actor, book.to_data(), accept_language=None
            )
            return mark_untrusted(_detail(kit, view), *_DETAIL_UNTRUSTED)

        return await once(
            kit,
            user_id=actor.user_id,
            tool="create_book",
            key=idempotency_key,
            arguments=book.model_dump(mode="json"),
            create=create,
        )

    @kit.tool(WRITE, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def update_book(
        book_id: BookId,
        changes: Annotated[
            BookPatchBody, Field(description="Only the fields to change.")
        ],
    ) -> dict[str, Any]:
        """Change the sent fields of a book; the other fields stay."""
        view = await lib.catalogue.update_book.execute(
            current_actor(), book_id, changes.to_changes(), accept_language=None
        )
        return mark_untrusted(_detail(kit, view), *_DETAIL_UNTRUSTED)

    @kit.tool(
        FILES,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("format", "is_primary")),
        meta={"openai/fileParams": ["file"]},
    )
    async def attach_book_file(
        book_id: BookId,
        format: Annotated[FileFormat, Field(description="Format of the file.")],
        is_primary: Annotated[
            bool, Field(description="Make it the main file.")
        ] = False,
        file_id: FileId = None,
        file: FileParam = None,
        name: FileName = None,
        content_base64: Base64 = None,
    ) -> dict[str, Any]:
        """Attach a file to a book: an upload id, a chat file or base64 content.

        Text extraction runs in the background; check text_status in get_book_draft.
        """
        stored_id = await _stored_file(
            kit,
            file_id=file_id,
            file=file,
            name=name,
            content_base64=content_base64,
            scope=FileScope.LIBRARY,
            purpose=FilePurpose.LIBRARY_BOOK,
        )
        view = await lib.catalogue.attach_book_file.execute(
            current_actor(),
            book_id,
            file_id=stored_id,
            file_format=format,
            is_primary=is_primary,
        )
        return {"book_id": str(book_id), **_file(view)}

    @kit.tool(WRITE, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def publish_book(book_id: BookId) -> dict[str, Any]:
        """Publish a book. Fails with the missing items when the checklist is open."""
        view = await lib.catalogue.publish_book.execute(
            current_actor(), book_id, accept_language=None
        )
        return mark_untrusted(_detail(kit, view), *_DETAIL_UNTRUSTED)

    @kit.tool(
        WRITE, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def unpublish_book(book_id: BookId, reason: Reason = None) -> dict[str, Any]:
        """Withdraw a published book from readers; it can be published again."""
        view = await lib.catalogue.unpublish_book.execute(
            current_actor(), book_id, reason=reason, accept_language=None
        )
        return mark_untrusted(_detail(kit, view), *_DETAIL_UNTRUSTED)

    @kit.tool(
        WRITE, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def takedown_book(
        book_id: BookId,
        reason: Annotated[
            str, Field(min_length=1, max_length=1000, description="Why (required).")
        ],
    ) -> dict[str, Any]:
        """Take a book down for a rights or content reason; the reason is kept."""
        view = await lib.catalogue.takedown_book.execute(
            current_actor(), book_id, reason=reason, accept_language=None
        )
        return mark_untrusted(_detail(kit, view), *_DETAIL_UNTRUSTED)

    @kit.tool(
        FILES,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(),
        meta={"openai/fileParams": ["file"]},
    )
    async def import_books(
        file_id: FileId = None,
        file: FileParam = None,
        name: FileName = None,
        content_base64: Base64 = None,
        idempotency_key: IdempotencyKey = None,
    ) -> dict[str, Any]:
        """Create draft books from a CSV (upload id, chat file or base64).

        Rows with errors are listed with their row number; good rows are created.
        """
        actor = current_actor()
        csv_id = await _stored_file(
            kit,
            file_id=file_id,
            file=file,
            name=name,
            content_base64=content_base64,
            scope=FileScope.STAFF,
            purpose=FilePurpose.AI_UPLOAD,
        )

        async def create() -> dict[str, Any]:
            result = await lib.catalogue.import_books.execute(
                actor, csv_id, accept_language=None
            )
            return {
                "created": result.created,
                "errors": [{"row": e.row, "message": e.message} for e in result.errors],
            }

        return await once(
            kit,
            user_id=actor.user_id,
            tool="import_books",
            key=idempotency_key,
            arguments={"csv_file_id": str(csv_id)},
            create=create,
        )

    @kit.tool(FILES, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def backfill_covers() -> dict[str, Any]:
        """Start cutting covers for books without one in the background."""
        await lib.catalogue.backfill_covers.request(current_actor())
        return {"started": True}

    @kit.tool(FILES, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def backfill_pages() -> dict[str, Any]:
        """Start rebuilding stored page text and word boxes of older items."""
        await lib.catalogue.backfill_item_pages.request(current_actor())
        return {"started": True}

    @kit.tool(READ, limit=SEARCH_LIMIT, log=LogSpec(keep=("page", "width")))
    async def render_book_page(
        book_id: BookId,
        page: Annotated[int, Field(ge=1, description="Page number, from 1.")],
        file_id: Annotated[
            UUID | None, Field(description="A file of the book; default the main one.")
        ] = None,
        width: Annotated[int, Field(ge=256, le=2048)] = 1024,
    ) -> dict[str, Any]:
        """Render one page of a book's PDF as a PNG image; returns a temporary URL."""
        view = await lib.catalogue.render_page.execute(
            current_actor(), book_id, page=page, file_id=file_id, width=width
        )
        return {
            "book_id": str(view.item_id),
            "file_id": str(view.file_id),
            "page": view.page,
            "page_count": view.page_count,
            "width": view.width,
            "height": view.height,
            "content_type": view.content_type,
            "byte_size": view.byte_size,
            "url": view.url,
            "links": kit.deps.web_links.library_item(view.item_id),
        }
