"""Durable idempotency keys of the MCP authoring tools (table lms.mcp_idempotency).

A key belongs to one actor (and its key scope, such as the connector). The caller
first reserves the key: the reservation is atomic, so two concurrent requests with
the same key never both run. A reservation without a response is "pending"; it is
completed with the response, or released when the call fails. A pending row older
than the stale limit may be taken over by a retry.
"""

from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

STALE_PENDING_SECONDS = 300


@dataclass(frozen=True, slots=True)
class StoredCall:
    """The row already held for a key: its request hash and response (None: pending)."""

    request_hash: str
    response: dict[str, Any] | None


class McpIdempotency(Protocol):
    """Reserves a key per (key, actor) and stores the first response."""

    async def reserve(
        self,
        *,
        key: str,
        actor: UUID,
        step_id: UUID | None,
        request_hash: str,
    ) -> StoredCall | None:
        """Reserve the key; return None when reserved, else the row holding it.

        A pending row older than STALE_PENDING_SECONDS is taken over (None).
        """
        ...

    async def complete(
        self, *, key: str, actor: UUID, response: dict[str, Any]
    ) -> None:
        """Store the response of the reserved key."""
        ...

    async def release(self, *, key: str, actor: UUID) -> None:
        """Drop a pending reservation so the key may be used again."""
        ...
