"""Learner views in a chosen language: translated texts with source fallback.

Only the texts change; ids, attempts, answers and progress are the same in every
language. A language the course does not offer (or its source language) shows
the source. Stale translations are still shown: an outdated translation reads
better than a language switch in the middle of a lesson; missing or blank ones
fall back to the source text.

Per source block of the published revision: a whole-block variant (with the
answer keys, grading data, media and files of the published source overlaid)
wins over field translations, which win over the source. Like field
translations, variants are read live; the block set and order always come from
the published revision, and a variant that no longer mirrors its published block
(made for a newer draft) is skipped in favour of the field translations.
"""

from collections.abc import Iterable
from dataclasses import replace
from typing import TypeVar
from uuid import UUID

from app.modules.lms.application.learning.revision_loading import (
    load_rendered,
    load_revision,
)
from app.modules.lms.application.learning.views import LearningCoursePageBaseView
from app.modules.lms.domain.block_variants import (
    VariantMismatchError,
    overlay_grading,
    parse_block,
)
from app.modules.lms.domain.learning.entities import LearningCourse
from app.modules.lms.domain.learning.live import (
    LiveManifest,
    RenderCache,
    RenderedRevision,
    render_revision,
)
from app.modules.lms.domain.step_content import (
    InteractiveVideoBlock,
    StepContent,
    VideoBlock,
)
from app.modules.lms.domain.translations import TranslationVariant, apply_translation
from app.modules.lms.ports.block_variant_store import BlockVariantStore
from app.modules.lms.ports.learning.unit_of_work import LearningUnitOfWork
from app.modules.lms.ports.translation_store import ContentTranslationStore

from pydantic import ValidationError

Entity = tuple[str, str]
PageT = TypeVar("PageT", bound=LearningCoursePageBaseView)
# Course texts and section/step titles: all an outline or a card shows.
OUTLINE_FIELDS = frozenset({"title", "description", "summary"})


def target_language(course: LearningCourse, lang: str | None) -> str | None:
    """Return ``lang`` when the course offers it besides its source, else None."""
    if not lang or lang == course.language or lang not in course.languages:
        return None
    return lang


def prefer_tracks(content: StepContent, lang: str | None) -> StepContent:
    """Make the caption track of ``lang`` the default and list its transcript first.

    Blocks without a track in that language keep their own default.
    """
    videos = [
        block
        for block in content.blocks
        if isinstance(block, VideoBlock | InteractiveVideoBlock)
    ]
    if not lang or not videos:
        return content
    result = content.model_copy(deep=True)
    for block in result.blocks:
        if isinstance(block, VideoBlock | InteractiveVideoBlock) and any(
            track.lang == lang for track in block.captions
        ):
            for track in block.captions:
                track.default = track.lang == lang
        if isinstance(block, InteractiveVideoBlock):
            block.transcripts.sort(key=lambda item: item.lang != lang)
    return result


class TextLookup:
    """Translated texts of some entities in one language."""

    def __init__(self, by_entity: dict[Entity, dict[str, TranslationVariant]]) -> None:
        """Store the variants by (entity kind, entity id) and field path."""
        self.by_entity = by_entity

    def variants(self, kind: str, entity_id: object) -> dict[str, TranslationVariant]:
        """Return the variants of one entity by field path."""
        return self.by_entity.get((kind, str(entity_id)), {})

    def text(self, kind: str, entity_id: object, path: str, source: str) -> str:
        """Return the translated field, or ``source`` when missing or blank."""
        variant = self.variants(kind, entity_id).get(path)
        return variant.text if variant is not None and variant.text.strip() else source


EMPTY = TextLookup({})


