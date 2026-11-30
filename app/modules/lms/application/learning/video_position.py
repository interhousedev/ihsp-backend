"""Use cases: keep and return where a student stopped in an interactive video.

The position lives in the step state next to the block result, under its own
key, so it never counts toward scores or completion.
"""

from uuid import UUID

from app.modules.lms.application.learning.audience import AudienceGate
from app.modules.lms.application.learning.next_card import require_enrolled
from app.modules.lms.application.learning.revision_loading import load_revision
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.domain.learning.block_results import (
    position_key,
    stored_position,
)
from app.modules.lms.domain.learning.errors import BlockNotFoundError
from app.modules.lms.domain.step_content import InteractiveVideoBlock
from app.modules.lms.ports.learning.unit_of_work import LearningUnitOfWork
from app.shared.actor import Actor
from app.shared.clock import Clock

from pydantic import BaseModel, Field


class LearningVideoPositionView(BaseModel):
    """Where the student stopped in an interactive video, in seconds."""

    position_sec: float = Field(default=0.0, ge=0, le=24 * 3600)


async def _require_video(
    uow: LearningUnitOfWork,
    actor: Actor,
    step_id: UUID,
    block_id: str,
    gate: AudienceGate,
) -> None:
    """Raise unless the student may open the step and it has this video block."""
    context = await require_enrolled(uow, actor, step_id, gate)
    revision = await load_revision(uow, context.live_step.revision_id)
    if not any(
        isinstance(b, InteractiveVideoBlock) and b.id == block_id
        for b in revision.content.blocks
    ):
        raise BlockNotFoundError(params={"block_id": block_id})


class GetVideoPosition:
    """Return the saved position of an interactive video block."""

    def __init__(self, uow_factory: UowFactory, gate: AudienceGate) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.gate = gate

    async def execute(
        self, actor: Actor, step_id: UUID, block_id: str
    ) -> LearningVideoPositionView:
        """Return the position, 0 when the student has not watched yet."""
        async with self.uow_factory() as uow:
            await _require_video(uow, actor, step_id, block_id, self.gate)
            state = await uow.states.get(actor.user_id, step_id)
            return LearningVideoPositionView(
                position_sec=stored_position(state.cards if state else {}, block_id)
            )


class SaveVideoPosition:
    """Store the position of an interactive video block."""

    def __init__(
        self, uow_factory: UowFactory, clock: Clock, gate: AudienceGate
    ) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.clock = clock
        self.gate = gate

    async def execute(
        self, actor: Actor, step_id: UUID, block_id: str, position_sec: float
    ) -> LearningVideoPositionView:
        """Replace the saved position (the latest one wins, like a bookmark)."""
        now = self.clock.now()
        async with self.uow_factory() as uow:
            await _require_video(uow, actor, step_id, block_id, self.gate)
            await uow.states.save_card(
                actor.user_id,
                step_id,
                position_key(block_id),
                {"position_sec": position_sec},
                now=now,
            )
            await uow.commit()
        return LearningVideoPositionView(position_sec=position_sec)
