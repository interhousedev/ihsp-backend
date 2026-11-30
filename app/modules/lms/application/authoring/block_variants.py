"""Use cases: whole-block translation variants of a step (read, save, delete, review).

A variant is a full copy of one block of the step draft in a translation language
of the course. It must mirror its source (type and nested ids); answer keys,
grading settings, media and files are always taken from the source, so saving
normalizes the variant with the source's grading data. A variant is stale when
the source block changed since it was saved. Learners see variants the same way
as field translations: live, applied to the blocks of the published revision.
"""

from typing import Any, Literal
from uuid import UUID

from app.modules.lms.application.authoring.access import (
    access_to,
    load_course,
    load_step,
)
from app.modules.lms.application.authoring.uow_factory import UowFactory
from app.modules.lms.application.html_images import image_file_ids
from app.modules.lms.domain.authoring.entities import Course, CourseStep
from app.modules.lms.domain.authoring.errors import (
    BlockVariantInvalidError,
    BlockVariantNotFoundError,
    StepNotFoundError,
    TranslationLanguageInvalidError,
)
from app.modules.lms.domain.authoring.permissions import EDIT, VIEW_DRAFTS
from app.modules.lms.domain.block_variants import (
    VariantMismatchError,
    block_hash,
    overlay_grading,
    parse_block,
)
from app.modules.lms.domain.step_content import Block, StepContent
from app.modules.lms.ports.block_variant_store import (
    BlockVariantStore,
    BlockVariantWrite,
    StoredBlockVariant,
)
from app.modules.lms.ports.translation_store import Origin, ReviewStatus
from app.shared.actor import Actor
from app.shared.lms_scopes import COURSES_WRITE

from pydantic import BaseModel, ValidationError


class BlockVariantView(BaseModel):
    """One block of the step draft with its variant in the target language."""

    block_id: str
    block_type: str
    lang: str
    # The source block: "copy from source" starts editing from this.
    source: dict[str, Any]
    block: dict[str, Any] | None
    status: Literal["missing", "stale", "current"]
    review: ReviewStatus | None
    origin: Origin | None


class BlockVariantsView(BaseModel):
    """The blocks of a step draft and their variants in one language."""

    step_id: UUID
    source_lang: str
    lang: str
    blocks: list[BlockVariantView]


def _view(
    source: Block, lang: str, stored: StoredBlockVariant | None
) -> BlockVariantView:
    if stored is None:
        status: Literal["missing", "stale", "current"] = "missing"
    elif stored.source_hash != block_hash(source):
        status = "stale"
    else:
        status = "current"
    return BlockVariantView(
        block_id=source.id,
        block_type=source.type,
        lang=lang,
        source=source.model_dump(mode="json"),
        block=stored.block if stored else None,
        status=status,
        review=stored.status if stored else None,
        origin=stored.origin if stored else None,
    )


class _Base:
    def __init__(self, uow_factory: UowFactory, store: BlockVariantStore) -> None:
        """Store the collaborators."""
        self.uow_factory = uow_factory
        self.store = store

    async def _load(
        self, actor: Actor, course_id: UUID, step_id: UUID, lang: str, *, write: bool
    ) -> tuple[Course, CourseStep, StepContent]:
        """Check the course permission and language; return course, step, draft."""
        async with self.uow_factory() as uow:
            course = await load_course(uow, course_id)
            access = await access_to(uow, actor, course_id)
            step = await load_step(uow, step_id)
        if write:
            access.require(EDIT)
            access.require_scope(COURSES_WRITE)
        else:
            access.require(EDIT, VIEW_DRAFTS)
            access.require_read_scope()
        if step.course_id != course.id:
            raise StepNotFoundError(params={"step_id": str(step_id)})
        if lang not in course.languages or lang == course.language:
            raise TranslationLanguageInvalidError(
                params={"field": "lang", "lang": lang}
            )
        return course, step, StepContent.model_validate(step.draft)

    async def _stored(
        self, course_id: UUID, step_id: UUID, lang: str
    ) -> dict[str, StoredBlockVariant]:
        items = await self.store.list(course_id, lang=lang, step_ids=[step_id])
        return {item.block_id: item for item in items}


