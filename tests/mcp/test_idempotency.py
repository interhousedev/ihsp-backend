"""An AI retry with the same key creates nothing new."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.interfaces.mcp.errors import (
    McpIdempotencyConflictError,
    McpIdempotencyInProgressError,
)
from app.interfaces.mcp.idempotency import once
from app.interfaces.mcp.lms.durable_once import durable_once
from app.shared.actor import Actor
from app.shared.rate_limit import RateLimiter
from tests.fakes.lms.mcp_idempotency import MemoryIdempotency
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of

import pytest
from fakeredis.aioredis import FakeRedis


class _Deps:
    def __init__(self, redis: FakeRedis) -> None:
        self.rate_limiter = RateLimiter(redis)


class _Kit:
    def __init__(self, redis: FakeRedis) -> None:
        self.deps = _Deps(redis)


class _Maker:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self) -> dict[str, Any]:
        self.calls += 1
        return {"id": self.calls}


async def _run(
    kit: Any, user: Any, key: str | None, maker: Any, title: str = "T"
) -> dict[str, Any]:
    return await once(
        kit,
        user_id=user,
        tool="create_test",
        key=key,
        arguments={"title": title},
        create=maker,
    )


async def test_a_retry_returns_the_first_result(redis: FakeRedis) -> None:
    """The second call replays; nothing is created twice."""
    kit, user, maker = _Kit(redis), uuid4(), _Maker()

    first = await _run(kit, user, "key-12345", maker)
    second = await _run(kit, user, "key-12345", maker)

    assert first == second == {"id": 1}
    assert maker.calls == 1


async def test_no_key_always_creates(redis: FakeRedis) -> None:
    """Without a key the tool behaves as before."""
    kit, user, maker = _Kit(redis), uuid4(), _Maker()

    await _run(kit, user, None, maker)
    await _run(kit, user, None, maker)

    assert maker.calls == 2


async def test_the_key_belongs_to_one_user(redis: FakeRedis) -> None:
    """Another person's equal key never returns the first person's result."""
    kit, maker = _Kit(redis), _Maker()

    await _run(kit, uuid4(), "key-12345", maker)
    await _run(kit, uuid4(), "key-12345", maker)

    assert maker.calls == 2


async def test_other_arguments_are_refused(redis: FakeRedis) -> None:
    """A reused key with a different request is a client mistake."""
    kit, user, maker = _Kit(redis), uuid4(), _Maker()

    await _run(kit, user, "key-12345", maker)
    with pytest.raises(McpIdempotencyConflictError):
        await _run(kit, user, "key-12345", maker, title="Other")


async def test_a_failure_frees_the_key(redis: FakeRedis) -> None:
    """A failed creation can be retried with the same key."""
    kit, user, maker = _Kit(redis), uuid4(), _Maker()

    async def fails() -> dict[str, Any]:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await _run(kit, user, "key-12345", fails)

    assert await _run(kit, user, "key-12345", maker) == {"id": 1}


async def test_a_call_in_flight_is_refused(redis: FakeRedis) -> None:
    """A parallel retry cannot create a second copy."""
    kit, user = _Kit(redis), uuid4()

    async def nested() -> dict[str, Any]:
        with pytest.raises(McpIdempotencyInProgressError):
            await _run(kit, user, "key-12345", _Maker())
        return {"id": 1}

    assert await _run(kit, user, "key-12345", nested) == {"id": 1}


async def test_a_retry_through_the_server_makes_one_notebook(world: World) -> None:
    """End to end: the tool replays its first result for the same key."""
    token, _ = world.connector_token("student", *SCOPES_BY_SERVER["student"])
    key = "retry-key-1"

    async with world.session("student", token) as session:
        first = await call(session, "create_notebook", title="N", idempotency_key=key)
        again = await call(session, "create_notebook", title="N", idempotency_key=key)

    assert data_of(first)["id"] == data_of(again)["id"]


class _DurableDeps:
    def __init__(self) -> None:
        self.lms_idempotency = MemoryIdempotency()


class _DurableKit:
    def __init__(self) -> None:
        self.deps = _DurableDeps()


async def _durable(
    kit: Any,
    actor: Actor,
    run: Any,
    *,
    authorize: Any = None,
    key: str | None = "key-durable-1",
) -> dict[str, Any]:
    async def allow() -> None:
        return None

    return await durable_once(
        kit,
        actor,
        "update_blocks",
        key,
        None,
        {"ops": [1]},
        run,
        authorize=authorize or allow,
    )


def _actor(connector: UUID | None = None) -> Actor:
    return Actor(user_id=uuid4(), roles=frozenset(), connector_id=connector)


async def test_durable_replay_checks_access_first() -> None:
    """A revoked caller gets the refusal, never the stored response."""
    kit, actor, maker = _DurableKit(), _actor(), _Maker()
    await _durable(kit, actor, maker)

    async def revoked() -> None:
        raise PermissionError("revoked")

    with pytest.raises(PermissionError):
        await _durable(kit, actor, maker, authorize=revoked)
    again = await _durable(kit, actor, maker)
    assert again == {"id": 1, "replayed": True}
    assert maker.calls == 1


async def test_durable_concurrent_request_is_in_progress() -> None:
    """A second request with the key while the first runs never runs twice."""
    kit, actor = _DurableKit(), _actor()
    started, finish = asyncio.Event(), asyncio.Event()
    calls = 0

    async def slow() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        started.set()
        await finish.wait()
        return {"id": calls}

    first = asyncio.create_task(_durable(kit, actor, slow))
    await started.wait()
    with pytest.raises(McpIdempotencyInProgressError):
        await _durable(kit, actor, slow)
    finish.set()
    assert await first == {"id": 1, "replayed": False}
    assert calls == 1


async def test_durable_failure_and_refused_batch_free_the_key() -> None:
    """An exception or a batch with errors is not stored."""
    kit, actor, maker = _DurableKit(), _actor(), _Maker()

    async def fails() -> dict[str, Any]:
        raise RuntimeError("boom")

    async def refused() -> dict[str, Any]:
        return {"errors": [{"index": 0}]}

    with pytest.raises(RuntimeError):
        await _durable(kit, actor, fails)
    assert (await _durable(kit, actor, refused))["replayed"] is False
    assert await _durable(kit, actor, maker) == {"id": 1, "replayed": False}


async def test_durable_key_is_scoped_to_the_connector() -> None:
    """Another connector of the same person never replays the first one's result."""
    kit, maker = _DurableKit(), _Maker()
    user = uuid4()
    one = Actor(user_id=user, roles=frozenset(), connector_id=uuid4())
    two = Actor(user_id=user, roles=frozenset(), connector_id=uuid4())

    await _durable(kit, one, maker)
    assert await _durable(kit, two, maker) == {"id": 2, "replayed": False}
