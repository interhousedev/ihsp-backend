"""LMS Course tools for content translations: read, save, review, AI draft.

Field translations, and whole-block variants: a full translated copy of one block
whose answers, grading settings, media and files always come from the source.
They wrap the translation use cases, which check the course permission and scopes
(read: edit or view drafts; write: edit and lms.courses.write).
"""

from typing import Annotated, Any, Literal
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.lms.course_scope import ensure_course
from app.interfaces.mcp.toolkit import ToolKit
from app.modules.lms.ports.translation_store import FieldKey
from app.shared.lms_scopes import COURSES_READ, COURSES_WRITE

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import BaseModel, Field

Lang = Literal["en", "uz", "ru"]
EntityKind = Literal["course", "section", "module", "step"]


class TranslationKeyInput(BaseModel):
    """One translatable field, as get_translations lists it."""

    entity_kind: EntityKind
    entity_id: str = Field(min_length=1, max_length=64)
    field_path: str = Field(min_length=1, max_length=200)

    def key(self) -> FieldKey:
        """Return the store key."""
        return FieldKey(self.entity_kind, self.entity_id, self.field_path)


class TranslationItemInput(TranslationKeyInput):
    """A translation of one field."""

    text: str = Field(max_length=60_000)


def _services(kit: ToolKit) -> Any:  # noqa: ANN401 - AuthoringServices
    if kit.deps.lms_translations is None:
        raise ToolError("Translations are not available on this server.")
    return kit.deps.lms_translations


def register(kit: ToolKit) -> None:
    """Register the field translation and block variant tools."""

    @kit.tool(COURSES_READ, log=LogSpec(keep=("course_id", "lang")))
    async def get_translations(
        course_id: Annotated[UUID, Field(description="Course id.")],
        lang: Annotated[Lang, Field(description="Target language.")],
        step_id: Annotated[UUID | None, Field(description="Only this step.")] = None,
    ) -> dict[str, Any]:
        """List every source field with its translation and state.

        A state is missing, stale (the source changed) or current. Use the keys
        (entity_kind, entity_id, field_path) with save_translations.
        """
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        view = await _services(kit).get_translations.execute(
            actor, course_id, lang, step_id
        )
        return dict(view.model_dump(mode="json"))

    @kit.tool(COURSES_WRITE, read_only=False, log=LogSpec(keep=("course_id", "lang")))
    async def save_translations(
        course_id: Annotated[UUID, Field(description="Course id.")],
        lang: Annotated[Lang, Field(description="Target language.")],
        items: Annotated[
            list[TranslationItemInput], Field(min_length=1, max_length=500)
        ],
    ) -> dict[str, Any]:
        """Store translations (they count as reviewed); saving again overwrites."""
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        pairs = [(item.key(), item.text) for item in items]
        view = await _services(kit).save_translations.execute(
            actor, course_id, lang, pairs
        )
        return dict(view.model_dump(mode="json"))

    @kit.tool(COURSES_WRITE, read_only=False, log=LogSpec(keep=("course_id", "lang")))
    async def review_translations(
        course_id: Annotated[UUID, Field(description="Course id.")],
        lang: Annotated[Lang, Field(description="Target language.")],
        items: Annotated[
            list[TranslationKeyInput], Field(min_length=1, max_length=500)
        ],
    ) -> dict[str, Any]:
        """Mark AI-drafted translations as reviewed."""
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        keys = [item.key() for item in items]
        view = await _services(kit).review_translations.execute(
            actor, course_id, lang, keys
        )
        return dict(view.model_dump(mode="json"))

    @kit.tool(COURSES_WRITE, read_only=False, log=LogSpec(keep=("course_id", "lang")))
    async def draft_translations(
        course_id: Annotated[UUID, Field(description="Course id.")],
        lang: Annotated[Lang, Field(description="Target language.")],
        step_id: Annotated[UUID | None, Field(description="Only this step.")] = None,
    ) -> dict[str, Any]:
        """Queue an AI draft of missing and stale fields; returns the job id.

        A repeat within 5 minutes returns the same job. Drafts need review.
        """
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        start = kit.deps.lms_translation_draft
        if start is None:
            raise ToolError("AI translation drafts are not available here.")
        view = await start.execute(actor, course_id, lang, step_id)
        return dict(view.model_dump(mode="json"))

    _register_block_variants(kit)


BlockId = Annotated[str, Field(min_length=1, max_length=64, description="Block id.")]
VARIANT_LOG = LogSpec(keep=("course_id", "step_id", "lang"))


def _register_block_variants(kit: ToolKit) -> None:
    """Register get/save/delete/review_block_variant."""

    @kit.tool(COURSES_READ, log=LogSpec(keep=("course_id", "step_id", "lang")))
    async def get_block_variants(
        course_id: Annotated[UUID, Field(description="Course id.")],
        step_id: Annotated[UUID, Field(description="Step id.")],
        lang: Annotated[Lang, Field(description="Target language.")],
    ) -> dict[str, Any]:
        """List the blocks of the step draft with their whole-block variant.

        Each block has its source JSON, the variant (or null) and a state:
        missing, stale (the source block changed) or current. Learners in that
        language see the variant instead of the field translations of the block.
        """
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        view = await _services(kit).get_block_variants.execute(
            actor, course_id, step_id, lang
        )
        return dict(view.model_dump(mode="json"))

    @kit.tool(COURSES_WRITE, read_only=False, log=VARIANT_LOG)
    async def save_block_variant(
        course_id: Annotated[UUID, Field(description="Course id.")],
        step_id: Annotated[UUID, Field(description="Step id.")],
        block_id: BlockId,
        lang: Annotated[Lang, Field(description="Target language.")],
        block: Annotated[
            dict[str, Any],
            Field(description="The full translated block, same type and nested ids."),
        ],
    ) -> dict[str, Any]:
        """Store a whole-block translation; saving again replaces it.

        Start from the `source` of get_block_variants and rewrite the texts only:
        the type and the ids of questions, options, cards and the like must stay.
        Answers, grading, media and files are always taken from the source.
        """
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        view = await _services(kit).save_block_variant.execute(
            actor, course_id, step_id, block_id, lang, block
        )
        return dict(view.model_dump(mode="json"))

    @kit.tool(COURSES_WRITE, read_only=False, destructive=True, log=VARIANT_LOG)
    async def delete_block_variant(
        course_id: Annotated[UUID, Field(description="Course id.")],
        step_id: Annotated[UUID, Field(description="Step id.")],
        block_id: BlockId,
        lang: Annotated[Lang, Field(description="Target language.")],
    ) -> dict[str, Any]:
        """Delete a block variant; the block falls back to field translations."""
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        await _services(kit).delete_block_variant.execute(
            actor, course_id, step_id, block_id, lang
        )
        return {"deleted": True, "block_id": block_id, "lang": lang}

    @kit.tool(COURSES_WRITE, read_only=False, log=VARIANT_LOG)
    async def review_block_variant(
        course_id: Annotated[UUID, Field(description="Course id.")],
        step_id: Annotated[UUID, Field(description="Step id.")],
        block_id: BlockId,
        lang: Annotated[Lang, Field(description="Target language.")],
    ) -> dict[str, Any]:
        """Mark a block variant reviewed."""
        actor = current_actor()
        await ensure_course(kit, actor, course_id)
        view = await _services(kit).review_block_variant.execute(
            actor, course_id, step_id, block_id, lang
        )
        return dict(view.model_dump(mode="json"))
