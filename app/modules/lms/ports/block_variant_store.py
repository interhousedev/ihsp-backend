"""Port: whole-block translation variants of steps (lms.step_block_variants)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from app.modules.lms.ports.translation_store import Origin, ReviewStatus


@dataclass(frozen=True, slots=True)
class BlockVariantWrite:
    """An insert or replacement of one block in one language."""

    course_id: UUID
    step_id: UUID
    block_id: str
    lang: str
    block: dict[str, Any]
    source_hash: str
    status: ReviewStatus
    origin: Origin
    updated_by: UUID | None


@dataclass(frozen=True, slots=True)
class StoredBlockVariant:
    """A stored block variant."""

    course_id: UUID
    step_id: UUID
    block_id: str
    lang: str
    block: dict[str, Any]
    source_hash: str
    status: ReviewStatus
    origin: Origin
    updated_by: UUID | None
    updated_at: datetime | None


class BlockVariantStore(Protocol):
    """Variants keyed by (step, block id, language); a write replaces the block."""

    async def list(
        self,
        course_id: UUID,
        *,
        lang: str | None = None,
        step_ids: list[UUID] | None = None,
    ) -> list[StoredBlockVariant]:
        """Return the variants of a course, optionally of one language and steps."""
        ...

    async def upsert(self, item: BlockVariantWrite) -> StoredBlockVariant:
        """Insert or replace the variant; return it."""
        ...

    async def delete(self, step_id: UUID, block_id: str, lang: str) -> bool:
        """Delete the variant; return whether it existed."""
        ...

    async def mark_reviewed(
        self, step_id: UUID, block_id: str, lang: str, reviewer: UUID
    ) -> StoredBlockVariant | None:
        """Mark the variant reviewed; return it, or None when it does not exist."""
        ...
