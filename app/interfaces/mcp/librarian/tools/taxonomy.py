"""Librarian taxonomy tools: reading lists, collections, topics, subjects, statistics.

Each tool calls the use case of the matching library route with the caller as actor,
so the rules (ownership, librarian-only actions) are the ones of the web pages.
"""

from datetime import date
from typing import Annotated, Any
from uuid import UUID

from app.interfaces.http.v1.library.taxonomy.schemas_lists import (
    CreateReadingListBody,
    ReadingListItemBody,
    UpdateReadingListBody,
)
from app.interfaces.http.v1.library.taxonomy.schemas_taxonomy import (
    CreateCollectionBody,
    CreateSubjectBody,
    CreateTopicBody,
    UpdateCollectionBody,
    UpdateSubjectBody,
    UpdateTopicBody,
    sent,
)
from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import WRITE_LIMIT
from app.interfaces.mcp.errors import McpInvalidInputError
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.idempotency import IdempotencyKey, once
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit
from app.interfaces.mcp.untrusted import mark_untrusted
from app.modules.library.domain.enums import ListStatus
from app.modules.library.domain.reading_list import EntryDraft
from app.modules.library.domain.taxonomy_unset import UNSET

from pydantic import Field

READ = "catalogue:read"
LISTS = "lists:write"
TAXONOMY = "taxonomy:write"
STATS = "stats:read"

ListId = Annotated[
    UUID, Field(description="Reading list id (from list_reading_lists).")
]
CollectionId = Annotated[UUID, Field(description="Collection id (list_collections).")]
TopicId = Annotated[UUID, Field(description="Topic id (from list_topics).")]
SubjectId = Annotated[UUID, Field(description="Subject id (from list_subjects).")]
BookId = Annotated[UUID, Field(description="Book id (from list_books).")]


def _s(value: Any) -> str | None:  # noqa: ANN401 - enum or str
    return None if value is None else str(getattr(value, "value", value))


def _id(value: Any) -> str | None:  # noqa: ANN401 - UUID or None
    return None if value is None else str(value)


def _names(names: Any) -> dict[str, str] | None:  # noqa: ANN401 - dict or None
    if names is None:
        return None
    return {lang: names.get(lang, "") for lang in ("uz", "ru", "en")}


def _list_card(card: Any) -> dict[str, Any]:  # noqa: ANN401 - ReadingListCardView
    return {
        "id": str(card.id),
        "title": card.title,
        "description": card.description,
        "scope": _s(card.scope),
        "status": _s(card.status),
        "subject": (
            {"id": str(card.subject.id), "name": card.subject.name}
            if card.subject
            else None
        ),
        "year_of_study": card.year_of_study,
        "academic_year": card.academic_year,
        "term_half": card.term_half,
        "owner": {"id": str(card.owner.id), "name": card.owner.name},
        "entry_count": card.entry_count,
        "essential_count": card.essential_count,
        "pinned": card.pinned,
        "sort_order": card.sort_order,
        "updated_at": card.updated_at.isoformat(),
    }


def _entry(kit: ToolKit, entry: Any) -> dict[str, Any]:  # noqa: ANN401
    item = entry.item
    return {
        "position": entry.position,
        "importance": _s(entry.importance),
        "book": (
            {
                "id": str(item.id),
                "title": item.title,
                "author_label": item.author_label,
                "links": kit.deps.web_links.library_item(item.id),
            }
            if item
            else None
        ),
        "url": entry.url,
        "title": entry.title,
        "page_from": entry.page_from,
        "page_to": entry.page_to,
        "week_label": entry.week_label,
        "due_on": entry.due_on.isoformat() if entry.due_on else None,
        "topic_id": _id(entry.topic_id),
        "note": entry.note,
    }


def _list_detail(kit: ToolKit, view: Any) -> dict[str, Any]:  # noqa: ANN401
    return mark_untrusted(
        {
            **_list_card(view.card),
            "group_ids": [str(g) for g in view.group_ids],
            "can_edit": view.can_edit,
            "entries": [_entry(kit, e) for e in view.entries],
        },
        "title",
        "description",
        "entries[].title",
        "entries[].note",
        "entries[].book.title",
    )


