"""In-memory `McpIdempotency`."""

from typing import Any
from uuid import UUID

from app.modules.lms.ports.mcp_idempotency import StoredCall


class MemoryIdempotency:
    """Rows per (key, actor); a pending row has no response and never goes stale."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, UUID], StoredCall] = {}

    async def reserve(
        self,
        *,
        key: str,
        actor: UUID,
        step_id: UUID | None,
        request_hash: str,
    ) -> StoredCall | None:
        held = self.rows.get((key, actor))
        if held is not None:
            return held
        self.rows[(key, actor)] = StoredCall(request_hash=request_hash, response=None)
        return None

    async def complete(
        self, *, key: str, actor: UUID, response: dict[str, Any]
    ) -> None:
        held = self.rows[(key, actor)]
        self.rows[(key, actor)] = StoredCall(held.request_hash, response)

    async def release(self, *, key: str, actor: UUID) -> None:
        held = self.rows.get((key, actor))
        if held is not None and held.response is None:
            del self.rows[(key, actor)]