class LearnerTranslations:
    """Read translations for learner views."""

    def __init__(
        self, store: ContentTranslationStore, variants: BlockVariantStore
    ) -> None:
        """Store the field translation store and the block variant store."""
        self.store = store
        self.variants = variants

    async def lookup(
        self,
        course: LearningCourse,
        lang: str | None,
        entities: Iterable[Entity],
        fields: frozenset[str] | None = None,
    ) -> TextLookup:
        """Return the texts of ``entities`` in ``lang`` (empty for the source)."""
        target = target_language(course, lang)
        wanted = list(dict.fromkeys(entities))
        if target is None or not wanted:
            return EMPTY
        by_entity: dict[Entity, dict[str, TranslationVariant]] = {}
        stored = await self.store.list(
            course.id, lang=target, entities=wanted, fields=fields
        )
        for item in stored:
            key = (item.key.entity_kind, item.key.entity_id)
            by_entity.setdefault(key, {})[item.key.field_path] = TranslationVariant(
                item.text, item.source_hash
            )
        return TextLookup(by_entity)

    async def outline(
        self, course: LearningCourse, manifest: LiveManifest | None, lang: str | None
    ) -> TextLookup:
        """Return the texts of the course, its sections and step titles."""
        entities: list[Entity] = [("course", str(course.id))]
        for section in manifest.sections if manifest else ():
            entities.append(("section", section.id))
            entities.extend(("step", str(step.step_id)) for step in section.steps)
        return await self.lookup(course, lang, entities, OUTLINE_FIELDS)

    async def step(
        self,
        course: LearningCourse,
        step_id: UUID,
        content: StepContent,
        lang: str | None,
    ) -> StepContent:
        """Return the step content in ``lang`` with that language's tracks first."""
        target = target_language(course, lang)
        if target is not None:
            lookup = await self.lookup(course, target, [("step", str(step_id))])
            variants = lookup.variants("step", step_id)
            source = content
            if variants:
                content = apply_translation(content, target, {target: variants})
            content = await self._apply_variants(
                course, step_id, source, content, target
            )
        return prefer_tracks(content, lang)

    async def _apply_variants(
        self,
        course: LearningCourse,
        step_id: UUID,
        source: StepContent,
        content: StepContent,
        lang: str,
    ) -> StepContent:
        """Replace blocks that have a whole-block variant mirroring the source."""
        stored = {
            item.block_id: item
            for item in await self.variants.list(
                course.id, lang=lang, step_ids=[step_id]
            )
        }
        if not stored:
            return content
        blocks = list(content.blocks)
        for index, block in enumerate(source.blocks):
            item = stored.get(block.id)
            if item is None:
                continue
            try:
                blocks[index] = overlay_grading(block, parse_block(item.block))
            except (ValidationError, VariantMismatchError):
                continue
        return content.model_copy(update={"blocks": blocks})

    async def rendered(
        self,
        uow: LearningUnitOfWork,
        cache: RenderCache,
        course: LearningCourse,
        step_id: UUID,
        revision_id: UUID,
        lang: str | None,
    ) -> RenderedRevision:
        """Return the student render in ``lang``; no language uses the cache.

        Language renders are built per request and never cached, so the shared
        cache keeps holding the source render of each revision.
        """
        if not lang:
            return await load_rendered(uow, cache, revision_id)
        revision = await load_revision(uow, revision_id)
        content = await self.step(course, step_id, revision.content, lang)
        return render_revision(revision.id, content, revision.file_ids)

    async def attempt_content(
        self,
        uow: LearningUnitOfWork,
        step_id: UUID,
        content: StepContent,
        lang: str | None,
    ) -> StepContent:
        """Return a revision's content in ``lang`` for attempts and their review."""
        if not lang:
            return content
        step = await uow.steps.get(step_id)
        course = await uow.courses.get(step.course_id) if step else None
        if course is None:
            return content
        return await self.step(course, step_id, content, lang)

    async def page(
        self, course: LearningCourse, page: PageT, lang: str | None
    ) -> PageT:
        """Return the course page with course, section and step texts in ``lang``."""
        entities: list[Entity] = [("course", str(course.id))]
        for section in page.outline:
            entities.append(("section", section.id))
            entities.extend(("step", str(step.step_id)) for step in section.steps)
        lookup = await self.lookup(course, lang, entities, OUTLINE_FIELDS)
        if lookup is EMPTY:
            return page
        result = page.model_copy(deep=True)
        result.title = lookup.text("course", course.id, "title", result.title)
        result.description = lookup.text(
            "course", course.id, "description", result.description
        )
        result.summary = lookup.text("course", course.id, "summary", result.summary)
        for section in result.outline:
            section.title = lookup.text("section", section.id, "title", section.title)
            for step in section.steps:
                step.title = lookup.text("step", step.step_id, "title", step.title)
        return result


def translate_course(course: LearningCourse, lookup: TextLookup) -> LearningCourse:
    """Return the course with its title, description and summary translated."""
    if lookup is EMPTY:
        return course
    return replace(
        course,
        title=lookup.text("course", course.id, "title", course.title),
        description=lookup.text("course", course.id, "description", course.description),
        summary=lookup.text("course", course.id, "summary", course.summary),
    )


def translate_manifest(manifest: LiveManifest, lookup: TextLookup) -> LiveManifest:
    """Return the outline with translated section and step titles."""
    if lookup is EMPTY:
        return manifest
    return LiveManifest(
        sections=tuple(
            replace(
                section,
                title=lookup.text("section", section.id, "title", section.title),
                steps=tuple(
                    replace(
                        step,
                        title=lookup.text("step", step.step_id, "title", step.title),
                    )
                    for step in section.steps
                ),
            )
            for section in manifest.sections
        )
    )
