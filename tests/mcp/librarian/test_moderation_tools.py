"""Librarian moderation tools: each calls the route's use case with the actor."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.modules.library.domain.material_flow import ReviewAction
from app.shared.actor import Role
from app.shared.ids import new_id
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, tool_names

SCOPES = SCOPES_BY_SERVER["librarian"]
ITEM_ID = new_id()
REPORT_ID = new_id()
SUGGESTION_ID = new_id()
USER_ID = new_id()
NOW = datetime(2026, 11, 1, tzinfo=UTC)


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

    async def get(self, *args: Any) -> Any:
        return self.result

    async def get_user(self, *args: Any) -> Any:
        return self.result


def _card() -> SimpleNamespace:
    return SimpleNamespace(
        id=ITEM_ID,
        kind="material",
        type="notes",
        title="Notes",
        author_label="A",
        language="en",
        year_published=None,
        page_count=3,
        has_text=True,
        external=None,
    )


def _sanction() -> SimpleNamespace:
    return SimpleNamespace(
        id=new_id(),
        user_id=USER_ID,
        kind="warning",
        until=None,
        reason="spam",
        item_id=None,
        created_at=NOW,
    )


def _library() -> SimpleNamespace:
    row = SimpleNamespace(
        item=_card(),
        kind="review",
        findings=("macro",),
        reports=(SimpleNamespace(reason="spam", count=2),),
        submitted_at=NOW,
        uploader=SimpleNamespace(name="Ann", cohort="9A", role="student"),
        report_ids=(REPORT_ID,),
        suggestion=None,
    )
    detail = SimpleNamespace(card=_card(), status="published", status_reason=None)
    suggestion = SimpleNamespace(
        id=SUGGESTION_ID,
        title="Book",
        url=None,
        note="please",
        status="pending",
        details=None,
        file_id=None,
        reason=None,
        item_id=None,
        created_at=NOW,
    )
    materials = SimpleNamespace(
        list_queue=Recorder(SimpleNamespace(items=[row], next_cursor="c2")),
        review_item=Recorder(detail),
        resolve_report=Recorder(),
        get_suggestion=Recorder(suggestion),
        approve_suggestion=Recorder(),
        decide_suggestion=Recorder(),
        list_sanctions=Recorder([_sanction()]),
        create_sanction=Recorder(_sanction()),
    )
    core = SimpleNamespace(
        identity=Recorder(SimpleNamespace(locale="en")), files=Recorder(None)
    )
    return SimpleNamespace(materials=materials, core=core)


async def test_queue_and_decisions(world: World) -> None:
    world.library = _library()
    mat = world.library.materials
    token, user = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    async with world.session("librarian", token) as s:
        queue = data_of(await call(s, "list_queue", tab="review", limit=5))
        reviewed = data_of(
            await call(
                s, "review_item", item_id=str(ITEM_ID), action="reject", reason="spam"
            )
        )
        resolved = data_of(
            await call(s, "resolve_report", report_id=str(REPORT_ID), action="dismiss")
        )
        suggestion = data_of(
            await call(s, "get_suggestion", suggestion_id=str(SUGGESTION_ID))
        )
        await call(
            s,
            "approve_suggestion",
            suggestion_id=str(SUGGESTION_ID),
            item_id=str(ITEM_ID),
        )
        decided = data_of(
            await call(
                s,
                "decide_suggestion",
                suggestion_id=str(SUGGESTION_ID),
                decision="decline",
                reason="dup",
            )
        )
        bad = await call(
            s, "decide_suggestion", suggestion_id=str(SUGGESTION_ID), decision="x"
        )

    row = queue["rows"][0]
    assert row["item"]["id"] == str(ITEM_ID)
    assert row["report_ids"] == [str(REPORT_ID)]
    assert row["uploader"]["name"] == "Ann"
    assert queue["next_cursor"] == "c2"
    assert mat.list_queue.calls[0][0].user_id == user.user_id
    assert mat.list_queue.kwargs[0]["locale"] == "en"
    assert reviewed["status"] == "published"
    assert mat.review_item.calls[0][2] is ReviewAction.REJECT
    assert mat.review_item.kwargs[0]["reason"] == "spam"
    assert resolved["resolved"] is True
    assert suggestion["title"] == "Book"
    assert mat.approve_suggestion.kwargs[0] == {"item_id": ITEM_ID}
    assert decided["decision"] == "decline"
    assert mat.decide_suggestion.kwargs[0] == {"accept": False, "reason": "dup"}
    assert bad.isError
    assert len(mat.decide_suggestion.calls) == 1


async def test_sanctions_are_admin_only(world: World) -> None:
    world.library = _library()
    mat = world.library.materials
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    async with world.session("librarian", token) as s:
        names = await tool_names(s)
        refused = await call(s, "list_sanctions")
    assert "list_sanctions" not in names
    assert "create_sanction" not in names
    assert refused.isError
    assert not mat.list_sanctions.calls

    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.ADMIN,))
    async with world.session("librarian", token) as s:
        listed = data_of(await call(s, "list_sanctions", user_id=str(USER_ID)))
        created = data_of(
            await call(
                s,
                "create_sanction",
                user_id=str(USER_ID),
                kind="warning",
                reason="spam",
            )
        )
    assert listed["sanctions"][0]["kind"] == "warning"
    assert mat.list_sanctions.kwargs[0] == {"user_id": USER_ID}
    assert created["reason"] == "spam"
    assert mat.create_sanction.kwargs[0]["kind"].value == "warning"
