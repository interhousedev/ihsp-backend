"""Use case: answer a question of an interactive video block."""

from uuid import UUID

from app.modules.lms.application.learning.audience import AudienceGate
from app.modules.lms.application.learning.next_card import require_enrolled
from app.modules.lms.application.learning.revision_loading import load_revision
from app.modules.lms.application.learning.step_completion import StepCompletion
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.application.learning.views import (
    LearningBlockResultView,
    LearningInteractionAnswerView,
    LearningInteractionResultView,
)
from app.modules.lms.domain.learning.block_results import (
    record_answer,
    result_key,
    stored_result,
)
from app.modules.lms.domain.learning.errors import (
    BlockNotFoundError,
    InteractionNotFoundError,
)
from app.modules.lms.domain.step_content import InteractiveVideoBlock
from app.shared.actor import Actor
from app.shared.clock import Clock


class AnswerInteraction:
    """Grade the answer against the live revision and keep it in the step state."""

    def __init__(
        self,
        uow_factory: UowFactory,
        clock: Clock,
        completion: StepCompletion,
        gate: AudienceGate,
    ) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.clock = clock
        self.completion = completion
        self.gate = gate

    async def execute(
        self,
        actor: Actor,
        step_id: UUID,
        block_id: str,
        interaction_id: str,
        option_ids: list[str],
    ) -> LearningInteractionResultView:
        """Return whether the answer is right and the block's result so far.

        Only the first answer to a question counts; repeating it returns the
        stored answer.
        """
        now = self.clock.now()
        async with self.uow_factory() as uow:
            context = await require_enrolled(uow, actor, step_id, self.gate)
            revision = await load_revision(uow, context.live_step.revision_id)
            block = next(
                (
                    b
                    for b in revision.content.blocks
                    if isinstance(b, InteractiveVideoBlock) and b.id == block_id
                ),
                None,
            )
            if block is None:
                raise BlockNotFoundError(params={"block_id": block_id})
            state = await uow.states.get(actor.user_id, step_id)
            previous = stored_result(state.cards if state else {}, block_id)
            try:
                record = record_answer(block, previous, interaction_id, option_ids)
            except KeyError as exc:
                raise InteractionNotFoundError(
                    params={"interaction_id": interaction_id}
                ) from exc
            await uow.states.save_card(
                actor.user_id, step_id, result_key(block_id), record, now=now
            )
            await self.completion.after_block_result(uow, actor.user_id, step_id, now)
            await uow.commit()
        interaction = next(i for i in block.interactions if i.id == interaction_id)
        answer = LearningInteractionAnswerView(**record["answers"][interaction_id])
        chosen = set(answer.option_ids)
        return LearningInteractionResultView(
            answer=answer,
            correct_option_ids=sorted(o.id for o in interaction.options if o.correct),
            result=LearningBlockResultView(
                score=float(record["score"]),
                max_score=float(record["max_score"]),
                completed=bool(record["completed"]),
            ),
            feedback=(
                interaction.feedback_correct
                if answer.correct
                else interaction.feedback_incorrect
            ),
            option_feedback={
                o.id: o.feedback
                for o in interaction.options
                if o.id in chosen and o.feedback
            },
        )
