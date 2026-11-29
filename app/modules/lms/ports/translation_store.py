"""Port: translated fields of course content (lms.content_translations)."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

ReviewStatus = Literal["draft", "reviewed"]
Origin = Literal["ai", "human"]


@dataclass(frozen=True, slots=True)
class FieldKey:
    """One translatable field: the entity it belongs to and its stable path."""

    entity_kind: str
    entity_id: str
    field_path: str


@dataclass(frozen=True, slots=True)
class StoredTranslation:
    """A stored translated field."""

    key: FieldKey
    lang: str
    text: str
    source_hash: str
    status: ReviewStatus
    origin: Origin
    updated_by: UUID | None
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class TranslationWrite:
    """An insert or replacement of one translated field."""

    key: FieldKey
    lang: str
    text: str
    source_hash: str
    status: ReviewStatus
    origin: Origin
    updated_by: UUID | None


class ContentTranslationStore(Protocol):
    """Translations of one course; a write replaces the field in that language."""

    async def list(
        self,
        course_id: UUID,
        *,
        lang: str | None = None,
        entities: Sequence[tuple[str, str]] | None = None,
        fields: Collection[str] | None = None,
    ) -> list[StoredTranslation]:
        """Return the translations, optionally of one language, entities and paths."""
        ...

    async def upsert(self, course_id: UUID, items: Sequence[TranslationWrite]) -> None:
        """Insert or replace the fields."""
        ...

    async def mark_reviewed(
        self,
        course_id: UUID,
        lang: str,
        keys: Sequence[FieldKey],
        reviewer: UUID,
    ) -> int:
        """Mark the fields reviewed; return how many existed."""
        ...
