"""Reader tools that find books by meaning: semantic search and suggestions."""

from typing import Annotated, Any, Literal
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import SEARCH_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.untrusted import mark_untrusted

from pydantic import Field

READ = "books:read"
SEARCH = "books:search"


def register(kit: ToolKit) -> None:
    """Register semantic search and book suggestions."""
    lib = lazy_library(kit)

    @kit.tool(SEARCH, limit=SEARCH_LIMIT, log=LogSpec(keep=("limit",)))
    async def semantic_search(
        query: Annotated[
            str,
            Field(
                min_length=1,
                max_length=500,
                description="A question or topic; matches by meaning, not by words.",
            ),
        ],
        limit: Annotated[int, Field(ge=1, le=30, description="Most hits.")] = 10,
        item_id: Annotated[
            UUID | None, Field(description="Search only inside this book.")
        ] = None,
    ) -> dict[str, Any]:
        """Find book passages close in meaning to the question; hits carry pages."""
        hits = await lib.search.semantic.execute(
            current_actor(), query, limit=limit, item_id=item_id
        )
        links = kit.deps.web_links
        return mark_untrusted(
            {
                "hits": [
                    {
                        "item_id": str(hit.item_id),
                        "title": hit.title,
                        "page": hit.page,
                        "snippet": hit.snippet,
                        "score": hit.score,
                        "links": links.library_item(hit.item_id),
                    }
                    for hit in hits
                ]
            },
            "hits[].title",
            "hits[].snippet",
        )

    @kit.tool(READ, limit=SEARCH_LIMIT, log=LogSpec(keep=("limit", "detail")))
    async def suggest_books(
        query: Annotated[
            str | None, Field(max_length=500, description="What the reader wants.")
        ] = None,
        item_id: Annotated[
            UUID | None, Field(description="Books similar to this one.")
        ] = None,
        subject_id: Annotated[UUID | None, Field(description="Subject id.")] = None,
        limit: Annotated[int, Field(ge=1, le=30, description="Most books.")] = 10,
        detail: Annotated[
            Literal["names", "full"],
            Field(
                description="`names`: id, title, authors, reason. "
                "`full` adds description, files and a file link."
            ),
        ] = "names",
    ) -> dict[str, Any]:
        """Suggest books similar to a book, a wish or a subject, with the reason."""
        actor = current_actor()
        views = await lib.search.suggest.execute(
            actor, query=query, item_id=item_id, subject_id=subject_id, limit=limit
        )
        links = kit.deps.web_links
        items: list[dict[str, Any]] = []
        for view in views:
            card = view.card
            row: dict[str, Any] = {
                "id": str(card.id) if card.id else None,
                "title": card.title,
                "authors": card.author_label,
                "reason": view.reason,
            }
            if detail == "full" and card.id:
                row.update(await _full(lib, actor, card.id))
                row["links"] = links.library_item(card.id)
            items.append(row)
        paths = ["items[].title", "items[].authors"]
        if detail == "full":
            paths.append("items[].description")
        return mark_untrusted({"items": items}, *paths)


async def _full(lib: Any, actor: Any, item_id: UUID) -> dict[str, Any]:  # noqa: ANN401
    """Description, files and an inline link to the main readable file."""
    view = await lib.catalogue.get_item.execute(actor, str(item_id))
    files = list(view.files)
    data: dict[str, Any] = {
        "description": view.description,
        "files": [
            {
                "id": str(f.id),
                "type": f.format.value,
                "size": f.byte_size,
                "page_count": f.pages,
            }
            for f in files
        ],
    }
    target = next((f for f in files if f.is_primary and f.readable), None) or next(
        (f for f in files if f.readable), None
    )
    if target is not None:
        url = await lib.catalogue.get_file_url.execute(
            actor, item_id, target.id, inline=True
        )
        data["file_link"] = {
            "file_id": str(target.id),
            "url": url.url,
            "expires_at": url.expires_at.isoformat(),
        }
    return data
