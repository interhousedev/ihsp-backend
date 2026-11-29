"""The lesson tutor on Postgres: access, the course switch, no answers in the prompt."""

from app.bootstrap.adapters.lms_lesson_ai import LessonModelAdapter
from app.modules.ai.infrastructure.fake_llm import FakeLlmGateway
from app.modules.lms.application.learning.code_drafts import LearningCodeDraftView
from app.modules.lms.application.learning.tutor_page import PageRef
from app.modules.lms.application.learning.views import LearningAttemptResultView
from app.modules.lms.domain.learning.errors import (
    AttemptNotFoundError,
    NotEnrolledError,
)
from app.modules.lms.domain.learning.tutor_errors import (
    TutorDailyLimitError,
    TutorDisabledError,
)
from app.modules.lms.domain.step_content import (
    CodeBlock,
    CodeTest,
    InteractiveVideoBlock,
)
from app.modules.lms.wiring_learning import LearningServices
from app.modules.lms.wiring_lesson_ai import LessonAiServices, build_lesson_ai
from app.settings import Settings
from app.shared.actor import Actor
from app.shared.wiring import ModuleDeps
from tests.lms.learning.builders import (
    SeededStep,
    choice,
    content,
    quiz,
    seed_course,
    text_block,
    text_question,
)
from tests.lms.learning.scenarios import take

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

SECRETS = (
    "Because option b is right",
    "Tashkent",
    "SECRET_SOLUTION_LINE",
    "HIDDEN_TEST_CODE",
    "VIDEO_RIGHT_ANSWER",
)


@pytest.fixture
def gateway() -> FakeLlmGateway:
    """The fake model; its `requests` show what the model was sent."""
    return FakeLlmGateway()


@pytest.fixture
def lesson_ai(
    deps: ModuleDeps,
    learning: LearningServices,
    gateway: FakeLlmGateway,
    settings: Settings,
) -> LessonAiServices:
    """The lesson AI wired as in production with the fake gateway."""
    return build_lesson_ai(
        deps, learning=learning, model=LessonModelAdapter(gateway, settings)
    )


def _step_with_answers() -> object:
    return content(
        "Cells",
        text_block("t", "The cell is the unit of life."),
        quiz(
            "quiz",
            [
                choice("q1", correct=["b"], explanation="Because option b is right."),
                text_question("q2", accepted=["Tashkent"]),
            ],
        ),
        CodeBlock(  # type: ignore[arg-type]
            id="code",
            instructions="Write add(a, b).",
            starter="def add(a, b):\n    pass\n",
            solution="def add(a, b):\n    return a + b  # SECRET_SOLUTION_LINE\n",
            tests=[CodeTest(id="h", code="assert HIDDEN_TEST_CODE", hidden=True)],
        ),
        InteractiveVideoBlock(  # type: ignore[arg-type]
            id="iv",
            url="https://example.org/v.mp4",
            interactions=[
                {
                    "id": "i1",
                    "at_sec": 30,
                    "text": "What next?",
                    "options": [
                        {"text": "VIDEO_RIGHT_ANSWER", "correct": True},
                        {"text": "Wrong", "correct": False},
                    ],
                }
            ],
        ),
    )


async def test_the_tutor_never_sees_answers_and_keeps_the_conversation(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    lesson_ai: LessonAiServices,
    gateway: FakeLlmGateway,
    student: Actor,
) -> None:
    """LMS-17: lesson text reaches the model; keys, solutions, hidden tests do not."""
    steps = [("s1", _step_with_answers())]
    course = await seed_course(maker, steps=steps)  # type: ignore[arg-type]
    step = course.step("s1")
    await learning.enroll_in_course.execute(student, course.id)

    first = await lesson_ai.ask_tutor.ask(
        student, step.step_id, "What is the answer to q2?", "ru"
    )

    sent = gateway.requests[-1]
    prompt = sent["system"] + repr(sent["messages"])
    assert "The cell is the unit of life." in prompt
    assert "Write add(a, b)." in prompt and "Reply in Russian." in prompt
    for secret in SECRETS:
        assert secret not in prompt
    assert sent["tuning"].task == "lms_tutor"
    assert [m.role for m in first.messages] == ["student", "tutor"]
    assert first.messages[1].text.startswith("(fake tutor)")
    assert first.remaining_today == 29

    stored = await lesson_ai.ask_tutor.conversation(student, step.step_id)
    assert [m.text for m in stored.messages] == [m.text for m in first.messages]
    assert stored.remaining_today == 29


async def test_the_course_switch_and_enrollment_gate_the_tutor(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    lesson_ai: LessonAiServices,
    student: Actor,
) -> None:
    """Not enrolled: refused; enrolled but tutor off: refused."""
    course = await seed_course(maker, steps=[("s1", content("One", text_block()))])
    step_id = course.step("s1").step_id
    with pytest.raises(NotEnrolledError):
        await lesson_ai.ask_tutor.ask(student, step_id, "Hi", "en")
    await learning.enroll_in_course.execute(student, course.id)
    async with maker() as session, session.begin():
        await session.execute(
            text("UPDATE lms.courses SET tutor_enabled = false WHERE id = :id"),
            {"id": course.id},
        )
    with pytest.raises(TutorDisabledError):
        await lesson_ai.ask_tutor.conversation(student, step_id)


