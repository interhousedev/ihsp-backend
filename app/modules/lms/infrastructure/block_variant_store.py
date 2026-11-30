"""BlockVariantStore on Postgres (lms.step_block_variants)."""

from uuid import UUID

from app.modules.lms.infrastructure.orm.step_block_variant import StepBlockVariantRow
from app.modules.lms.ports.block_variant_store import (
    BlockVariantWrite,
    StoredBlockVariant,
)
from app.shared.ids import new_id

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _stored(row: StepBlockVariantRow) -> StoredBlockVariant:
    return StoredBlockVariant(
        course_id=row.course_id,
        step_id=row.step_id,
        block_id=row.block_id,
        lang=row.lang,
        block=dict(row.block),
        source_hash=row.source_hash,
        status=row.status,  # type: ignore[arg-type]
        origin=row.origin,  # type: ignore[arg-type]
        updated_by=row.updated_by,
        updated_at=row.updated_at,
    )


class SqlBlockVariantStore:
    """Upsert by (step, block id, language), on short transactions."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self.sessionmaker = sessionmaker

    async def list(
        self,
        course_id: UUID,
        *,
        lang: str | None = None,
        step_ids: list[UUID] | None = None,
    ) -> list[StoredBlockVariant]:
        """Return the variants of a course, optionally of one language and steps."""
        if step_ids is not None and not step_ids:
            return []
        row = StepBlockVariantRow
        query = select(row).where(row.course_id == course_id)
        if lang is not None:
            query = query.where(row.lang == lang)
        if step_ids is not None:
            query = query.where(row.step_id.in_(step_ids))
        async with self.sessionmaker() as db:
            rows = (await db.scalars(query)).all()
        return [_stored(item) for item in rows]

    async def upsert(self, item: BlockVariantWrite) -> StoredBlockVariant:
        """Insert or replace the variant; return it."""
        insert_stmt = insert(StepBlockVariantRow).values(
            id=new_id(),
            course_id=item.course_id,
            step_id=item.step_id,
            block_id=item.block_id,
            lang=item.lang,
            block=item.block,
            source_hash=item.source_hash,
            status=item.status,
            origin=item.origin,
            updated_by=item.updated_by,
        )
        stmt = insert_stmt.on_conflict_do_update(
            constraint="uq_step_block_variants_block_lang",
            set_={
                "block": insert_stmt.excluded.block,
                "source_hash": insert_stmt.excluded.source_hash,
                "status": insert_stmt.excluded.status,
                "origin": insert_stmt.excluded.origin,
                "updated_by": insert_stmt.excluded.updated_by,
                "updated_at": func.now(),
            },
        ).returning(StepBlockVariantRow)
        async with self.sessionmaker() as db:
            row = (await db.scalars(stmt)).one()
            stored = _stored(row)
            await db.commit()
        return stored

    async def delete(self, step_id: UUID, block_id: str, lang: str) -> bool:
        """Delete the variant; return whether it existed."""
        row = StepBlockVariantRow
        stmt = delete(row).where(
            row.step_id == step_id, row.block_id == block_id, row.lang == lang
        )
        async with self.sessionmaker() as db:
            result = await db.execute(stmt)
            await db.commit()
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def mark_reviewed(
        self, step_id: UUID, block_id: str, lang: str, reviewer: UUID
    ) -> StoredBlockVariant | None:
        """Mark the variant reviewed; return it, or None when it does not exist."""
        row = StepBlockVariantRow
        stmt = (
            update(row)
            .where(row.step_id == step_id, row.block_id == block_id, row.lang == lang)
            .values(status="reviewed", updated_by=reviewer, updated_at=func.now())
            .returning(row)
            .execution_options(synchronize_session=False)
        )
        async with self.sessionmaker() as db:
            found = (await db.scalars(stmt)).one_or_none()
            stored = _stored(found) if found is not None else None
            await db.commit()
        return stored
