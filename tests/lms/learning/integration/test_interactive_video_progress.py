"""Interactive video: answers persist, required checkpoints drive completion."""

from typing import Any

from app.modules.lms.domain.learning.errors import BlockNotFoundError
from app.modules.lms.domain.step_content import InteractiveVideoBlock
from app.modules.lms.wiring_learning import LearningServices
from app.shared.actor import Actor
from tests.fakes.lms.files import FakeFilesApi
from tests.lms.learning.builders import content, seed_course, text_block

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _question(
    item_id: str, at_sec: float, **extra: Any
) -> dict[str, Any]:  # noqa: ANN401
    return {
        "id": item_id,
        "at_sec": at_sec,
        "text": "Which?",
        "options": [
            {"id": "a", "text": "A", "correct": True},
            {"id": "b", "text": "B"},
        ],
        **extra,
    }


def _video(*interactions: dict[str, Any]) -> InteractiveVideoBlock:
    return InteractiveVideoBlock.model_validate(
        {"id": "iv", "url": "https://youtu.be/abc", "interactions": list(interactions)}
    )


async def _step_completed(
    learning: LearningServices,
    actor: Actor,
    course_id: Any,
    step_id: Any,  # noqa: ANN401
) -> bool:
    view = await learning.get_step_view.execute(actor, course_id, step_id)
    return view.completed


async def test_required_checkpoints_drive_completion_and_survive_reload(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    video = _video(
        _question("q1", 10),
        _question("q2", 30),
        _question("opt", 20, required=False),
        {"id": "n1", "at_sec": 5, "kind": "note", "text": "Look"},
    )
    course = await seed_course(maker, steps=[("s", content("Lesson", video))])
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)
    assert not await _step_completed(learning, student, course.id, step_id)

    first = await learning.answer_interaction.execute(
        student, step_id, "iv", "q1", ["b"]
    )
    assert not first.result.completed
    assert not await _step_completed(learning, student, course.id, step_id)

    # An optional answer never completes the block.
    await learning.answer_interaction.execute(student, step_id, "iv", "opt", ["a"])
    assert not await _step_completed(learning, student, course.id, step_id)

    # Reload: the answered checkpoints come back from the server, a wrong first
    # answer stays the first answer.
    view = await learning.get_step_view.execute(student, course.id, step_id)
    block = next(b for b in view.blocks if b.id == "iv")
    assert set(block.answers) == {"q1", "opt"}
    assert block.answers["q1"].option_ids == ["b"] and not block.answers["q1"].correct
    assert not block.passed

    again = await learning.answer_interaction.execute(
        student, step_id, "iv", "q1", ["a"]
    )
    assert again.answer.option_ids == ["b"]

    last = await learning.answer_interaction.execute(
        student, step_id, "iv", "q2", ["a"]
    )
    assert last.result.completed
    assert await _step_completed(learning, student, course.id, step_id)
    view = await learning.get_step_view.execute(student, course.id, step_id)
    block = next(b for b in view.blocks if b.id == "iv")
    assert block.passed and set(block.answers) == {"q1", "opt", "q2"}


async def test_a_video_without_required_questions_does_not_hold_the_step(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    video = _video(_question("opt", 20, required=False))
    course = await seed_course(
        maker, steps=[("s", content("Lesson", text_block(), video))]
    )
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)
    viewed = await learning.mark_step_viewed.execute(student, step_id)
    assert viewed.completed is True


async def test_viewing_never_completes_a_step_with_an_unanswered_required_question(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    video = _video(_question("q1", 10))
    course = await seed_course(
        maker, steps=[("s", content("Lesson", text_block(), video))]
    )
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)
    viewed = await learning.mark_step_viewed.execute(student, step_id, "iv")
    assert viewed.completed is False
    assert not await _step_completed(learning, student, course.id, step_id)


async def test_video_position_is_saved_per_student_and_never_completes(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
    other_student: Actor,
) -> None:
    course = await seed_course(
        maker, steps=[("s", content("Lesson", _video(_question("q1", 10))))]
    )
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)
    await learning.enroll_in_course.execute(other_student, course.id)

    assert (
        await learning.get_video_position.execute(student, step_id, "iv")
    ).position_sec == 0
    await learning.save_video_position.execute(student, step_id, "iv", 42.5)
    await learning.save_video_position.execute(student, step_id, "iv", 61.0)
    assert (
        await learning.get_video_position.execute(student, step_id, "iv")
    ).position_sec == 61.0
    assert (
        await learning.get_video_position.execute(other_student, step_id, "iv")
    ).position_sec == 0

    # The position sits beside the answers and does not disturb them.
    await learning.answer_interaction.execute(student, step_id, "iv", "q1", ["a"])
    assert (
        await learning.get_video_position.execute(student, step_id, "iv")
    ).position_sec == 61.0
    with pytest.raises(BlockNotFoundError):
        await learning.save_video_position.execute(student, step_id, "nope", 1.0)


async def test_uploaded_captions_of_an_embedded_interactive_video_are_signed(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    """The page draws uploaded captions over a YouTube embed: it needs their URLs."""
    file_id = "01a227fb-8477-704a-942c-758c0465308c"
    video = InteractiveVideoBlock.model_validate(
        {
            "id": "iv",
            "url": "https://youtu.be/abc",
            "captions": [{"lang": "en", "label": "English", "file_id": file_id}],
            "interactions": [_question("q1", 10)],
        }
    )
    course = await seed_course(maker, steps=[("s", content("Lesson", video))])
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)
    learning.get_video_captions.stream.files = FakeFilesApi()

    view = await learning.get_video_captions.execute(student, course.id, step_id, "iv")

    assert [(t.lang, t.url) for t in view.tracks] == [
        ("en", f"https://files.test/{file_id}")
    ]
