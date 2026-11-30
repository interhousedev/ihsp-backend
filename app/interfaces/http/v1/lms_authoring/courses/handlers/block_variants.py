"""Block variant routes: whole-block translations of a step, per language."""

from typing import Any, Literal
from uuid import UUID

from app.interfaces.http.v1.lms_authoring.dependencies import ActorDep, AuthoringDep
from app.modules.lms.application.authoring.block_variants import (
    BlockVariantsView,
    BlockVariantView,
)

from fastapi import Path, Query
from pydantic import BaseModel

Lang = Literal["en", "uz", "ru"]


class BlockVariantBody(BaseModel):
    """The full translated block; grading data is taken from the source."""

    block: dict[str, Any]


async def get_block_variants(
    course_id: UUID,
    step_id: UUID,
    actor: ActorDep,
    authoring: AuthoringDep,
    lang: Lang = Query(),
) -> BlockVariantsView:
    """Return every block of the step draft with its variant in ``lang``."""
    return await authoring.get_block_variants.execute(actor, course_id, step_id, lang)


async def save_block_variant(
    course_id: UUID,
    step_id: UUID,
    lang: Lang,
    body: BlockVariantBody,
    actor: ActorDep,
    authoring: AuthoringDep,
    block_id: str = Path(min_length=1, max_length=64),
) -> BlockVariantView:
    """Store the variant (idempotent per step, block and language)."""
    return await authoring.save_block_variant.execute(
        actor, course_id, step_id, block_id, lang, body.block
    )


async def delete_block_variant(
    course_id: UUID,
    step_id: UUID,
    lang: Lang,
    actor: ActorDep,
    authoring: AuthoringDep,
    block_id: str = Path(min_length=1, max_length=64),
) -> None:
    """Remove the variant; the block falls back to field translations."""
    await authoring.delete_block_variant.execute(
        actor, course_id, step_id, block_id, lang
    )


async def review_block_variant(
    course_id: UUID,
    step_id: UUID,
    lang: Lang,
    actor: ActorDep,
    authoring: AuthoringDep,
    block_id: str = Path(min_length=1, max_length=64),
) -> BlockVariantView:
    """Mark the variant reviewed."""
    return await authoring.review_block_variant.execute(
        actor, course_id, step_id, block_id, lang
    )