def _draft(entry: Any) -> EntryDraft:  # noqa: ANN401 - ReadingListEntryView
    return EntryDraft(
        importance=entry.importance,
        item_id=entry.item.id if entry.item else None,
        url=entry.url,
        title=entry.title,
        page_from=entry.page_from,
        page_to=entry.page_to,
        week_label=entry.week_label,
        due_on=entry.due_on,
        topic_id=entry.topic_id,
        note=entry.note,
    )


def _collection(view: Any) -> dict[str, Any]:  # noqa: ANN401 - ManageCollectionView
    return mark_untrusted(
        {
            "id": str(view.id),
            "slug": view.slug,
            "title": _names(view.title),
            "description": _names(view.description),
            "cover_url": view.cover_url,
            "published": view.published,
            "position": view.position,
            "item_ids": [str(i) for i in view.item_ids],
        },
        "title.uz",
        "title.ru",
        "title.en",
        "description.uz",
        "description.ru",
        "description.en",
    )


def _topic(view: Any) -> dict[str, Any]:  # noqa: ANN401 - ManageTopicView
    return mark_untrusted(
        {
            "id": str(view.id),
            "subject_id": str(view.subject_id),
            "parent_id": _id(view.parent_id),
            "name": _names(view.name),
            "slug": view.slug,
            "position": view.position,
            "year_of_study": view.year_of_study,
            "code": view.code,
            "archived": view.archived,
        },
        "name.uz",
        "name.ru",
        "name.en",
    )


def _subject(view: Any) -> dict[str, Any]:  # noqa: ANN401 - ManageSubjectView
    return mark_untrusted(
        {
            "id": str(view.id),
            "parent_id": _id(view.parent_id),
            "name": _names(view.name),
            "slug": view.slug,
            "code": view.code,
            "position": view.position,
            "archived": view.archived,
        },
        "name.uz",
        "name.ru",
        "name.en",
    )


def register(kit: ToolKit) -> None:
    """Register the taxonomy tools of the librarian server."""
    lib = lazy_library(kit)
    _register_lists(kit, lib)
    _register_collections(kit, lib)
    _register_topics_subjects(kit, lib)

    @kit.tool(STATS)
    async def get_library_stats(
        date_from: Annotated[
            date | None, Field(description="First day; default 30 days back.")
        ] = None,
        date_to: Annotated[date | None, Field(description="Last day.")] = None,
    ) -> dict[str, Any]:
        """Library statistics: opens, readers, review queue, top books, misses."""
        view = await lib.taxonomy.get_stats.execute(
            current_actor(), start=date_from, end=date_to, accept_language=None
        )
        return mark_untrusted(
            {
                "opens": view.opens,
                "readers": view.readers,
                "queue": {
                    "length": view.queue.length,
                    "oldest_age_hours": view.queue.oldest_age_hours,
                    "average_hours": view.queue.average_hours,
                },
                "uploads_by_day": [
                    {"day": d.day.isoformat(), "count": d.count}
                    for d in view.uploads_by_day
                ],
                "searches_without_results": [
                    {"q": m.q, "count": m.count} for m in view.searches_without_results
                ],
                "top_books": [
                    {
                        "id": str(t.item.id),
                        "title": t.item.title,
                        "opens": t.opens,
                        "links": kit.deps.web_links.library_item(t.item.id),
                    }
                    for t in view.top_items
                ],
                "books_by_status": {_s(k): v for k, v in view.items_by_status.items()},
                "reports_by_reason": {
                    _s(k): v for k, v in view.reports_by_reason.items()
                },
                "subjects_without_materials": [
                    {"id": str(s.id), "name": s.name}
                    for s in view.subjects_without_materials
                ],
            },
            "searches_without_results[].q",
            "top_books[].title",
        )


