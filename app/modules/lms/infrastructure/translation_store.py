"""ContentTranslationStore on Postgres (lms.content_translations)."""

from collections.abc import Collection, Sequence
from uuid import UUID

from app.modules.lms.infrastructure.orm.content_translation import (
    ContentTranslationRow,
)
from app.modules.lms.ports.translation_store import (
    FieldKey,
    StoredTranslation,
    TranslationWrite,
)
from app.shared.ids import new_id

from sqlalchemy import and_, func, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _stored(row: ContentTranslationRow) -> StoredTranslation:
    return StoredTranslation(
        key=FieldKey(row.entity_kind, row.entity_id, row.field_path),
        lang=row.lang,
        text=row.text,
        source_hash=row.source_hash,
        status=row.status,  # type: ignore[arg-type]
        origin=row.origin,  # type: ignore[arg-type]
        updated_by=row.updated_by,
        updated_at=row.updated_at,
    )


class SqlContentTranslationStore:
    """Upsert by (course, entity, field path, language), on short transactions."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self.sessionmaker = sessionmaker

    async def list(
        self,
        course_id: UUID,
        *,
        lang: str | None = None,
        entities: Sequence[tuple[str, str]] | None = None,
        fields: Collection[str] | None = None,
    ) -> list[StoredTranslation]:
        """Return the translations, optionally of one language, entities and paths."""
        if (entities is not None and not entities) or (
            fields is not None and not fields
        ):
            return []
        query = select(ContentTranslationRow).where(
            ContentTranslationRow.course_id == course_id
        )
        if lang is not None:
            query = query.where(ContentTranslationRow.lang == lang)
        if entities is not None:
            query = query.where(
                tuple_(
                    ContentTranslationRow.entity_kind, ContentTranslationRow.entity_id
                ).in_(list(entities))
            )
        if fields is not None:
            query = query.where(ContentTranslationRow.field_path.in_(list(fields)))
        async with self.sessionmaker() as db:
            rows = (await db.scalars(query)).all()
        return [_stored(row) for row in rows]

    async def upsert(self, course_id: UUID, items: Sequence[TranslationWrite]) -> None:
        """Insert or replace the fields."""
        if not items:
            return
        stmt = insert(ContentTranslationRow).values(
            [
                {
                    "id": new_id(),
                    "course_id": course_id,
                    "entity_kind": item.key.entity_kind,
                    "entity_id": item.key.entity_id,
                    "field_path": item.key.field_path,
                    "lang": item.lang,
                    "text": item.text,
                    "source_hash": item.source_hash,
                    "status": item.status,
                    "origin": item.origin,
                    "updated_by": item.updated_by,
                }
                for item in items
            ]
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_content_translations_field_lang",
            set_={
                "text": stmt.excluded.text,
                "source_hash": stmt.excluded.source_hash,
                "status": stmt.excluded.status,
                "origin": stmt.excluded.origin,
                "updated_by": stmt.excluded.updated_by,
                "updated_at": func.now(),
            },
        )
        async with self.sessionmaker() as db:
            await db.execute(stmt)
            await db.commit()

    async def mark_reviewed(
        self,
        course_id: UUID,
        lang: str,
        keys: Sequence[FieldKey],
        reviewer: UUID,
    ) -> int:
        """Mark the fields reviewed; return how many existed."""
        if not keys:
            return 0
        row = ContentTranslationRow
        match = or_(
            *(
                and_(
                    row.entity_kind == key.entity_kind,
                    row.entity_id == key.entity_id,
                    row.field_path == key.field_path,
                )
                for key in keys
            )
        )
        stmt = (
            update(row)
            .where(row.course_id == course_id, row.lang == lang, match)
            .values(status="reviewed", updated_by=reviewer, updated_at=func.now())
            .execution_options(synchronize_session=False)
        )
        async with self.sessionmaker() as db:
            result = await db.execute(stmt)
            await db.commit()
        return int(result.rowcount or 0)  # type: ignore[attr-defined]
