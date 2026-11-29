"""update_blocks and add_block over the real authoring use cases and idempotency."""

import dataclasses
from collections.abc import Callable
from typing import Any
from uuid import UUID

from app.modules.lms.domain.authoring.enums import Visibility
from app.modules.lms.infrastructure.authoring.uow import SqlAuthoringUnitOfWork
from app.modules.lms.infrastructure.mcp_idempotency import SqlMcpIdempotency
from app.modules.lms.ports.authoring.unit_of_work import AuthoringUnitOfWork
from app.modules.lms.wiring_authoring import AuthoringServices, assemble_authoring
from app.shared.actor import Actor, Role
from app.shared.db.uow_testing import noop_audit_writer, noop_outbox_writer
from tests.fakes.clock import FixedClock
from tests.fakes.lms.files import FakeFilesApi
from tests.fakes.lms.identity import FakeIdentityDirectory
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, text_of

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

SCOPES = ("lms.courses.read", "lms.courses.write", "lms.modules.write")


@dataclasses.dataclass(slots=True)
class Lms:
    """Real authoring services, a draft step with one text block and its owner."""

    services: AuthoringServices
    owner: Actor
    step_id: UUID
    block_id: str
    token: str
    admin: Actor

    async def blocks(self) -> list[dict[str, Any]]:
        draft = await self.services.get_step_draft.execute(self.owner, self.step_id)
        return [b.model_dump(mode="json") for b in draft.content.blocks]


@pytest.fixture
async def lms(
    world: World,
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    make_actor: Callable[..., Actor],
) -> Lms:
    identity = FakeIdentityDirectory()

    def uow_factory() -> AuthoringUnitOfWork:
        return SqlAuthoringUnitOfWork(
            sessionmaker_in_tx, noop_outbox_writer, noop_audit_writer
        )

    services = assemble_authoring(
        uow_factory, clock=clock, identity=identity, files=FakeFilesApi()
    )
    admin = make_actor(Role.LMS_ADMIN)
    identity.add_user("admin", user_id=admin.user_id, roles=[Role.LMS_ADMIN])
    course = await services.create_course.execute(
        admin, title="Calculus", slug="calculus", visibility=Visibility.PUBLIC
    )
    token, owner = world.connector_token("lms", *SCOPES, roles=(Role.TEACHER,))
    identity.add_user("owner", user_id=owner.user_id, last_name="Owner")
    await services.add_course_staff.execute(
        admin, course.id, login="owner", role="Owner", permissions=None
    )
    commands = services.draft_commands
    section = await commands.create_section(owner, course.id, "Limits", via_mcp=True)
    step = await commands.create_step(
        owner, course.id, section["id"], "Intro", via_mcp=True
    )
    step_id = UUID(step["step_id"])
    await commands.add_block(
        owner, step_id, {"type": "text", "html": "<p>Hi</p>"}, via_mcp=True
    )
    store = SqlMcpIdempotency(sessionmaker_in_tx)
    original = world.deps

    def deps(**kwargs: Any) -> Any:
        return dataclasses.replace(
            original(**kwargs),
            lms_commands=commands,
            lms_queries=services.queries,
            lms_idempotency=store,
        )

    world.deps = deps  # type: ignore[method-assign]
    draft = await services.get_step_draft.execute(owner, step_id)
    return Lms(services, owner, step_id, draft.content.blocks[0].id, token, admin)


def _text(html: str) -> dict[str, Any]:
    return {"type": "text", "html": html}


async def test_dry_run_returns_the_diff_and_saves_nothing(
    world: World, lms: Lms
) -> None:
    before = await lms.blocks()
    async with world.session("lms", lms.token) as session:
        result = data_of(
            await call(
                session,
                "update_blocks",
                step_id=str(lms.step_id),
                dry_run=True,
                ops=[
                    {
                        "op": "update",
                        "block_id": lms.block_id,
                        "block": _text("<p>Yo</p>"),
                    },
                    {"op": "add", "block": _text("<p>New</p>")},
                ],
            )
        )

    assert result["applied"] is False and result["errors"] == []
    assert [(d["op"], d["block_id"], d["type"]) for d in result["diff"]] == [
        ("update", lms.block_id, "text"),
        ("add", None, "text"),
    ]
    assert "html" in result["diff"][0]["changes"]
    assert await lms.blocks() == before


