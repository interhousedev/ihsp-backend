"""Reader tools to find books and see their details, taxonomy and files."""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import SEARCH_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.untrusted import mark_untrusted
from app.modules.library.application.catalogue.list_items import ListItemsQuery
from app.modules.library.application.views import ItemCardView
from app.modules.library.domain.enums import ItemType

from pydantic import Field

READ = "books:read"
SEARCH = "books:search"
CARD_TEXT = ("title", "author_label", "snippet")


def card_json(card: ItemCardView, links: Any) -> dict[str, Any]:  # Links of web
    """A compact catalogue card; `links` is the MCP `WebLinks` service."""
    data: dict[str, Any] = {
        "id": str(card.id) if card.id else None,
        "kind": card.kind.value,
        "type": card.type.value,
        "title": card.title,
        "author_label": card.author_label,
        "language": card.language,
        "year_published": card.year_published,
        "subjects": [subject.name for subject in card.subjects],
        "years_of_study": list(card.years_of_study),
        "has_text": card.has_text,
        "page_count": card.page_count,
        "cover_url": card.cover_url,
        "shelf_state": card.shelf_state.value if card.shelf_state else None,
        "snippet": card.snippet,
        "snippet_page": card.snippet_page,
    }
    if card.id:
        data["links"] = links.library_item(card.id)
    return data


def cards_untrusted(result: dict[str, Any], prefix: str) -> dict[str, Any]:
    """Mark the free-text fields of the cards under `prefix` (e.g. `items[]`)."""
    return mark_untrusted(result, *(f"{prefix}.{name}" for name in CARD_TEXT))


