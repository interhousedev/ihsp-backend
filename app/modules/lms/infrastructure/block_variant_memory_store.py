"""BlockVariantStore in memory, for processes and tests without Postgres."""

import copy
from dataclasses import replace
from uuid import UUID

from app.modules.lms.ports.block_variant_store import (
    BlockVariantWrite,
    StoredBlockVariant,
)


class MemoryBlockVariantStore:
    """Keeps the variants in a dict keyed by (step, block id, language)."""

    def __init__(self) -> None:
        """Start empty."""
        self.rows: dict[tuple[UUID, str, str], StoredBlockVariant] = {}

    async def list(
        self,
        course_id: UUID,
        *,
        lang: str | None = None,
        step_ids: list[UUID] | None = None,
    ) -> list[StoredBlockVariant]:
        """Return the variants of a course, optionally of one language and steps."""
        return [
            row
            for row in self.rows.values()
            if row.course_id == course_id
            and (lang is None or row.lang == lang)
            and (step_ids is None or row.step_id in step_ids)
        ]

    async def upsert(self, item: BlockVariantWrite) -> StoredBlockVariant:
        """Insert or replace the variant; return it."""
        stored = StoredBlockVariant(
            course_id=item.course_id,
            step_id=item.step_id,
            block_id=item.block_id,
            lang=item.lang,
            block=copy.deepcopy(item.block),
            source_hash=item.source_hash,
            status=item.status,
            origin=item.origin,
            updated_by=item.updated_by,
            updated_at=None,
        )
        self.rows[(item.step_id, item.block_id, item.lang)] = stored
        return stored

    async def delete(self, step_id: UUID, block_id: str, lang: str) -> bool:
        """Delete the variant; return whether it existed."""
        return self.rows.pop((step_id, block_id, lang), None) is not None

    async def mark_reviewed(
        self, step_id: UUID, block_id: str, lang: str, reviewer: UUID
    ) -> StoredBlockVariant | None:
        """Mark the variant reviewed; return it, or None when it does not exist."""
        row = self.rows.get((step_id, block_id, lang))
        if row is None:
            return None
        row = replace(row, status="reviewed", updated_by=reviewer)
        self.rows[(step_id, block_id, lang)] = row
        return row