async def test_one_bad_block_saves_nothing_and_names_index_and_field(
    world: World, lms: Lms
) -> None:
    before = await lms.blocks()
    async with world.session("lms", lms.token) as session:
        result = data_of(
            await call(
                session,
                "update_blocks",
                step_id=str(lms.step_id),
                idempotency_key="key-bad-batch-1",
                ops=[
                    {"op": "add", "block": _text("<p>Fine</p>")},
                    {"op": "move", "block_id": lms.block_id},
                ],
            )
        )
        unchanged = await lms.blocks()
        fixed = data_of(
            await call(
                session,
                "update_blocks",
                step_id=str(lms.step_id),
                idempotency_key="key-bad-batch-1",
                ops=[
                    {"op": "add", "block": _text("<p>Fine</p>")},
                    {"op": "move", "block_id": lms.block_id, "position": 1},
                ],
            )
        )

    assert result["applied"] is False
    assert [(e["index"], e["block_id"], e["field"]) for e in result["errors"]] == [
        (1, lms.block_id, "position")
    ]
    assert unchanged == before
    # The refused batch did not use up the key: the corrected resend is applied.
    assert fixed["applied"] is True and fixed["replayed"] is False
    assert len(await lms.blocks()) == 2


async def test_invalid_block_field_is_reported_with_its_index(
    world: World, lms: Lms
) -> None:
    before = await lms.blocks()
    async with world.session("lms", lms.token) as session:
        result = data_of(
            await call(
                session,
                "update_blocks",
                step_id=str(lms.step_id),
                ops=[
                    {"op": "add", "block": _text("<p>Fine</p>")},
                    {"op": "add", "block": {"type": "code", "runtime": "cobol"}},
                ],
            )
        )

    assert result["applied"] is False
    assert {e["index"] for e in result["errors"]} == {1}
    assert any(
        "runtime" in e["field"] or "runtime" in e["message"] for e in result["errors"]
    )
    assert await lms.blocks() == before


async def test_replay_returns_the_first_result_without_duplicates(
    world: World, lms: Lms
) -> None:
    args: dict[str, Any] = {
        "step_id": str(lms.step_id),
        "idempotency_key": "key-replay-001",
        "ops": [{"op": "add", "block": _text("<p>Once</p>")}],
    }
    async with world.session("lms", lms.token) as session:
        first = data_of(await call(session, "update_blocks", **args))
        again = data_of(await call(session, "update_blocks", **args))
        other = await call(
            session,
            "update_blocks",
            **{**args, "ops": [{"op": "add", "block": _text("<p>Other</p>")}]},
        )

    assert first["applied"] is True and first["replayed"] is False
    assert again["replayed"] is True
    assert again["diff"] == first["diff"]
    assert other.isError, text_of(other)
    assert [b["html"] for b in await lms.blocks()] == ["<p>Hi</p>", "<p>Once</p>"]


async def test_add_block_with_an_existing_id_updates_it(world: World, lms: Lms) -> None:
    async with world.session("lms", lms.token) as session:
        result = data_of(
            await call(
                session,
                "add_block",
                step_id=str(lms.step_id),
                block={"id": lms.block_id, **_text("<p>Changed</p>")},
            )
        )

    blocks = await lms.blocks()
    assert result["applied"] is True
    assert [(d["op"], d["block_id"]) for d in result["diff"]] == [
        ("update", lms.block_id)
    ]
    assert [(b["id"], b["html"]) for b in blocks] == [(lms.block_id, "<p>Changed</p>")]


async def test_a_replay_after_revoked_access_is_refused(world: World, lms: Lms) -> None:
    """The stored response is not returned once the caller lost the course."""
    args: dict[str, Any] = {
        "step_id": str(lms.step_id),
        "idempotency_key": "key-revoked-01",
        "ops": [{"op": "add", "block": _text("<p>Once</p>")}],
    }
    async with world.session("lms", lms.token) as session:
        first = data_of(await call(session, "update_blocks", **args))
        draft = await lms.services.get_step_draft.execute(lms.owner, lms.step_id)
        await lms.services.remove_course_staff.execute(
            lms.admin, draft.course_id, lms.owner.user_id
        )
        again = await call(session, "update_blocks", **args)

    assert first["applied"] is True
    assert again.isError, text_of(again)
    assert "replayed" not in text_of(again)


async def test_sql_reserve_is_atomic_and_released_on_failure(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession], lms: Lms
) -> None:
    """A second reserve sees the pending row; release frees it; complete stores."""
    store = SqlMcpIdempotency(sessionmaker_in_tx)
    actor = lms.owner.user_id
    kwargs: dict[str, Any] = {
        "key": "key-sql-0001",
        "actor": actor,
        "step_id": lms.step_id,
        "request_hash": "h" * 64,
    }

    assert await store.reserve(**kwargs) is None
    pending = await store.reserve(**kwargs)
    assert pending is not None and pending.response is None
    await store.release(key="key-sql-0001", actor=actor)
    assert await store.reserve(**kwargs) is None
    await store.complete(key="key-sql-0001", actor=actor, response={"ok": 1})
    done = await store.reserve(**kwargs)
    assert done is not None and done.response == {"ok": 1}
    await store.release(key="key-sql-0001", actor=actor)
    kept = await store.reserve(**kwargs)
    assert kept is not None and kept.response == {"ok": 1}
