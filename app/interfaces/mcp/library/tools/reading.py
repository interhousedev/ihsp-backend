"""Reader tools for book text, in-book search, page images and reading lists."""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import SEARCH_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.library.tools.books import READ, SEARCH, card_json
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.untrusted import mark_untrusted

from pydantic import Field

PAGES = "pages:read"
MAX_PAGES = 50
MAX_CHARS = 40_000


def register(kit: ToolKit) -> None:  # noqa: C901
    """Register page text, text search, page render and reading list tools."""
    lib = lazy_library(kit)

    @kit.tool(PAGES, log=LogSpec(keep=("page_from", "page_to")))
    async def read_pages(
        book_id: UUID,
        page_from: Annotated[int, Field(ge=1, description="First page.")] = 1,
        page_to: Annotated[
            int | None,
            Field(ge=1, description=f"Last page; at most {MAX_PAGES} pages per call."),
        ] = None,
    ) -> dict[str, Any]:
        """Text of book pages (up to 50 pages and ~40k characters per call)."""
        last = min(page_to or page_from + MAX_PAGES - 1, page_from + MAX_PAGES - 1)
        views = await lib.catalogue.get_item_text.execute(
            current_actor(), book_id, page_from=page_from, page_to=last
        )
        pages: list[dict[str, Any]] = []
        used = 0
        clipped = False
        for view in views:
            room = MAX_CHARS - used
            if room <= 0:
                clipped = True
                break
            text = view.text[:room]
            clipped = clipped or len(text) < len(view.text)
            pages.append({"page": view.page, "text": text})
            used += len(text)
            if clipped:
                break
        result: dict[str, Any] = {"book_id": str(book_id), "pages": pages}
        if pages and (clipped or (page_to or last) > pages[-1]["page"]):
            result["continue_from_page"] = (
                pages[-1]["page"] if clipped else pages[-1]["page"] + 1
            )
            result["hint"] = "Call read_pages again from continue_from_page."
        return mark_untrusted(result, "pages[].text", max_length=MAX_CHARS)

    @kit.tool(SEARCH, limit=SEARCH_LIMIT, log=LogSpec(keep=("limit",)))
    async def search_in_book(
        book_id: UUID,
        query: Annotated[str, Field(min_length=2, max_length=200)],
        limit: Annotated[int, Field(ge=1, le=50)] = 20,
    ) -> dict[str, Any]:
        """Find a phrase inside one book; returns pages with surrounding text."""
        view = await lib.catalogue.search_item_text.execute(
            current_actor(), book_id, query, limit=limit
        )
        return mark_untrusted(
            {
                "query": view.query,
                "truncated": view.truncated,
                "hits": [
                    {
                        "page": h.page,
                        "snippet": f"{h.snippet.pre}{h.snippet.match}{h.snippet.post}",
                        "match": h.snippet.match,
                    }
                    for h in view.hits
                ],
            },
            "hits[].snippet",
            "hits[].match",
        )

    @kit.tool(PAGES)
    async def render_page(
        book_id: UUID,
        page: Annotated[int, Field(ge=1, description="Page number, from 1.")],
        file_id: Annotated[
            UUID | None, Field(description="PDF file id; default the primary file.")
        ] = None,
        width: Annotated[int, Field(ge=256, le=2048, description="Pixels.")] = 1024,
    ) -> dict[str, Any]:
        """A PNG image of one PDF page (temporary url), for figures and layouts."""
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
        }

    @kit.tool(READ)
    async def list_reading_lists(
        subject_id: Annotated[
            UUID | None, Field(description="Only this subject.")
        ] = None,
        mine: Annotated[bool, Field(description="Only lists you own.")] = False,
    ) -> dict[str, Any]:
        """Reading lists you can see, with progress on the essential items."""
        views = await lib.taxonomy.list_reading_lists.execute(
            current_actor(), subject_id=subject_id, mine=mine
        )
        return mark_untrusted(
            {
                "reading_lists": [
                    {
                        "id": str(v.id),
                        "title": v.title,
                        "description": v.description,
                        "status": v.status.value,
                        "subject": v.subject.name if v.subject else None,
                        "year_of_study": v.year_of_study,
                        "owner": v.owner.name,
                        "entry_count": v.entry_count,
                        "essential_count": v.essential_count,
                        "essential_done": v.essential_done,
                        "pinned": v.pinned,
                        "updated_at": v.updated_at.isoformat(),
                    }
                    for v in views
                ]
            },
            "reading_lists[].title",
            "reading_lists[].description",
        )

    @kit.tool(READ)
    async def get_reading_list(list_id: UUID) -> dict[str, Any]:
        """A reading list with its books, importance, page ranges and read state."""
        view = await lib.taxonomy.get_reading_list.execute(current_actor(), list_id)
        links = kit.deps.web_links
        card = view.card
        return mark_untrusted(
            {
                "id": str(card.id),
                "title": card.title,
                "description": card.description,
                "status": card.status.value,
                "owner": card.owner.name,
                "can_edit": view.can_edit,
                "entries": [
                    {
                        "position": e.position,
                        "importance": e.importance.value,
                        "page_from": e.page_from,
                        "page_to": e.page_to,
                        "week_label": e.week_label,
                        "due_on": e.due_on.isoformat() if e.due_on else None,
                        "note": e.note,
                        "read_state": e.read_state.value if e.read_state else None,
                        "url": e.url,
                        "title": e.title,
                        "item": card_json(e.item, links) if e.item else None,
                    }
                    for e in view.entries
                ],
            },
            "title",
            "description",
            "entries[].note",
            "entries[].title",
            "entries[].item.title",
            "entries[].item.author_label",
        )
