"""Durable idempotency of the MCP authoring tools (lms.mcp_idempotency).

The same key and request return the stored response with `replayed: true`; the same
key with another request is refused; a request while the first still runs is refused
as in progress. Without a key the call always runs. Access is checked on every call.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.errors import (
    McpIdempotencyConflictError,
    McpIdempotencyInProgressError,
)
from app.interfaces.mcp.toolkit import ToolKit
from app.modules.lms.ports.mcp_idempotency import StoredCall
from app.shared.actor import Actor

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

AuthoringKey = Annotated[
    str | None,
    Field(
        min_length=8,
        max_length=128,
        description=(
            "Optional id of this request. Repeating the same request with the same "
            "id returns the first result (replayed=true) and changes nothing; the "
            "same id with another request is refused."
        ),
    ),
]


def request_hash(tool: str, arguments: dict[str, Any]) -> str:
    """Hash the tool name and its arguments (key order does not matter)."""
    text = json.dumps({"tool": tool, "args": arguments}, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def scoped_key(actor: Actor, key: str) -> str:
    """Scope the key to the connector or client, so another one never replays it."""
    scope = actor.connector_id or actor.client_id
    if scope is None:
        return key
    return f"{hashlib.sha256(str(scope).encode()).hexdigest()[:32]}:{key}"


def _replay(held: StoredCall, hashed: str) -> dict[str, Any]:
    """Return the stored response; refuse another request or a running one."""
    if held.request_hash != hashed:
        raise McpIdempotencyConflictError()
    if held.response is None:
        raise McpIdempotencyInProgressError()
    return {**held.response, "replayed": True}


async def durable_once(
    kit: ToolKit,
    actor: Actor,
    tool: str,
    key: str | None,
    step_id: UUID | None,
    arguments: dict[str, Any],
    run: Callable[[], Awaitable[dict[str, Any]]],
    *,
    authorize: Callable[[], Awaitable[None]],
) -> dict[str, Any]:
    """Run `run` once per (key, actor); return its result with a `replayed` flag.

    `authorize` runs the current access checks (draft access, connector courses)
    before anything, so a replay never outlives a revoked permission. The key is
    reserved atomically before `run`: a concurrent request with the same key gets
    "in progress"; a failure or a refused batch releases the key.
    """
    await authorize()
    if key is None:
        return {**await run(), "replayed": False}
    store = kit.deps.lms_idempotency
    if store is None:
        raise ToolError("Idempotency keys are not available here; omit the key.")
    hashed = request_hash(tool, arguments)
    scoped = scoped_key(actor, key)
    held = await store.reserve(
        key=scoped, actor=actor.user_id, step_id=step_id, request_hash=hashed
    )
    if held is not None:
        return _replay(held, hashed)
    try:
        result = await run()
    except BaseException:
        await store.release(key=scoped, actor=actor.user_id)
        raise
    if result.get("errors"):
        # A refused batch is not stored: a corrected resend may reuse the key.
        await store.release(key=scoped, actor=actor.user_id)
        return {**result, "replayed": False}
    await store.complete(key=scoped, actor=actor.user_id, response=result)
    return {**result, "replayed": False}
