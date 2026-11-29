"""Personal reader tools: shelf, reading position and annotations."""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import WRITE_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.library.tools.books import READ, card_json, cards_untrusted
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.untrusted import mark_untrusted
from app.modules.library.application.locale import resolve_locale
from app.modules.library.domain.enums import (
    AnnotationColor,
    AnnotationKind,
    ShelfState,
)
from app.modules.library.ports.annotation_repository import AnnotationFilter

from pydantic import Field

WRITE = "shelf:write"


def register(kit: ToolKit) -> None:
    """Register my_shelf, shelf writes, save_progress and list_annotations."""
    lib = lazy_library(kit)

    @kit.tool(READ)
    async def my_shelf(
        state: Annotated[
            ShelfState | None, Field(description="Only this state.")
        ] = None,
        cursor: Annotated[str | None, Field(description="`next_cursor`.")] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 20,
    ) -> dict[str, Any]:
        """Your reading shelf (want, reading, done) with book cards."""
        actor = current_actor()
        locale = await resolve_locale(lib.core.identity, actor)
        page = await lib.reader.list_shelf.execute(
            actor, state=state, cursor=cursor, limit=limit, locale=locale
        )
        links = kit.deps.web_links
        return cards_untrusted(
            {
                "entries": [
                    {
                        "state": e.state.value,
                        "updated_at": e.updated_at.isoformat(),
                        "finished_at": (
                            e.finished_at.isoformat() if e.finished_at else None
                        ),
                        "item": card_json(e.item, links),
                    }
                    for e in page.items
                    if not e.removed
                ],
                "next_cursor": page.next_cursor,
            },
            "entries[].item",
        )

    @kit.tool(WRITE, read_only=False, idempotent=True, limit=WRITE_LIMIT, log=LogSpec())
    async def put_shelf_entry(book_id: UUID, state: ShelfState) -> dict[str, Any]:
        """Put a book on your shelf or move it to want, reading or done."""
        actor = current_actor()
        locale = await resolve_locale(lib.core.identity, actor)
        view = await lib.reader.put_shelf_entry.execute(
            actor, book_id, state, locale=locale
        )
        return {
            "book_id": str(book_id),
            "state": view.state.value,
            "updated_at": view.updated_at.isoformat(),
        }

    @kit.tool(
        WRITE,
        read_only=False,
        destructive=True,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(),
    )
    async def remove_shelf_entry(book_id: UUID) -> dict[str, Any]:
        """Take a book off your shelf."""
        await lib.reader.remove_shelf_entry.execute(current_actor(), book_id)
        return {"book_id": str(book_id), "removed": True}

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("percent",)),
    )
    async def save_progress(
        book_id: UUID,
        file_id: Annotated[UUID, Field(description="File id from get_book.")],
        percent: Annotated[float, Field(ge=0, le=100)],
        page: Annotated[
            int | None, Field(ge=1, description="Current page of a PDF.")
        ] = None,
        cfi: Annotated[str | None, Field(max_length=500, description="EPUB.")] = None,
        progress: Annotated[
            float | None, Field(ge=0, le=1, description="EPUB fraction.")
        ] = None,
        seconds_read: Annotated[int | None, Field(ge=0, le=86_400)] = None,
    ) -> dict[str, Any]:
        """Save where you stopped reading: a page for PDF, cfi and progress for EPUB."""
        locator: dict[str, Any] = (
            {"page": page} if page is not None else {"cfi": cfi, "progress": progress}
        )
        await lib.reader.save_progress.execute(
            current_actor(),
            book_id,
            file_id=file_id,
            locator=locator,
            percent=percent,
            client_ts=kit.deps.clock.now(),
            seconds_read=seconds_read,
        )
        return {"book_id": str(book_id), "percent": percent, "saved": True}

    @kit.tool(READ)
    async def list_annotations(
        book_id: Annotated[UUID | None, Field(description="Only this book.")] = None,
        kind: AnnotationKind | None = None,
        color: AnnotationColor | None = None,
        query: Annotated[str | None, Field(max_length=200)] = None,
        cursor: str | None = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 50,
    ) -> dict[str, Any]:
        """Your own highlights, notes and bookmarks, newest first."""
        page = await lib.reader.list_annotations.execute(
            current_actor(),
            filters=AnnotationFilter(
                item_id=book_id, kind=kind, color=color, query=query
            ),
            cursor=cursor,
            limit=limit,
        )
        return mark_untrusted(
            {
                "annotations": [
                    {
                        "id": str(a.id),
                        "book_id": str(a.item_id),
                        "file_id": str(a.file_id),
                        "kind": a.kind.value,
                        "color": a.color.value,
                        "locator": dict(a.locator),
                        "quote": a.quote,
                        "note": a.note,
                        "updated_at": a.updated_at.isoformat(),
                    }
                    for a in page.items
                ],
                "next_cursor": page.next_cursor,
            },
            "annotations[].quote",
            "annotations[].note",
        )
