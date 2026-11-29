"""SQL store of MCP idempotency keys (lms.mcp_idempotency)."""

from datetime import timedelta
from typing import Any
from uuid import UUID

from app.modules.lms.infrastructure.orm.mcp_idempotency import McpIdempotencyRow
from app.modules.lms.ports.mcp_idempotency import STALE_PENDING_SECONDS, StoredCall

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class SqlMcpIdempotency:
    """`McpIdempotency` on Postgres; INSERT ... ON CONFLICT makes reserving atomic."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self.sessionmaker = sessionmaker

    async def reserve(
        self,
        *,
        key: str,
        actor: UUID,
        step_id: UUID | None,
        request_hash: str,
    ) -> StoredCall | None:
        """Reserve the key; return None when reserved, else the row holding it."""
        table = McpIdempotencyRow.__table__
        values = insert(McpIdempotencyRow).values(
            key=key, actor=actor, step_id=step_id, request_hash=request_hash
        )
        stale = func.now() - timedelta(seconds=STALE_PENDING_SECONDS)
        statement = values.on_conflict_do_update(
            index_elements=["key", "actor"],
            set_={
                "step_id": values.excluded.step_id,
                "request_hash": values.excluded.request_hash,
                "updated_at": func.now(),
            },
            where=table.c.response.is_(None) & (table.c.updated_at < stale),
        ).returning(McpIdempotencyRow.key)
        async with self.sessionmaker() as session:
            reserved = (await session.execute(statement)).first()
            await session.commit()
            if reserved is not None:
                return None
            row = (
                await session.execute(
                    select(
                        McpIdempotencyRow.request_hash, McpIdempotencyRow.response
                    ).where(
                        McpIdempotencyRow.key == key, McpIdempotencyRow.actor == actor
                    )
                )
            ).first()
        if row is None:
            # Released between the insert and the read: report it as in progress.
            return StoredCall(request_hash=request_hash, response=None)
        return StoredCall(request_hash=row[0], response=row[1])

    async def complete(
        self, *, key: str, actor: UUID, response: dict[str, Any]
    ) -> None:
        """Store the response of the reserved key."""
        async with self.sessionmaker() as session:
            await session.execute(
                update(McpIdempotencyRow)
                .where(McpIdempotencyRow.key == key, McpIdempotencyRow.actor == actor)
                .values(response=response, updated_at=func.now())
            )
            await session.commit()

    async def release(self, *, key: str, actor: UUID) -> None:
        """Drop a pending reservation so the key may be used again."""
        async with self.sessionmaker() as session:
            await session.execute(
                delete(McpIdempotencyRow).where(
                    McpIdempotencyRow.key == key,
                    McpIdempotencyRow.actor == actor,
                    McpIdempotencyRow.response.is_(None),
                )
            )
            await session.commit()
