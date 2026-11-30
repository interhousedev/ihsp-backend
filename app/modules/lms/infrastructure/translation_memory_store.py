"""ContentTranslationStore in memory, for processes and tests without Postgres."""

from collections.abc import Collection, Sequence
from dataclasses import replace
from uuid import UUID

from app.modules.lms.ports.translation_store import (
    FieldKey,
    StoredTranslation,
    TranslationWrite,
)


class MemoryContentTranslationStore:
    """Keeps the fields in a dict keyed by (course, field, language)."""

    def __init__(self) -> None:
        """Start empty."""
        self.rows: dict[tuple[UUID, FieldKey, str], StoredTranslation] = {}

    async def list(
        self,
        course_id: UUID,
        *,
        lang: str | None = None,
        entities: Sequence[tuple[str, str]] | None = None,
        fields: Collection[str] | None = None,
    ) -> list[StoredTranslation]:
        """Return the translations, optionally of one language, entities and paths."""
        wanted = None if entities is None else set(entities)
        return [
            row
            for (course, key, row_lang), row in self.rows.items()
            if course == course_id
            and (lang is None or row_lang == lang)
            and (wanted is None or (key.entity_kind, key.entity_id) in wanted)
            and (fields is None or key.field_path in fields)
        ]

    async def upsert(self, course_id: UUID, items: Sequence[TranslationWrite]) -> None:
        """Insert or replace the fields."""
        for item in items:
            self.rows[(course_id, item.key, item.lang)] = StoredTranslation(
                key=item.key,
                lang=item.lang,
                text=item.text,
                source_hash=item.source_hash,
                status=item.status,
                origin=item.origin,
                updated_by=item.updated_by,
                updated_at=None,
            )

    async def mark_reviewed(
        self,
        course_id: UUID,
        lang: str,
        keys: Sequence[FieldKey],
        reviewer: UUID,
    ) -> int:
        """Mark the fields reviewed; return how many existed."""
        found = 0
        for key in keys:
            row = self.rows.get((course_id, key, lang))
            if row is not None:
                self.rows[(course_id, key, lang)] = replace(
                    row, status="reviewed", updated_by=reviewer
                )
                found += 1
        return found
