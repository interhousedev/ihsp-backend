"""Exam settings over the real database: retakes, hidden results, back-lock."""

from typing import Any
from uuid import UUID

from app.modules.lms.domain.learning.errors import ExamQuestionLockedError
from app.modules.lms.domain.step_content import ExamBlock
from app.modules.lms.wiring_learning import LearningServices
from app.shared.actor import Actor
from tests.lms.learning.builders import content, seed_course

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _exam(**settings: Any) -> ExamBlock:  # noqa: ANN401
    return ExamBlock.model_validate(
        {
            "id": "ex",
            "kind": "custom",
            "sections": [
                {
                    "id": "s",
                    "modules": [
                        {
                            "id": "m",
                            "time_limit_sec": 600,
                            "questions": [
                                {
                                    "id": q,
                                    "type": "single",
                                    "prompt": f"Prompt {q}",
                                    "passage": f"<p>Passage {q}</p>",
                                    "explanation": f"Because {q}",
                                    "options": [
                                        {"id": "a", "text": "A", "correct": True},
                                        {"id": "b", "text": "B"},
                                    ],
                                }
                                for q in ("q1", "q2")
                            ],
                        }
                    ],
                }
            ],
            **settings,
        }
    )


async def _sit(
    learning: LearningServices, student: Actor, step_id: UUID, option: str
) -> Any:  # noqa: ANN401
    started = await learning.exam_start.execute(student, step_id, "ex", retake=True)
    assert started.current is not None
    answers = {q.id: {"option_ids": [option]} for q in started.current.questions}
    await learning.exam_answers.execute(student, step_id, "ex", "m", answers)
    return await learning.exam_submit.execute(student, step_id, "ex", "m")


async def test_retakes_keep_best_result_and_stop_at_the_limit(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    exam = content("X", _exam(max_attempts=2))
    course = await seed_course(maker, steps=[("s", exam)])
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)

    first = await _sit(learning, student, step_id, "a")
    assert first.status == "finished" and first.attempt == 1
    assert first.attempts_left == 1 and first.result is not None
    assert first.result.score == 2
    second = await _sit(learning, student, step_id, "b")
    assert second.attempt == 2 and second.attempts_left == 0
    assert second.result is not None and second.result.score == 0
    again = await learning.exam_start.execute(student, step_id, "ex", retake=True)
    assert again.status == "finished" and again.attempt == 2

    step = await learning.get_step_view.execute(student, course.id, step_id)
    block = next(b for b in step.blocks if getattr(b, "id", "") == "ex")
    assert block.result is not None and block.result.score == 2  # the best sitting


async def test_results_setting_hides_review_or_everything(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    course = await seed_course(
        maker,
        steps=[
            ("score", content("S", _exam(results="score"))),
            ("none", content("N", _exam(results="none"))),
        ],
    )
    await learning.enroll_in_course.execute(student, course.id)

    scored = await _sit(learning, student, course.step("score").step_id, "a")
    assert scored.result is not None and scored.result.score == 2
    assert all(module.review == [] for module in scored.result.modules)
    assert "Because" not in str(scored.model_dump())

    hidden_id = course.step("none").step_id
    hidden = await _sit(learning, student, hidden_id, "a")
    assert hidden.status == "finished" and hidden.result is None
    step = await learning.get_step_view.execute(student, course.id, hidden_id)
    block = next(b for b in step.blocks if getattr(b, "id", "") == "ex")
    assert block.result is None


async def test_back_lock_and_passage_reach_the_student(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    course = await seed_course(
        maker, steps=[("s", content("L", _exam(allow_back=False)))]
    )
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)
    started = await learning.exam_start.execute(student, step_id, "ex")
    assert started.current is not None
    assert started.current.questions[0].passage == "<p>Passage q1</p>"
    await learning.exam_answers.execute(
        student, step_id, "ex", "m", {"q2": {"option_ids": ["a"]}}
    )
    with pytest.raises(ExamQuestionLockedError):
        await learning.exam_answers.execute(
            student, step_id, "ex", "m", {"q1": {"option_ids": ["a"]}}
        )
    view = await learning.exam_get.execute(student, step_id, "ex")
    assert view.current is not None and view.current.reached == 1
    assert "q1" not in view.current.answers