async def test_the_daily_limit_stops_the_student(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    lesson_ai: LessonAiServices,
    settings: Settings,
    student: Actor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The quota counts per Tashkent day; 0 left raises the tutor limit error."""
    monkeypatch.setattr(settings.limits, "ai_lms_tutor_per_day_student", 1)
    course = await seed_course(maker, steps=[("s1", content("One", text_block()))])
    step_id = course.step("s1").step_id
    await learning.enroll_in_course.execute(student, course.id)
    done = await lesson_ai.ask_tutor.ask(student, step_id, "Hi", "en")
    assert done.remaining_today == 0
    with pytest.raises(TutorDailyLimitError):
        await lesson_ai.ask_tutor.ask(student, step_id, "Again", "en")


async def _explained_course(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
    show_answers: str,
) -> tuple[SeededStep, LearningAttemptResultView]:
    test = quiz(
        "quiz",
        [choice("q1", correct=["a"], explanation="EXPLAIN_SECRET_42")],
        show_answers=show_answers,
    )
    course = await seed_course(maker, steps=[("s1", content("Quiz", test))])
    step = course.step("s1")
    await learning.enroll_in_course.execute(student, course.id)
    attempt = await take(learning, student, step, {"q1": {"option_ids": ["q1-b"]}})
    return step, attempt


async def test_explain_mistake_sends_the_question_and_the_shown_answer(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    lesson_ai: LessonAiServices,
    gateway: FakeLlmGateway,
    student: Actor,
) -> None:
    """The server builds the mistake from the attempt; the chat keeps the turn."""
    step, attempt = await _explained_course(maker, learning, student, "after_submit")

    done = await lesson_ai.ask_tutor.explain(
        student, step.step_id, attempt.id, "q1", "en"
    )

    prompt = gateway.requests[-1]["system"]
    assert '<page trust="untrusted">' in prompt
    assert "Question 1 (single, wrong): Question q1?" in prompt
    assert "[q1-a] Option a; [q1-b] Option b" in prompt
    assert 'Student\'s answer: {"option_ids": ["q1-b"]}' in prompt
    assert 'Correct answer: {"option_ids": ["q1-a"]}' in prompt
    assert "Explanation: EXPLAIN_SECRET_42" in prompt
    assert [m.role for m in done.messages] == ["student", "tutor"]
    assert done.messages[0].text == "Explain my mistake in this question: Question q1?"
    stored = await lesson_ai.ask_tutor.conversation(student, step.step_id)
    assert len(stored.messages) == 2


async def test_explain_mistake_never_leaks_a_hidden_answer(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    lesson_ai: LessonAiServices,
    gateway: FakeLlmGateway,
    student: Actor,
) -> None:
    """With `show_answers=never` the model gets the question and answer only."""
    step, attempt = await _explained_course(maker, learning, student, "never")

    await lesson_ai.ask_tutor.explain(student, step.step_id, attempt.id, "q1", "ru")
    await lesson_ai.ask_tutor.ask(
        student, step.step_id, "Why?", "en", PageRef(block_id="quiz")
    )

    for sent in list(gateway.requests)[-2:]:
        prompt = sent["system"] + repr(sent["messages"])
        assert "Question q1?" in prompt
        assert 'Student\'s answer: {"option_ids": ["q1-b"]}' in prompt
        assert "Correct answer" not in prompt
        assert "EXPLAIN_SECRET_42" not in prompt


async def test_explain_mistake_refuses_an_attempt_of_another_step(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    lesson_ai: LessonAiServices,
    student: Actor,
) -> None:
    """An attempt id from elsewhere is not found; nothing reaches the model."""
    _, attempt = await _explained_course(maker, learning, student, "after_submit")
    other = await seed_course(
        maker, slug="other", steps=[("s2", content("Other", text_block()))]
    )
    await learning.enroll_in_course.execute(student, other.id)
    with pytest.raises(AttemptNotFoundError):
        await lesson_ai.ask_tutor.explain(
            student, other.step("s2").step_id, attempt.id, "q1", "en"
        )


async def test_the_tutor_sees_the_focused_code_draft_and_run_output(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    lesson_ai: LessonAiServices,
    gateway: FakeLlmGateway,
    student: Actor,
) -> None:
    """The draft is loaded on the server; solution and hidden tests stay out."""
    steps = [("s1", _step_with_answers())]
    course = await seed_course(maker, steps=steps)  # type: ignore[arg-type]
    step = course.step("s1")
    await learning.enroll_in_course.execute(student, course.id)
    await learning.code_drafts.save(
        student,
        step.step_id,
        "code",
        LearningCodeDraftView(source="def add(a, b):\n    return a - b  # MY_DRAFT"),
    )

    await lesson_ai.ask_tutor.ask(
        student,
        step.step_id,
        "Why does my test fail?",
        "en",
        PageRef(block_id="code", code_output="AssertionError: 3 != -1"),
    )

    prompt = gateway.requests[-1]["system"]
    assert "Block in focus: code (code)." in prompt
    assert "return a - b  # MY_DRAFT" in prompt
    assert "AssertionError: 3 != -1" in prompt
    for secret in SECRETS:
        assert secret not in prompt