def register(kit: ToolKit) -> None:  # noqa: C901
    """Register search, book detail, taxonomy and file link tools."""
    lib = lazy_library(kit)

    @kit.tool(SEARCH, limit=SEARCH_LIMIT, log=LogSpec(keep=("limit",)))
    async def search_books(
        query: Annotated[
            str | None,
            Field(
                max_length=500,
                description="Words to find in titles, authors and book text.",
            ),
        ] = None,
        subject_id: Annotated[UUID | None, Field(description="Subject id.")] = None,
        topic_id: Annotated[UUID | None, Field(description="Topic id.")] = None,
        tag: Annotated[str | None, Field(max_length=100)] = None,
        type: Annotated[
            ItemType | None, Field(description="Kind of book, e.g. textbook.")
        ] = None,
        language: Annotated[
            str | None, Field(max_length=8, description="uz, ru or en.")
        ] = None,
        collection_id: Annotated[
            UUID | None, Field(description="Collection id.")
        ] = None,
        year_of_study: Annotated[int | None, Field(ge=1, le=12)] = None,
        cursor: Annotated[
            str | None, Field(description="`next_cursor` of the previous page.")
        ] = None,
        limit: Annotated[int, Field(ge=1, le=30, description="Page size.")] = 10,
    ) -> dict[str, Any]:
        """Search the library catalogue by words and filters; hits carry snippets."""
        page = await lib.catalogue.list_items.execute(
            current_actor(),
            ListItemsQuery(
                q=query,
                subject_id=subject_id,
                topic_id=topic_id,
                tag=tag,
                type=type,
                language=language,
                collection_id=collection_id,
                year_of_study=year_of_study,
                cursor=cursor,
                limit=limit,
            ),
        )
        links = kit.deps.web_links
        return cards_untrusted(
            {
                "items": [card_json(card, links) for card in page.items],
                "next_cursor": page.next_cursor,
            },
            "items[]",
        )

    @kit.tool(READ)
    async def get_book(
        book: Annotated[str, Field(max_length=200, description="Item id or slug.")],
    ) -> dict[str, Any]:
        """One catalogue item: description, files, topics, tags and what you can do."""
        view = await lib.catalogue.get_item.execute(current_actor(), book)
        data = card_json(view.card, kit.deps.web_links)
        data.update(
            {
                "subtitle": view.subtitle,
                "description": view.description,
                "publisher": view.publisher,
                "isbn": view.isbn,
                "tags": list(view.tags),
                "topics": [
                    {
                        "id": str(t.id),
                        "name": t.name,
                        "page_from": t.page_from,
                        "page_to": t.page_to,
                    }
                    for t in view.topics
                ],
                "reading_lists": [
                    {"id": str(r.id), "title": r.title} for r in view.lists
                ],
                "files": [
                    {
                        "id": str(f.id),
                        "format": f.format.value,
                        "is_primary": f.is_primary,
                        "pages": f.pages,
                        "byte_size": f.byte_size,
                        "readable": f.readable,
                    }
                    for f in view.files
                ],
                "can": {
                    "read": view.can.read,
                    "download": view.can.download,
                },
            }
        )
        return mark_untrusted(
            data, "title", "author_label", "subtitle", "description", "tags[]"
        )

    @kit.tool(READ)
    async def list_subjects() -> dict[str, Any]:
        """Library subjects with the number of visible items."""
        views = await lib.catalogue.list_subjects.execute(
            current_actor(), include_empty=False, accept_language=None
        )
        return {
            "subjects": [
                {
                    "id": str(v.id),
                    "name": v.name,
                    "code": v.code,
                    "parent_id": str(v.parent_id) if v.parent_id else None,
                    "item_count": v.item_count,
                }
                for v in views
            ]
        }

    @kit.tool(READ)
    async def list_topics(
        subject_id: Annotated[
            UUID | None, Field(description="Only this subject.")
        ] = None,
    ) -> dict[str, Any]:
        """Topics (with sub-topics) of the library, optionally of one subject."""

        def topic(view: Any) -> dict[str, Any]:
            return {
                "id": str(view.id),
                "subject_id": str(view.subject_id),
                "name": view.name,
                "year_of_study": view.year_of_study,
                "children": [topic(child) for child in view.children],
            }

        views = await lib.taxonomy.list_topics.execute(
            current_actor(), subject_id=subject_id
        )
        return {"topics": [topic(v) for v in views]}

    @kit.tool(READ)
    async def list_collections() -> dict[str, Any]:
        """Published collections of books."""
        views = await lib.taxonomy.list_collections.execute(current_actor())
        return mark_untrusted(
            {
                "collections": [
                    {
                        "id": str(v.id),
                        "slug": v.slug,
                        "title": v.title,
                        "description": v.description,
                        "item_count": v.item_count,
                    }
                    for v in views
                ]
            },
            "collections[].title",
            "collections[].description",
        )

    @kit.tool(READ)
    async def get_collection(
        collection: Annotated[str, Field(max_length=200, description="Id or slug.")],
    ) -> dict[str, Any]:
        """A collection and the books in it."""
        view = await lib.taxonomy.get_collection.execute(current_actor(), collection)
        links = kit.deps.web_links
        head = view.collection
        return cards_untrusted(
            mark_untrusted(
                {
                    "id": str(head.id),
                    "title": head.title,
                    "description": head.description,
                    "item_count": head.item_count,
                    "items": [card_json(card, links) for card in view.items],
                },
                "title",
                "description",
            ),
            "items[]",
        )

    @kit.tool(READ)
    async def get_file_link(
        book_id: UUID,
        file_id: UUID,
        download: Annotated[
            bool, Field(description="True to download; false opens it inline.")
        ] = False,
    ) -> dict[str, Any]:
        """A temporary link to a book file, if you may read or download it."""
        view = await lib.catalogue.get_file_url.execute(
            current_actor(), book_id, file_id, inline=not download
        )
        return {
            "url": view.url,
            "expires_at": view.expires_at.isoformat(),
            "content_type": view.content_type,
            "byte_size": view.byte_size,
        }

    @kit.tool(SEARCH, limit=SEARCH_LIMIT)
    async def search_authors(
        query: Annotated[str, Field(min_length=1, max_length=100)],
    ) -> dict[str, Any]:
        """Names of library authors matching the typed text, best first."""
        names = await lib.catalogue.search_authors.execute(current_actor(), query)
        return mark_untrusted({"authors": names}, "authors[]")

    @kit.tool(SEARCH, limit=SEARCH_LIMIT)
    async def search_tags(
        query: Annotated[
            str, Field(max_length=100, description="Start of a tag; empty lists top.")
        ] = "",
    ) -> dict[str, Any]:
        """Existing tags matching the text, with how many books carry each."""
        views = await lib.catalogue.search_tags.execute(current_actor(), query)
        return mark_untrusted(
            {"tags": [{"name": v.name, "item_count": v.item_count} for v in views]},
            "tags[].name",
        )
