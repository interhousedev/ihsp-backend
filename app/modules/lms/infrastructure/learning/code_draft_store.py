"""CodeDraftStore on Postgres (lms.code_drafts), on its own short transactions."""

from uuid import UUID

from app.modules.lms.infrastructure.orm.code_draft import CodeDraftRow
from app.modules.lms.ports.learning.code_draft_store import CodeDraft
from app.shared.ids import new_id

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class SqlCodeDraftStore:
    """Upsert by (user, step, block)."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self.sessionmaker = sessionmaker

    async def get(
        self, user_id: UUID, step_id: UUID, block_id: str
    ) -> CodeDraft | None:
        """Return the draft or None."""
        async with self.sessionmaker() as db:
            row = await db.scalar(
                select(CodeDraftRow).where(
                    CodeDraftRow.user_id == user_id,
                    CodeDraftRow.step_id == step_id,
                    CodeDraftRow.block_id == block_id,
                )
            )
        if row is None:
            return None
        return CodeDraft(
            source=row.source,
            stdin=row.stdin,
            files=row.files,
            runtime=row.runtime,
            sources=row.sources,
        )

    async def save(
        self, user_id: UUID, step_id: UUID, block_id: str, draft: CodeDraft
    ) -> None:
        """Insert or replace the draft."""
        stmt = insert(CodeDraftRow).values(
            id=new_id(),
            user_id=user_id,
            step_id=step_id,
            block_id=block_id,
            source=draft.source,
            stdin=draft.stdin,
            files=draft.files,
            runtime=draft.runtime,
            sources=draft.sources,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_code_drafts_user_step_block",
            set_={
                "source": stmt.excluded.source,
                "stdin": stmt.excluded.stdin,
                "files": stmt.excluded.files,
                "runtime": stmt.excluded.runtime,
                "sources": stmt.excluded.sources,
                "updated_at": func.now(),
            },
        )
        async with self.sessionmaker() as db:
            await db.execute(stmt)
            await db.commit()