def _source_block(content: StepContent, block_id: str) -> Block:
    for block in content.blocks:
        if block.id == block_id:
            return block
    raise BlockVariantNotFoundError(params={"block_id": block_id})


class GetBlockVariants(_Base):
    """Every block of the step draft with its variant in one language."""

    async def execute(
        self, actor: Actor, course_id: UUID, step_id: UUID, lang: str
    ) -> BlockVariantsView:
        """Return the blocks in draft order with source, variant and state."""
        course, _, content = await self._load(
            actor, course_id, step_id, lang, write=False
        )
        stored = await self._stored(course.id, step_id, lang)
        return BlockVariantsView(
            step_id=step_id,
            source_lang=course.language,
            lang=lang,
            blocks=[
                _view(block, lang, stored.get(block.id)) for block in content.blocks
            ],
        )


def normalize_variant(source: Block, data: dict[str, Any]) -> Block:
    """Parse the variant JSON, check it against the source, overlay grading data.

    Raises:
        BlockVariantInvalidError: Invalid block JSON or a structure mismatch.
    """
    try:
        variant = parse_block({**data, "id": source.id})
        result = overlay_grading(source, variant)
    except ValidationError as error:
        raise BlockVariantInvalidError(
            params={"block_id": source.id, "reason": "content"}
        ) from error
    except VariantMismatchError as error:
        raise BlockVariantInvalidError(
            params={"block_id": source.id, "reason": error.reason}
        ) from error
    # A step shows only images it already recorded: no new images in a variant.
    if not image_file_ids([result]) <= image_file_ids([source]):
        raise BlockVariantInvalidError(
            params={"block_id": source.id, "reason": "images"}
        )
    return result


class SaveBlockVariant(_Base):
    """Store a whole-block variant; a repeat with the same key replaces it."""

    async def execute(
        self,
        actor: Actor,
        course_id: UUID,
        step_id: UUID,
        block_id: str,
        lang: str,
        block: dict[str, Any],
    ) -> BlockVariantView:
        """Check and normalize the block, store it as a reviewed human edit."""
        course, _, content = await self._load(
            actor, course_id, step_id, lang, write=True
        )
        source = _source_block(content, block_id)
        variant = normalize_variant(source, block)
        stored = await self.store.upsert(
            BlockVariantWrite(
                course_id=course.id,
                step_id=step_id,
                block_id=block_id,
                lang=lang,
                block=variant.model_dump(mode="json"),
                source_hash=block_hash(source),
                status="reviewed",
                origin="human",
                updated_by=actor.user_id,
            )
        )
        return _view(source, lang, stored)


class DeleteBlockVariant(_Base):
    """Remove a variant; the block falls back to field translations."""

    async def execute(
        self, actor: Actor, course_id: UUID, step_id: UUID, block_id: str, lang: str
    ) -> None:
        """Delete the variant or raise BlockVariantNotFoundError."""
        await self._load(actor, course_id, step_id, lang, write=True)
        if not await self.store.delete(step_id, block_id, lang):
            raise BlockVariantNotFoundError(params={"block_id": block_id})


class ReviewBlockVariant(_Base):
    """Mark a variant reviewed."""

    async def execute(
        self, actor: Actor, course_id: UUID, step_id: UUID, block_id: str, lang: str
    ) -> BlockVariantView:
        """Mark it reviewed; return it in the GET shape."""
        _, _, content = await self._load(actor, course_id, step_id, lang, write=True)
        source = _source_block(content, block_id)
        stored = await self.store.mark_reviewed(step_id, block_id, lang, actor.user_id)
        if stored is None:
            raise BlockVariantNotFoundError(params={"block_id": block_id})
        return _view(source, lang, stored)
