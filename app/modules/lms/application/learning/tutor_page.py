"""The page context of the step tutor: what the student sees next to the chat.

The browser sends ids only (the block in focus, an attempt); the server loads the
student's own attempt through `GetAttempt`, so correct answers and explanations
reach the model only when the test's `show_answers` rule already shows them to the
student. The code draft is the student's saved draft; the output of the last run
exists only in the browser and is passed through as the student's own text.
"""

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.modules.lms.application.learning.get_attempt import GetAttempt
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.application.learning.views import (
    LearningAttemptQuestionView,
    LearningAttemptReviewView,
    LearningReviewItemView,
)
from app.modules.lms.domain.learning.entities import Attempt
from app.modules.lms.domain.learning.errors import AttemptNotFoundError
from app.modules.lms.domain.step_content import CodeBlock, StepContent
from app.modules.lms.ports.learning.code_draft_store import CodeDraftStore
from app.shared.actor import Actor
from app.shared.base_error import ValidationFailedError

SOURCE_MAX_CHARS = 6_000
OUTPUT_MAX_CHARS = 2_000


@dataclass(frozen=True, slots=True)
class PageRef:
    """What the student has open: ids the server resolves, and the last run output."""

    block_id: str | None = None
    attempt_id: UUID | None = None
    code_output: str | None = None


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _question(
    number: int,
    question: LearningAttemptQuestionView,
    answer: dict[str, Any] | None,
    item: LearningReviewItemView | None,
) -> list[str]:
    status = "" if item is None else (" correct" if item.correct else " wrong")
    lines = [f"Question {number} ({question.type},{status}): {question.prompt}"]
    for label, rows in (
        ("Options", question.options),
        ("Left", question.lefts),
        ("Right", question.rights),
    ):
        if rows:
            lines.append(
                f"{label}: "
                + "; ".join(f"[{r.get('id', '')}] {r.get('text', '')}" for r in rows)
            )
    lines.append("Student's answer: " + (_json(answer) if answer else "(no answer)"))
    if item is not None and item.correct_answer is not None:
        lines.append("Correct answer: " + _json(item.correct_answer))
    if item is not None and item.explanation:
        lines.append("Explanation: " + item.explanation)
    return lines


def attempt_text(
    view: LearningAttemptReviewView, only_question: str | None = None
) -> str:
    """Return the attempt as the student may see it.

    `only_question` limits it to one question.
    """
    review = {item.question_id: item for item in view.review or []}
    lines = [
        f"The student's latest attempt: score {view.score:g} of "
        f"{view.max_score:g}, {'passed' if view.passed else 'not passed'}."
    ]
    for number, question in enumerate(view.questions, 1):
        if only_question is not None and question.id != only_question:
            continue
        lines.extend(
            _question(
                number,
                question,
                view.answers.get(question.id),
                review.get(question.id),
            )
        )
    return "\n".join(lines)


def question_prompt(view: LearningAttemptReviewView, question_id: str) -> str:
    """Return the prompt of a question of the attempt; unknown ids are invalid."""
    for question in view.questions:
        if question.id == question_id:
            return question.prompt
    raise ValidationFailedError(params={"field": "question_id"})


class TutorPage:
    """Load the page context of a step for its student."""

    def __init__(
        self, uow_factory: UowFactory, attempts: GetAttempt, drafts: CodeDraftStore
    ) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.attempts = attempts
        self.drafts = drafts

    async def attempt(
        self, actor: Actor, step_id: UUID, attempt_id: UUID, language: str
    ) -> LearningAttemptReviewView:
        """Return the student's own submitted attempt, reveal rules applied."""
        async with self.uow_factory() as uow:
            found = await uow.attempts.get(attempt_id)
        if found is None or found.user_id != actor.user_id or found.step_id != step_id:
            raise AttemptNotFoundError(params={"attempt_id": str(attempt_id)})
        return await self.attempts.execute(actor, attempt_id, language)

    async def _latest(
        self, actor: Actor, step_id: UUID, block_id: str
    ) -> Attempt | None:
        async with self.uow_factory() as uow:
            found = await uow.attempts.list_for_step(actor.user_id, step_id)
        submitted = [
            a for a in found if a.block_id == block_id and a.submitted_at is not None
        ]
        return submitted[-1] if submitted else None

    async def text(
        self,
        actor: Actor,
        step_id: UUID,
        content: StepContent,
        page: PageRef,
        language: str,
    ) -> str:
        """Return the page context for the prompt; empty when nothing is open."""
        parts: list[str] = []
        block = next((b for b in content.blocks if b.id == page.block_id), None)
        if block is not None:
            parts.append(f"Block in focus: {block.id} ({block.type}).")
        attempt_id = page.attempt_id
        if attempt_id is None and block is not None:
            latest = await self._latest(actor, step_id, block.id)
            attempt_id = None if latest is None else latest.id
        if attempt_id is not None:
            view = await self.attempt(actor, step_id, attempt_id, language)
            parts.append(attempt_text(view))
        if isinstance(block, CodeBlock):
            draft = await self.drafts.get(actor.user_id, step_id, block.id)
            if draft is not None and draft.source.strip():
                parts.append(
                    f"The student's code in block {block.id}:\n"
                    f"{draft.source[:SOURCE_MAX_CHARS]}"
                )
                if draft.stdin.strip():
                    parts.append(f"Input: {draft.stdin[:OUTPUT_MAX_CHARS]}")
            if page.code_output and page.code_output.strip():
                parts.append(
                    "Output of the student's last run:\n"
                    f"{page.code_output[:OUTPUT_MAX_CHARS]}"
                )
        return "\n\n".join(parts)
