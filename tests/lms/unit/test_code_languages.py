"""Multi-language code blocks: tests per language, rejected languages, old blocks."""

from app.modules.lms.application.learning.grade_code import GradeSlots, run_grade
from app.modules.lms.domain.learning.code_grading import (
    GradeSubmissionInvalidError,
    SandboxJob,
    SandboxRun,
)
from app.modules.lms.domain.step_content import CodeBlock, CodeTest, CodeVariant

import pytest


class RecordingSandbox:
    """Echo each test's expected output and remember the jobs."""

    def __init__(self) -> None:
        self.jobs: list[SandboxJob] = []

    async def run(self, job: SandboxJob) -> SandboxRun:
        self.jobs.append(job)
        return SandboxRun(stdout=job.stdin, error=None)


def _two_languages() -> CodeBlock:
    return CodeBlock(
        id="b",
        runtime="python",
        languages=["python", "javascript"],
        graded=True,
        grading="isolated",
        tests=[CodeTest(id="p1", stdin="py", expected_stdout="py")],
        variants={
            "javascript": CodeVariant(
                starter_code="// js",
                tests=[
                    CodeTest(id="j1", stdin="js", expected_stdout="js"),
                    CodeTest(id="j2", stdin="js", expected_stdout="nope"),
                ],
            )
        },
    )


async def test_two_languages_grade_with_their_own_tests() -> None:
    block = _two_languages()
    sandbox = RecordingSandbox()
    slots = GradeSlots(1, 1)

    py = await run_grade(
        sandbox, slots, block, "print()", None, "python"  # type: ignore[arg-type]
    )
    js = await run_grade(
        sandbox, slots, block, "x", None, "javascript"  # type: ignore[arg-type]
    )

    assert [r.test_id for r in py.results] == ["p1"]
    assert (py.passed, py.total) == (1, 1)
    assert [r.test_id for r in js.results] == ["j1", "j2"]
    assert (js.passed, js.total) == (1, 2)
    assert [j.runtime for j in sandbox.jobs] == ["python", "javascript", "javascript"]
    assert block.starter_for("javascript") == "// js"


async def test_unknown_language_is_rejected() -> None:
    sandbox = RecordingSandbox()
    with pytest.raises(GradeSubmissionInvalidError):
        await run_grade(
            sandbox,  # type: ignore[arg-type]
            GradeSlots(1, 1),
            _two_languages(),
            "x",
            None,
            "sql",
        )
    assert sandbox.jobs == []


async def test_old_block_grades_as_before() -> None:
    block = CodeBlock(
        id="o",
        runtime="python",
        graded=True,
        grading="isolated",
        tests=[CodeTest(id="t", stdin="a", expected_stdout="a")],
    )
    sandbox = RecordingSandbox()
    view = await run_grade(
        sandbox, GradeSlots(1, 1), block, "x", None  # type: ignore[arg-type]
    )
    assert (view.passed, view.total) == (1, 1)
    assert block.allowed_languages() == ["python"]
    assert block.variants == {}
    with pytest.raises(GradeSubmissionInvalidError):
        await run_grade(
            sandbox,  # type: ignore[arg-type]
            GradeSlots(1, 1),
            block,
            "x",
            None,
            "javascript",
        )


def test_runtime_is_kept_first_and_web_cannot_mix() -> None:
    block = CodeBlock(runtime="python", languages=["javascript"])
    assert block.languages == ["python", "javascript"]
    with pytest.raises(ValueError):
        CodeBlock(runtime="web", languages=["web", "python"])
