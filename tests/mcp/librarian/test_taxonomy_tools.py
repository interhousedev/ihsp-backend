"""Librarian taxonomy tools: each calls the route's use case as the caller."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.shared.actor import Role
from app.shared.ids import new_id
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of

SCOPES = SCOPES_BY_SERVER["librarian"]
LIST_ID = new_id()
BOOK_ID = new_id()
OTHER_ID = new_id()
NAMES = {"uz": "U", "ru": "R", "en": "E"}


class Recorder:
    """A use case that records its calls and returns a fixed result."""

    def __init__(self, result: Any = None) -> None:
        self.result = result
        self.calls: list[tuple[Any, ...]] = []
        self.kwargs: list[dict[str, Any]] = []

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(args)
        self.kwargs.append(kwargs)
        return self.result


def _book(book_id: Any, title: str) -> SimpleNamespace:
    return SimpleNamespace(id=book_id, title=title, author_label="A")


def _entry(position: int, book: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        position=position,
        item=book,
        url=None,
        title=None,
        importance="essential",
        page_from=None,
        page_to=None,
        week_label=None,
        due_on=None,
        topic_id=None,
        note=None,
        read_state=None,
    )


def _detail() -> SimpleNamespace:
    card = SimpleNamespace(
        id=LIST_ID,
        title="Optics",
        description=None,
        scope="school",
        status="draft",
        subject=None,
        year_of_study=None,
        academic_year=None,
        term_half=None,
        owner=SimpleNamespace(id=new_id(), name="T"),
        entry_count=2,
        essential_count=2,
        essential_done=0,
        updated_at=datetime(2026, 11, 1, tzinfo=UTC),
        pinned=False,
        sort_order=1,
    )
    return SimpleNamespace(
        card=card,
        group_ids=[],
        can_edit=True,
        entries=[_entry(0, _book(BOOK_ID, "Physics")), _entry(1, _book(OTHER_ID, "X"))],
    )


def _collection() -> SimpleNamespace:
    return SimpleNamespace(
        id=new_id(),
        slug="c",
        title=NAMES,
        description=None,
        cover_url=None,
        published=True,
        position=0,
        item_ids=[BOOK_ID],
    )


def _topic() -> SimpleNamespace:
    return SimpleNamespace(
        id=new_id(),
        subject_id=new_id(),
        parent_id=None,
        name=NAMES,
        slug="t",
        position=0,
        year_of_study=9,
        code=None,
        archived=False,
    )


def _subject() -> SimpleNamespace:
    return SimpleNamespace(
        id=new_id(),
        parent_id=None,
        name=NAMES,
        slug="s",
        code=None,
        position=0,
        archived=False,
    )


def _library() -> SimpleNamespace:
    detail = _detail()
    stats = SimpleNamespace(
        opens=5,
        readers=2,
        queue=SimpleNamespace(length=1, oldest_age_hours=2.0, average_hours=1.0),
        uploads_by_day=[SimpleNamespace(day=date(2026, 11, 1), count=3)],
        searches_without_results=[SimpleNamespace(q="zzz", count=2)],
        top_items=[SimpleNamespace(item=_book(BOOK_ID, "Physics"), opens=4)],
        items_by_status={"published": 7},
        reports_by_reason={},
        subjects_without_materials=[SimpleNamespace(id=new_id(), name="Art")],
    )
    taxonomy = SimpleNamespace(
        list_reading_lists=Recorder([detail.card]),
        get_reading_list=Recorder(detail),
        list_my_groups=Recorder([SimpleNamespace(id=new_id(), name="9A")]),
        create_reading_list=Recorder(detail),
        update_reading_list=Recorder(detail),
        delete_reading_list=Recorder(),
        replace_list_entries=Recorder(detail),
        pin_reading_list=Recorder(detail),
        reorder_reading_lists=Recorder(),
        get_stats=Recorder(stats),
        list_manage_collections=Recorder([_collection()]),
        create_collection=Recorder(_collection()),
        update_collection=Recorder(_collection()),
        delete_collection=Recorder(),
        list_manage_topics=Recorder([_topic()]),
        create_topic=Recorder(_topic()),
        update_topic=Recorder(_topic()),
        delete_topic=Recorder(),
        list_manage_subjects=Recorder([_subject()]),
        create_subject=Recorder(_subject()),
        update_subject=Recorder(_subject()),
        delete_subject=Recorder(),
    )
    return SimpleNamespace(taxonomy=taxonomy)


async def test_reading_lists(world: World) -> None:
    world.library = _library()
    tax = world.library.taxonomy
    token, user = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    async with world.session("librarian", token) as s:
        listed = data_of(await call(s, "list_reading_lists", mine=True))
        got = data_of(await call(s, "get_reading_list", list_id=str(LIST_ID)))
        groups = data_of(await call(s, "list_my_groups"))
        created = data_of(
            await call(
                s,
                "create_reading_list",
                reading_list={"title": "Optics", "scope": "school"},
            )
        )
        await call(
            s, "update_reading_list", list_id=str(LIST_ID), changes={"title": "N"}
        )
        pinned = data_of(
            await call(s, "pin_reading_list", list_id=str(LIST_ID), pinned=True)
        )
        await call(s, "reorder_reading_lists", list_ids=[str(LIST_ID)])
        deleted = data_of(await call(s, "delete_reading_list", list_id=str(LIST_ID)))

    assert listed["lists"][0]["id"] == str(LIST_ID)
    assert tax.list_reading_lists.kwargs[0]["mine"] is True
    assert tax.list_reading_lists.calls[0][0].user_id == user.user_id
    assert got["entries"][0]["book"]["title"] == "Physics"
    assert got["entries"][0]["book"]["links"]["open"].endswith(str(BOOK_ID))
    assert groups["groups"][0]["name"] == "9A"
    assert created["title"] == "Optics"
    assert str(tax.create_reading_list.kwargs[0]["scope"]) == "school"
    assert tax.update_reading_list.calls[0][1] == LIST_ID
    assert pinned["id"] == str(LIST_ID)
    assert tax.pin_reading_list.kwargs[0]["pinned"] is True
    assert tax.reorder_reading_lists.calls[0][1] == [LIST_ID]
    assert deleted == {"deleted": str(LIST_ID)}


async def test_add_and_remove_book_rebuild_entries(world: World) -> None:
    world.library = _library()
    tax = world.library.taxonomy
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.ADMIN,))
    new_book = new_id()
    async with world.session("librarian", token) as s:
        await call(
            s,
            "add_book_to_list",
            list_id=str(LIST_ID),
            entry={"importance": "recommended", "item_id": str(new_book)},
        )
        await call(
            s, "remove_book_from_list", list_id=str(LIST_ID), book_id=str(BOOK_ID)
        )
        replaced = await call(
            s,
            "replace_list_entries",
            list_id=str(LIST_ID),
            entries=[{"importance": "further", "item_id": str(BOOK_ID)}],
        )

    added, removed, full = (c[2] for c in tax.replace_list_entries.calls)
    assert [d.item_id for d in added] == [BOOK_ID, OTHER_ID, new_book]
    assert [d.item_id for d in removed] == [OTHER_ID]
    assert [d.item_id for d in full] == [BOOK_ID]
    assert not replaced.isError


async def test_collections_topics_subjects_and_stats(world: World) -> None:
    world.library = _library()
    tax = world.library.taxonomy
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    collection = tax.list_manage_collections.result[0]
    async with world.session("librarian", token) as s:
        cols = data_of(await call(s, "list_collections"))
        one = data_of(await call(s, "get_collection", collection_id=str(collection.id)))
        missing = await call(s, "get_collection", collection_id=str(new_id()))
        await call(
            s, "create_collection", collection={"title": NAMES, "published": True}
        )
        await call(
            s,
            "update_collection",
            collection_id=str(collection.id),
            changes={"published": False},
        )
        await call(s, "delete_collection", collection_id=str(collection.id))
        topics = data_of(await call(s, "list_topics"))
        await call(
            s,
            "create_topic",
            topic={"subject_id": str(new_id()), "name": NAMES, "year_of_study": 3},
        )
        await call(
            s, "update_topic", topic_id=str(new_id()), changes={"archived": True}
        )
        await call(s, "delete_topic", topic_id=str(new_id()))
        subjects = data_of(await call(s, "list_subjects"))
        await call(s, "create_subject", subject={"name": NAMES})
        await call(s, "update_subject", subject_id=str(new_id()), changes={"code": "X"})
        await call(s, "delete_subject", subject_id=str(new_id()))
        stats = data_of(await call(s, "get_library_stats", date_from="2026-11-01"))

    assert cols["collections"][0]["title"] == NAMES
    assert one["item_ids"] == [str(BOOK_ID)]
    assert missing.isError
    assert tax.create_collection.kwargs[0]["title"] == NAMES
    assert tax.update_collection.kwargs[0]["published"] is False
    assert tax.update_collection.kwargs[0]["title"] is not None  # UNSET marker
    assert len(tax.delete_collection.calls) == 1
    assert topics["topics"][0]["year_of_study"] == 9
    assert tax.create_topic.kwargs[0]["year_of_study"] == 3
    assert tax.update_topic.kwargs[0]["archived"] is True
    assert len(tax.delete_topic.calls) == 1
    assert subjects["subjects"][0]["slug"] == "s"
    assert tax.create_subject.kwargs[0]["name"] == NAMES
    assert tax.update_subject.kwargs[0]["code"] == "X"
    assert len(tax.delete_subject.calls) == 1
    assert stats["opens"] == 5
    assert stats["top_books"][0]["title"] == "Physics"
    assert stats["books_by_status"] == {"published": 7}
    assert tax.get_stats.kwargs[0]["start"] == date(2026, 11, 1)
