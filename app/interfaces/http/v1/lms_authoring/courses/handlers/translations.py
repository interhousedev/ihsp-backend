"""Translation routes: read the fields of a language, edit, review, AI drafts."""

from typing import Annotated, Literal
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_container
from app.interfaces.http.v1.lms_authoring.dependencies import ActorDep, AuthoringDep
from app.modules.lms.application.authoring.translations import (
    TranslationJobView,
    TranslationsView,
)
from app.modules.lms.ports.translation_store import FieldKey

from fastapi import Depends, Query
from pydantic import BaseModel, Field

Lang = Literal["en", "uz", "ru"]
EntityKind = Literal["course", "section", "module", "step"]


class TranslationKey(BaseModel):
    """One translatable field."""

    entity_kind: EntityKind
    entity_id: str = Field(min_length=1, max_length=64)
    field_path: str = Field(min_length=1, max_length=200)

    def key(self) -> FieldKey:
        """Return the store key."""
        return FieldKey(self.entity_kind, self.entity_id, self.field_path)


class TranslationItem(TranslationKey):
    """A human translation of one field."""

    text: str = Field(max_length=60_000)


class SaveTranslationsBody(BaseModel):
    """Translations to store; they count as reviewed."""

    lang: Lang
    items: list[TranslationItem] = Field(min_length=1, max_length=500)


class ReviewTranslationsBody(BaseModel):
    """Fields whose drafts the teacher accepts."""

    lang: Lang
    items: list[TranslationKey] = Field(min_length=1, max_length=500)


class TranslationDraftBody(BaseModel):
    """Draft one language with AI, for the whole course or one step."""

    lang: Lang
    step_id: UUID | None = None


async def get_translations(
    course_id: UUID,
    actor: ActorDep,
    authoring: AuthoringDep,
    lang: Lang = Query(),
    step_id: UUID | None = None,
) -> TranslationsView:
    """Return every source field with its translation and state."""
    return await authoring.get_translations.execute(actor, course_id, lang, step_id)


async def save_translations(
    course_id: UUID,
    body: SaveTranslationsBody,
    actor: ActorDep,
    authoring: AuthoringDep,
) -> TranslationsView:
    """Store the translations; return the touched fields."""
    items = [(item.key(), item.text) for item in body.items]
    return await authoring.save_translations.execute(actor, course_id, body.lang, items)


async def review_translations(
    course_id: UUID,
    body: ReviewTranslationsBody,
    actor: ActorDep,
    authoring: AuthoringDep,
) -> TranslationsView:
    """Mark the drafts reviewed; return the touched fields."""
    keys = [item.key() for item in body.items]
    return await authoring.review_translations.execute(
        actor, course_id, body.lang, keys
    )


async def draft_translations(
    course_id: UUID,
    body: TranslationDraftBody,
    actor: ActorDep,
    container: Annotated[Container, Depends(get_container)],
) -> TranslationJobView:
    """Queue an AI draft; a repeat within 5 minutes returns the same job."""
    start = container.lms_lesson_ai.start_translation_draft
    return await start.execute(actor, course_id, body.lang, body.step_id)
