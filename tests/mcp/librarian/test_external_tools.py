"""UniLibrary tools: search and pin for staff, administration for admins."""

from types import SimpleNamespace
from typing import Any

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.shared.actor import Role
from app.shared.ids import new_id
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, tool_names

SCOPES = SCOPES_BY_SERVER["librarian"]
FEED_ID = new_id()
SUBJECT_ID = new_id()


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


def _card() -> SimpleNamespace:
    return SimpleNamespace(
        id=None,
        kind="external",
        type="textbook",
        title="Physics",
        author_label="A",
        language="en",
        year_published=2020,
        page_count=None,
        has_text=False,
        external=SimpleNamespace(
            external_id="e1",
            category=1,
            access="open",
            gone=False,
            view_url="https://unilibrary.example/e1",
        ),
    )


def _feed() -> SimpleNamespace:
    from app.modules.library.domain.external_feed import FeedParams

    return SimpleNamespace(
        id=FEED_ID,
        name="Feed",
        enabled=False,
        params=FeedParams(),
        max_items=10,
        estimate=None,
        last_run_at=None,
        last_status=None,
        last_count=None,
    )


def _library() -> SimpleNamespace:
    entry = SimpleNamespace(id=1, name="Book")
    taxonomy = SimpleNamespace(
        enabled=True,
        types=(entry,),
        fields=(),
        languages=(),
        access=(SimpleNamespace(id="open", name="Open"),),
    )
    status = SimpleNamespace(
        breaker="closed",
        last_calls=[],
        cache=SimpleNamespace(hits=1, misses=2, stale_served=0),
        hidden_records=[],
    )
    flags = SimpleNamespace(enabled=False, anonymous_cards=True)
    mapping = SimpleNamespace(subject_id=SUBJECT_ID, external_field_id=7)
    external = SimpleNamespace(
        search=Recorder(SimpleNamespace(items=[_card()], page=1, total=1, stale=False)),
        get_card=Recorder(_card()),
        get_taxonomies=Recorder(taxonomy),
        pin=Recorder(SimpleNamespace(card=_card(), created=True)),
        get_settings=Recorder(flags),
        put_settings=Recorder(flags),
        list_feeds=Recorder([_feed()]),
        create_feed=Recorder(_feed()),
        update_feed=Recorder(_feed()),
        delete_feed=Recorder(),
        run_feed_action=Recorder(_feed()),
        get_field_map=Recorder([mapping]),
        put_field_map=Recorder([mapping]),
        get_status=Recorder(status),
    )
    return SimpleNamespace(external=external)


async def test_staff_search_and_pin(world: World) -> None:
    world.library = _library()
    ext = world.library.external
    token, user = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    async with world.session("librarian", token) as s:
        names = await tool_names(s)
        found = data_of(await call(s, "search_external", query="phys", page=2))
        card = data_of(await call(s, "get_external_card", external_id="e1"))
        tax = data_of(await call(s, "get_external_taxonomies"))
        pinned = data_of(await call(s, "pin_external", external_id="e1", category=2))
        refused = await call(s, "get_unilibrary_status")

    assert "get_unilibrary_settings" not in names
    assert refused.isError
    assert found["items"][0]["external"]["external_id"] == "e1"
    assert found["items"][0]["external"]["external_url"].startswith("https://")
    q = ext.search.calls[0][1]
    assert (q.q, q.page) == ("phys", 2)
    assert ext.search.calls[0][0].user_id == user.user_id
    assert card["title"] == "Physics"
    assert tax["types"] == [{"id": 1, "name": "Book"}]
    assert pinned["created"] is True
    assert ext.pin.kwargs[0]["category"] == 2


async def test_admin_unilibrary(world: World) -> None:
    world.library = _library()
    ext = world.library.external
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.ADMIN,))
    async with world.session("librarian", token) as s:
        settings = data_of(await call(s, "get_unilibrary_settings"))
        await call(s, "put_unilibrary_settings", enabled=True, anonymous_cards=False)
        feeds = data_of(await call(s, "list_feeds"))
        created = data_of(
            await call(s, "create_feed", name="Feed", params={}, max_items=10)
        )
        await call(s, "update_feed", feed_id=str(FEED_ID), name="New")
        acted = data_of(
            await call(s, "run_feed_action", feed_id=str(FEED_ID), action="enable")
        )
        deleted = data_of(await call(s, "delete_feed", feed_id=str(FEED_ID)))
        fmap = data_of(await call(s, "get_field_map"))
        put = data_of(
            await call(
                s,
                "put_field_map",
                entries=[{"subject_id": str(SUBJECT_ID), "external_field_id": 7}],
            )
        )
        status = data_of(await call(s, "get_unilibrary_status"))

    assert settings == {"enabled": False, "anonymous_cards": True}
    assert ext.put_settings.kwargs[0] == {"enabled": True, "anonymous_cards": False}
    assert feeds["feeds"][0]["id"] == str(FEED_ID)
    assert created["params"]["category"] == 1
    assert ext.create_feed.kwargs[0]["max_items"] == 10
    assert ext.update_feed.kwargs[0]["name"] == "New"
    assert ext.update_feed.kwargs[0]["params"] is None
    assert acted["id"] == str(FEED_ID)
    assert ext.run_feed_action.calls[0][2].value == "enable"
    assert deleted["deleted"] is True
    assert fmap["entries"][0]["external_field_id"] == 7
    assert put["entries"][0]["subject_id"] == str(SUBJECT_ID)
    assert ext.put_field_map.calls[0][1][0].external_field_id == 7
    assert status["breaker"] == "closed"
    assert status["cache"]["hits"] == 1
