"""Use case: grade a code block on the server against its private tests.

Only blocks with ``grading="isolated"`` of the live step are graded, only for
their enrolled student. Each test runs the learner's program in the sandbox
(see `CodeSandbox`) with the test's standard input; the run passes when its
output matches. Hidden tests report only whether they passed and an error
category: their input, expected output and the learner's output on them never
leave the server. The score is stored through the widget result path (best
score, sticky pass).
"""

import asyncio
import base64
import math
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

from app.modules.lms.application.learning.audience import AudienceGate
from app.modules.lms.application.learning.next_card import require_enrolled
from app.modules.lms.application.learning.record_widget_result import (
    RecordWidgetResult,
)
from app.modules.lms.application.learning.revision_loading import load_revision
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.domain.learning.code_grading import (
    MAX_GRADE_SECONDS,
    MAX_WASM_BYTES,
    WASM_RUNTIMES,
    GradeBusyError,
    GradeSubmissionInvalidError,
    GradeSubmissionTooLargeError,
    SandboxJob,
    SandboxRun,
    output_matches,
)
from app.modules.lms.domain.learning.errors import BlockNotFoundError
from app.modules.lms.domain.step_content import CodeBlock, CodeTest, StepContent
from app.modules.lms.ports.learning.code_sandbox import CodeSandbox
from app.shared.actor import Actor

from pydantic import BaseModel

MAX_SOURCE_CHARS = 100_000


class LearningGradeTestResultView(BaseModel):
    """One test's result; ``stdout`` and ``error`` detail only for visible tests."""

    test_id: str
    passed: bool
    hidden: bool
    stdout: str | None = None
    error: str | None = None


class LearningGradeView(BaseModel):
    """The server grade of a code block submission."""

    passed: int
    total: int
    score: float
    results: list[LearningGradeTestResultView]


class GradeSlots:
    """Caps the grades running at once; a grade waits briefly, then is refused.

    Each grade runs its tests in disposable worker processes one after another,
    so ``capacity`` grades mean at most ``capacity`` grading workers at once.
    """

    def __init__(self, capacity: int, queue_seconds: float) -> None:
        """Set the slot count and the longest wait for a free slot."""
        self.slots = asyncio.Semaphore(capacity)
        self.queue_seconds = queue_seconds

    @asynccontextmanager
    async def admit(self) -> AsyncGenerator[None]:
        """Hold one slot; raise GradeBusyError when none frees in time."""
        try:
            await asyncio.wait_for(self.slots.acquire(), self.queue_seconds)
        except TimeoutError as exc:
            retry_after = max(1, math.ceil(self.queue_seconds))
            raise GradeBusyError(params={"retry_after": retry_after}) from exc
        try:
            yield
        finally:
            self.slots.release()


class GradeCode:
    """Run a submission against every test of an isolated code block."""

    def __init__(
        self,
        uow_factory: UowFactory,
        gate: AudienceGate,
        sandbox: CodeSandbox,
        slots: GradeSlots,
        record: RecordWidgetResult,
    ) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.gate = gate
        self.sandbox = sandbox
        self.slots = slots
        self.record = record

    async def execute(
        self,
        actor: Actor,
        step_id: UUID,
        block_id: str,
        source: str | None,
        wasm_b64: str | None,
        language: str | None = None,
    ) -> LearningGradeView:
        """Grade, store the score and return the per-test results."""
        async with self.uow_factory() as uow:
            context = await require_enrolled(uow, actor, step_id, self.gate)
            revision = await load_revision(uow, context.live_step.revision_id)
        view = await run_grade(
            self.sandbox,
            self.slots,
            isolated_block(revision.content, block_id),
            source,
            wasm_b64,
            language,
        )
        await self.record.execute(
            actor,
            context.course.id,
            step_id,
            block_id,
            view.score,
            view.passed == view.total,
            verified=True,
        )
        return view


def isolated_block(content: StepContent, block_id: str) -> CodeBlock:
    """Return the graded, isolated code block or raise BlockNotFoundError."""
    block = next(
        (
            b
            for b in content.blocks
            if isinstance(b, CodeBlock)
            and b.id == block_id
            and b.graded
            and b.grading == "isolated"
        ),
        None,
    )
    if block is None:
        raise BlockNotFoundError(params={"block_id": block_id})
    return block


async def run_grade(
    sandbox: CodeSandbox,
    slots: GradeSlots,
    block: CodeBlock,
    source: str | None,
    wasm_b64: str | None,
    language: str | None = None,
) -> LearningGradeView:
    """Run the submission against the tests of the chosen language; nothing is stored.

    ``language`` defaults to the block's runtime and must be one of its languages.
    """
    language = language or block.runtime
    if language not in block.allowed_languages():
        raise GradeSubmissionInvalidError(support_details="language is not allowed")
    tests = block.tests_for(language)
    if not tests:
        raise GradeSubmissionInvalidError(support_details="block has no tests")
    wasm = _decode_wasm(wasm_b64) if language in WASM_RUNTIMES else None
    program = source or ""
    if language not in WASM_RUNTIMES and not program.strip():
        raise GradeSubmissionInvalidError(support_details="source is required")
    if len(program) > MAX_SOURCE_CHARS:
        raise GradeSubmissionInvalidError(support_details="source is too long")

    results: list[LearningGradeTestResultView] = []
    async with slots.admit():
        budget_end = time.monotonic() + MAX_GRADE_SECONDS
        for test in tests:
            if time.monotonic() > budget_end:
                run = SandboxRun(stdout="", error="time_limit")
            else:
                run = await sandbox.run(
                    SandboxJob(
                        runtime=language,
                        source=program,
                        wasm=wasm,
                        stdin=test.stdin,
                        check=test.code,
                        time_limit_ms=block.time_limit_ms,
                        memory_mb=block.memory_mb,
                    )
                )
            results.append(_result(test, run, language))

    passed = sum(1 for r in results if r.passed)
    total = len(results)
    score = round(100.0 * passed / total, 2)
    return LearningGradeView(passed=passed, total=total, score=score, results=results)


def _result(
    test: CodeTest, run: SandboxRun, runtime: str
) -> LearningGradeTestResultView:
    """Shape one result; a hidden test discloses only pass and error category."""
    test_id, hidden = test.id, test.hidden
    ok = output_matches(run, test.expected_stdout, runtime)
    if hidden:
        return LearningGradeTestResultView(
            test_id=test_id, passed=ok, hidden=True, error=run.error
        )
    error = None
    if run.error is not None:
        error = f"{run.error}: {run.detail}" if run.detail else run.error
    return LearningGradeTestResultView(
        test_id=test_id, passed=ok, hidden=False, stdout=run.stdout, error=error
    )


def _decode_wasm(wasm_b64: str | None) -> bytes:
    """Decode the learner's module, enforcing the 8 MB cap before decoding."""
    if not wasm_b64:
        raise GradeSubmissionInvalidError(support_details="wasm is required")
    if len(wasm_b64) > (MAX_WASM_BYTES * 4) // 3 + 4:
        raise GradeSubmissionTooLargeError()
    try:
        data = base64.b64decode(wasm_b64, validate=True)
    except ValueError as exc:
        raise GradeSubmissionInvalidError(support_details="bad base64") from exc
    if len(data) > MAX_WASM_BYTES:
        raise GradeSubmissionTooLargeError()
    return data
