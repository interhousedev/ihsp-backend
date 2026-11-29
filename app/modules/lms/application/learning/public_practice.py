"""Use cases: guests practise in a public course without an account.

A guest keeps progress only in the browser, so nothing here is stored. A test
"attempt" is a variant drawn from a fresh id; checking it rebuilds the same
variant from that id and grades the answers. Correct answers follow the test's
``show_answers`` rule with unlimited attempts (the server cannot count a
guest's attempts), so "after the last attempt" never reveals them. Isolated
code blocks are graded in the sandbox and the score is only returned.
"""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from app.modules.lms.application.learning.attempt_presenter import (
    attempt_result,
    attempt_view,
)
from app.modules.lms.application.learning.audience import AudienceGate
from app.modules.lms.application.learning.grade_code import (
    GradeSlots,
    LearningGradeView,
    isolated_block,
    run_grade,
)
from app.modules.lms.application.learning.revision_loading import (
    find_test_block,
    load_revision,
)
from app.modules.lms.application.learning.step_context import load_live_step
from app.modules.lms.application.learning.translated import LearnerTranslations
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.application.learning.views import (
    LearningAttemptResultView,
    LearningAttemptView,
)
from app.modules.lms.domain.learning.entities import Attempt, RevisionData
from app.modules.lms.domain.learning.errors import CourseNotFoundError
from app.modules.lms.domain.learning.grading import (
    grade_attempt,
    is_passed,
    review_visible,
)
from app.modules.lms.domain.learning.landing import (
    publicly_viewable,
    within_enrolment_window,
)
from app.modules.lms.domain.learning.variant import build_variant, max_score_of
from app.modules.lms.domain.step_content import StepContent, TestBlock
from app.modules.lms.ports.learning.code_sandbox import CodeSandbox
from app.modules.lms.ports.learning.unit_of_work import LearningUnitOfWork
from app.shared.clock import Clock
from app.shared.ids import new_id

# A guest attempt belongs to nobody; the id only seeds the variant.
GUEST_USER = UUID(int=0)


class PublicPractice:
    """Start and check a test, and grade code, in a public course; store nothing."""

    def __init__(
        self,
        uow_factory: UowFactory,
        gate: AudienceGate,
        clock: Clock,
        sandbox: CodeSandbox,
        slots: GradeSlots,
        translations: LearnerTranslations | None = None,
    ) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.gate = gate
        self.clock = clock
        self.sandbox = sandbox
        self.slots = slots
        self.translations = translations

    async def start_test(
        self, course_id: UUID, step_id: UUID, block_id: str, lang: str | None = None
    ) -> LearningAttemptView:
        """Draw a new variant of the test; its id is the key to check it later."""
        now = self.clock.now()
        async with self.uow_factory() as uow:
            revision = await self._revision(uow, course_id, step_id)
            test = find_test_block(revision.content, block_id)
            attempt = _attempt(new_id(), step_id, revision, test, now)
            limit = test.config.time_limit_sec
            attempt.deadline_at = now + timedelta(seconds=limit) if limit else None
            content = await self._content(uow, step_id, revision.content, lang)
        return attempt_view(attempt, find_test_block(content, block_id))

    async def check_test(
        self,
        course_id: UUID,
        step_id: UUID,
        block_id: str,
        attempt_id: UUID,
        answers: dict[str, dict[str, Any]],
        lang: str | None = None,
    ) -> LearningAttemptResultView:
        """Grade the answers to the variant of ``attempt_id``.

        The review (correct answers) is included as ``show_answers`` allows.
        """
        async with self.uow_factory() as uow:
            revision = await self._revision(uow, course_id, step_id)
            test = find_test_block(revision.content, block_id)
            attempt = _attempt(attempt_id, step_id, revision, test, self.clock.now())
            attempt.answers = answers
            grade = grade_attempt(test, attempt.variant, answers)
            attempt.score = grade.score
            attempt.max_score = grade.max_score
            attempt.passed = is_passed(
                grade.score, grade.max_score, test.config.passing_score_pct
            )
            attempt.submitted_at = self.clock.now()
            content = await self._content(uow, step_id, revision.content, lang)
        show = review_visible(
            test.config.show_answers, passed=bool(attempt.passed), attempts_left=None
        )
        return attempt_result(
            attempt, find_test_block(content, block_id), with_review=show
        )

    async def grade_code(
        self,
        course_id: UUID,
        step_id: UUID,
        block_id: str,
        source: str | None,
        wasm_b64: str | None,
        language: str | None = None,
    ) -> LearningGradeView:
        """Grade a submission against an isolated code block's tests."""
        async with self.uow_factory() as uow:
            revision = await self._revision(uow, course_id, step_id)
        return await run_grade(
            self.sandbox,
            self.slots,
            isolated_block(revision.content, block_id),
            source,
            wasm_b64,
            language,
        )

    async def _revision(
        self, uow: LearningUnitOfWork, course_id: UUID, step_id: UUID
    ) -> RevisionData:
        """Return the live revision of a lesson a guest may read, else 404/403."""
        context = await load_live_step(uow, step_id)
        course = context.course
        if (
            course.id != course_id
            or not publicly_viewable(course)
            or not within_enrolment_window(course, self.clock.now())
        ):
            raise CourseNotFoundError(params={"course_id": str(course_id)})
        await self.gate.require_step(uow, None, course_id, step_id)
        return await load_revision(uow, context.live_step.revision_id)

    async def _content(
        self,
        uow: LearningUnitOfWork,
        step_id: UUID,
        content: StepContent,
        lang: str | None,
    ) -> StepContent:
        """Return the content in ``lang`` when translations are wired."""
        if self.translations is None:
            return content
        return await self.translations.attempt_content(uow, step_id, content, lang)


def _attempt(
    attempt_id: UUID,
    step_id: UUID,
    revision: RevisionData,
    test: TestBlock,
    now: datetime,
) -> Attempt:
    """Return a transient attempt whose variant is seeded by ``attempt_id``."""
    variant = build_variant(test, attempt_id)
    return Attempt(
        id=attempt_id,
        user_id=GUEST_USER,
        step_id=step_id,
        revision_id=revision.id,
        block_id=test.id,
        attempt_no=1,
        is_preview=False,
        variant=variant,
        started_at=now,
        deadline_at=None,
        max_score=max_score_of(test, variant),
    )