def _register_lists(kit: ToolKit, lib: Any) -> None:  # noqa: ANN401, C901
    @kit.tool(READ)
    async def list_reading_lists(
        subject_id: Annotated[
            UUID | None, Field(description="Only this subject.")
        ] = None,
        mine: Annotated[bool, Field(description="Only lists I own.")] = False,
        group_id: Annotated[UUID | None, Field(description="Only this group.")] = None,
        status: Annotated[
            ListStatus | None, Field(description="draft/published.")
        ] = None,
    ) -> dict[str, Any]:
        """List reading lists visible to you, pinned first."""
        views = await lib.taxonomy.list_reading_lists.execute(
            current_actor(),
            subject_id=subject_id,
            mine=mine,
            group_id=group_id,
            status=status,
            accept_language=None,
        )
        return mark_untrusted(
            {"lists": [_list_card(v) for v in views]}, "lists[].title"
        )

    @kit.tool(READ)
    async def get_reading_list(list_id: ListId) -> dict[str, Any]:
        """A reading list with its entries and whether you can edit it."""
        view = await lib.taxonomy.get_reading_list.execute(
            current_actor(), list_id, accept_language=None
        )
        return _list_detail(kit, view)

    @kit.tool(READ)
    async def list_my_groups() -> dict[str, Any]:
        """Study groups a reading list can be aimed at (use as group_ids)."""
        groups = await lib.taxonomy.list_my_groups.execute(current_actor())
        return {"groups": [{"id": str(g.id), "name": g.name} for g in groups]}

    @kit.tool(
        LISTS,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(),
    )
    async def create_reading_list(
        reading_list: Annotated[
            CreateReadingListBody, Field(description="The list form.")
        ],
        idempotency_key: IdempotencyKey = None,
    ) -> dict[str, Any]:
        """Create a reading list (draft by default). Add books with add_book_to_list."""
        actor = current_actor()

        async def create() -> dict[str, Any]:
            view = await lib.taxonomy.create_reading_list.execute(
                actor,
                title=reading_list.title,
                scope=reading_list.scope,
                description=reading_list.description,
                subject_id=reading_list.subject_id,
                group_ids=reading_list.group_ids,
                year_of_study=reading_list.year_of_study,
                academic_year=reading_list.academic_year,
                term_half=reading_list.term_half,
                status=reading_list.status,
                accept_language=None,
            )
            return _list_detail(kit, view)

        return await once(
            kit,
            user_id=actor.user_id,
            tool="create_reading_list",
            key=idempotency_key,
            arguments=reading_list.model_dump(mode="json"),
            create=create,
        )

    @kit.tool(LISTS, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def update_reading_list(
        list_id: ListId,
        changes: Annotated[
            UpdateReadingListBody, Field(description="Only the fields to change.")
        ],
    ) -> dict[str, Any]:
        """Change the sent fields of a reading list (owner or librarian)."""
        view = await lib.taxonomy.update_reading_list.execute(
            current_actor(), list_id, changes.to_changes(), accept_language=None
        )
        return _list_detail(kit, view)

    @kit.tool(
        LISTS, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def delete_reading_list(list_id: ListId) -> dict[str, Any]:
        """Delete a reading list with its entries; the books stay in the library."""
        await lib.taxonomy.delete_reading_list.execute(current_actor(), list_id)
        return {"deleted": str(list_id)}

    @kit.tool(
        LISTS, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def replace_list_entries(
        list_id: ListId,
        entries: Annotated[
            list[ReadingListItemBody],
            Field(max_length=100, description="The full new entries, in order."),
        ],
    ) -> dict[str, Any]:
        """Replace ALL entries of a list at once (at most 100). Books or links."""
        view = await lib.taxonomy.replace_list_entries.execute(
            current_actor(),
            list_id,
            [entry.to_draft() for entry in entries],
            accept_language=None,
        )
        return _list_detail(kit, view)

    @kit.tool(LISTS, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def add_book_to_list(
        list_id: ListId,
        entry: Annotated[
            ReadingListItemBody,
            Field(description="The entry; item_id is the book, or give url + title."),
        ],
    ) -> dict[str, Any]:
        """Append one entry to the end of a reading list; others stay."""
        actor = current_actor()
        current = await lib.taxonomy.get_reading_list.execute(
            actor, list_id, accept_language=None
        )
        drafts = [_draft(e) for e in current.entries] + [entry.to_draft()]
        view = await lib.taxonomy.replace_list_entries.execute(
            actor, list_id, drafts, accept_language=None
        )
        return _list_detail(kit, view)

    @kit.tool(
        LISTS, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def remove_book_from_list(list_id: ListId, book_id: BookId) -> dict[str, Any]:
        """Remove every entry of one book from a reading list; others stay."""
        actor = current_actor()
        current = await lib.taxonomy.get_reading_list.execute(
            actor, list_id, accept_language=None
        )
        drafts = [
            _draft(e) for e in current.entries if not (e.item and e.item.id == book_id)
        ]
        view = await lib.taxonomy.replace_list_entries.execute(
            actor, list_id, drafts, accept_language=None
        )
        return _list_detail(kit, view)

    @kit.tool(LISTS, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def pin_reading_list(
        list_id: ListId,
        pinned: Annotated[bool, Field(description="True to pin, false to unpin.")],
    ) -> dict[str, Any]:
        """Pin a reading list to the top (librarians and administrators)."""
        view = await lib.taxonomy.pin_reading_list.execute(
            current_actor(), list_id, pinned=pinned, accept_language=None
        )
        return _list_detail(kit, view)

    @kit.tool(LISTS, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def reorder_reading_lists(
        list_ids: Annotated[
            list[UUID], Field(max_length=1000, description="List ids in the new order.")
        ],
    ) -> dict[str, Any]:
        """Set the display order of reading lists (librarians and administrators)."""
        await lib.taxonomy.reorder_reading_lists.execute(current_actor(), list_ids)
        return {"ordered": len(list_ids)}


def _register_collections(kit: ToolKit, lib: Any) -> None:  # noqa: ANN401, C901
    @kit.tool(READ)
    async def list_collections() -> dict[str, Any]:
        """All collections, published or not, with titles in uz, ru and en."""
        views = await lib.taxonomy.list_manage_collections.execute(current_actor())
        return {"collections": [_collection(v) for v in views]}

    @kit.tool(READ)
    async def get_collection(collection_id: CollectionId) -> dict[str, Any]:
        """One collection with its book ids."""
        views = await lib.taxonomy.list_manage_collections.execute(current_actor())
        for view in views:
            if view.id == collection_id:
                return _collection(view)
        raise McpInvalidInputError(params={"reason": "collection not found"})

    @kit.tool(
        TAXONOMY,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(),
    )
    async def create_collection(
        collection: Annotated[
            CreateCollectionBody, Field(description="The collection form.")
        ],
        idempotency_key: IdempotencyKey = None,
    ) -> dict[str, Any]:
        """Create a collection of books (a public shelf) with titles in 3 languages."""
        actor = current_actor()

        async def create() -> dict[str, Any]:
            view = await lib.taxonomy.create_collection.execute(
                actor,
                title=collection.title.to_dict(),
                description=(
                    collection.description.to_dict() if collection.description else None
                ),
                cover_file_id=collection.cover_file_id,
                published=collection.published,
                item_ids=collection.item_ids,
            )
            return _collection(view)

        return await once(
            kit,
            user_id=actor.user_id,
            tool="create_collection",
            key=idempotency_key,
            arguments=collection.model_dump(mode="json"),
            create=create,
        )

    @kit.tool(TAXONOMY, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def update_collection(
        collection_id: CollectionId,
        changes: Annotated[
            UpdateCollectionBody, Field(description="Only the fields to change.")
        ],
    ) -> dict[str, Any]:
        """Change the sent fields of a collection; item_ids replaces its books."""
        description = (
            changes.description.to_dict() if changes.description is not None else None
        )
        view = await lib.taxonomy.update_collection.execute(
            current_actor(),
            collection_id,
            title=changes.title.to_dict() if changes.title is not None else UNSET,
            description=sent(changes, "description", description),
            cover_file_id=sent(changes, "cover_file_id", changes.cover_file_id),
            published=changes.published if changes.published is not None else UNSET,
            item_ids=changes.item_ids if changes.item_ids is not None else UNSET,
        )
        return _collection(view)

    @kit.tool(
        TAXONOMY, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def delete_collection(collection_id: CollectionId) -> dict[str, Any]:
        """Delete a collection; its books stay in the library."""
        await lib.taxonomy.delete_collection.execute(current_actor(), collection_id)
        return {"deleted": str(collection_id)}


def _register_topics_subjects(kit: ToolKit, lib: Any) -> None:  # noqa: ANN401, C901
    @kit.tool(READ)
    async def list_topics(
        subject_id: Annotated[
            UUID | None, Field(description="Only this subject.")
        ] = None,
    ) -> dict[str, Any]:
        """Topics with all three names, flat, in tree order."""
        views = await lib.taxonomy.list_manage_topics.execute(
            current_actor(), subject_id=subject_id
        )
        return {"topics": [_topic(v) for v in views]}

    @kit.tool(
        TAXONOMY,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(),
    )
    async def create_topic(
        topic: Annotated[CreateTopicBody, Field(description="The topic form.")],
        idempotency_key: IdempotencyKey = None,
    ) -> dict[str, Any]:
        """Create a topic of a subject, optionally under a parent topic."""
        actor = current_actor()

        async def create() -> dict[str, Any]:
            view = await lib.taxonomy.create_topic.execute(
                actor,
                subject_id=topic.subject_id,
                name=topic.name.to_dict(),
                parent_id=topic.parent_id,
                slug=topic.slug,
                year_of_study=topic.year_of_study,
                code=topic.code,
            )
            return _topic(view)

        return await once(
            kit,
            user_id=actor.user_id,
            tool="create_topic",
            key=idempotency_key,
            arguments=topic.model_dump(mode="json"),
            create=create,
        )

    @kit.tool(TAXONOMY, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def update_topic(
        topic_id: TopicId,
        changes: Annotated[
            UpdateTopicBody, Field(description="Only the fields to change.")
        ],
    ) -> dict[str, Any]:
        """Change the sent fields of a topic: rename, move, archive, reorder."""
        view = await lib.taxonomy.update_topic.execute(
            current_actor(),
            topic_id,
            name=changes.name.to_dict() if changes.name is not None else UNSET,
            slug=changes.slug if changes.slug is not None else UNSET,
            parent_id=sent(changes, "parent_id", changes.parent_id),
            year_of_study=sent(changes, "year_of_study", changes.year_of_study),
            subject_id=changes.subject_id if changes.subject_id is not None else UNSET,
            code=sent(changes, "code", changes.code),
            archived=changes.archived if changes.archived is not None else UNSET,
            position=changes.position if changes.position is not None else UNSET,
        )
        return _topic(view)

    @kit.tool(
        TAXONOMY, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def delete_topic(topic_id: TopicId) -> dict[str, Any]:
        """Delete a topic with its sub-topics; books keep existing."""
        await lib.taxonomy.delete_topic.execute(current_actor(), topic_id)
        return {"deleted": str(topic_id)}

    @kit.tool(READ)
    async def list_subjects() -> dict[str, Any]:
        """Every subject with all names, archived ones included."""
        views = await lib.taxonomy.list_manage_subjects.execute(current_actor())
        return {"subjects": [_subject(v) for v in views]}

    @kit.tool(
        TAXONOMY,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(),
    )
    async def create_subject(
        subject: Annotated[CreateSubjectBody, Field(description="The subject form.")],
        idempotency_key: IdempotencyKey = None,
    ) -> dict[str, Any]:
        """Create a subject, optionally under a parent subject."""
        actor = current_actor()

        async def create() -> dict[str, Any]:
            view = await lib.taxonomy.create_subject.execute(
                actor,
                name=subject.name.to_dict(),
                parent_id=subject.parent_id,
                code=subject.code,
                slug=subject.slug,
            )
            return _subject(view)

        return await once(
            kit,
            user_id=actor.user_id,
            tool="create_subject",
            key=idempotency_key,
            arguments=subject.model_dump(mode="json"),
            create=create,
        )

    @kit.tool(TAXONOMY, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def update_subject(
        subject_id: SubjectId,
        changes: Annotated[
            UpdateSubjectBody, Field(description="Only the fields to change.")
        ],
    ) -> dict[str, Any]:
        """Change the sent fields of a subject: rename, re-code, nest, archive."""
        view = await lib.taxonomy.update_subject.execute(
            current_actor(),
            subject_id,
            name=changes.name.to_dict() if changes.name is not None else UNSET,
            slug=changes.slug if changes.slug is not None else UNSET,
            parent_id=sent(changes, "parent_id", changes.parent_id),
            code=sent(changes, "code", changes.code),
            archived=changes.archived if changes.archived is not None else UNSET,
            position=changes.position if changes.position is not None else UNSET,
        )
        return _subject(view)

    @kit.tool(
        TAXONOMY, read_only=False, destructive=True, limit=WRITE_LIMIT, log=LogSpec()
    )
    async def delete_subject(subject_id: SubjectId) -> dict[str, Any]:
        """Delete an unused subject without children; others are archived."""
        await lib.taxonomy.delete_subject.execute(current_actor(), subject_id)
        return {"deleted": str(subject_id)}
