"""Steps (blocks) of a lesson turn green only for what the student did with them.

Regression: every text and video block of a lesson showed as passed as soon as
the student had any state in the step (opening the lesson, a saved video
position, an answer elsewhere), so the 1st and 3rd squares of mixed lessons
were green before anything was read or answered.
"""

from typing import Any

from app.modules.lms.domain.learning.errors import BlockNotFoundError
from app.modules.lms.domain.step_content import InteractiveVideoBlock, VideoBlock
from app.modules.lms.wiring_learning import LearningServices
from app.shared.actor import Actor
from tests.lms.learning.builders import cards, content, quiz, seed_course, text_block

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _interactive() -> InteractiveVideoBlock:
    return InteractiveVideoBlock.model_validate(
        {
            "id": "iv",
            "url": "https://youtu.be/abc",
            "interactions": [
                {
                    "id": "q1",
                    "at_sec": 10,
                    "text": "Which?",
                    "options": [
                        {"id": "a", "text": "A", "correct": True},
                        {"id": "b", "text": "B"},
                    ],
                }
            ],
        }
    )


async def _lesson(
    maker: async_sessionmaker[AsyncSession], learning: LearningServices, student: Actor
) -> tuple[Any, Any]:
    blocks: list[Any] = [
        text_block("intro"),
        quiz("quiz"),
        VideoBlock(id="clip", url="https://youtu.be/xyz"),
        _interactive(),
        text_block("outro"),
    ]
    course = await seed_course(maker, steps=[("s", content("Mixed", *blocks))])
    await learning.enroll_in_course.execute(student, course.id)
    return course, course.step("s").step_id


async def test_nothing_is_green_after_opening_a_lesson_and_saving_a_position(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    course, step_id = await _lesson(maker, learning, student)

    await learning.mark_step_viewed.execute(student, step_id)
    await learning.save_video_position.execute(student, step_id, "iv", 12.0)
    view = await learning.get_step_view.execute(student, course.id, step_id)

    assert [block.passed for block in view.blocks] == [False] * 5
    assert view.blocks_passed == 0


async def test_a_text_or_video_block_turns_green_once_it_is_seen(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    course, step_id = await _lesson(maker, learning, student)

    await learning.mark_step_viewed.execute(student, step_id, block_id="intro")
    await learning.mark_step_viewed.execute(student, step_id, block_id="clip")
    view = await learning.get_step_view.execute(student, course.id, step_id)

    assert [block.passed for block in view.blocks] == [
        True,
        False,
        True,
        False,
        False,
    ]
    with pytest.raises(BlockNotFoundError):
        await learning.mark_step_viewed.execute(student, step_id, block_id="nope")


async def _reading_step(
    maker: async_sessionmaker[AsyncSession], learning: LearningServices, student: Actor
) -> tuple[Any, Any]:
    blocks: list[Any] = [
        text_block("intro"),
        VideoBlock(id="clip", url="https://youtu.be/xyz"),
        text_block("outro"),
    ]
    course = await seed_course(maker, steps=[("s", content("Read", *blocks))])
    await learning.enroll_in_course.execute(student, course.id)
    return course, course.step("s").step_id


async def test_a_legacy_completed_step_without_seen_markers_stays_green(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    """Learners who completed a step before seen markers existed keep their passes."""
    course, step_id = await _reading_step(maker, learning, student)

    viewed = await learning.mark_step_viewed.execute(student, step_id)
    view = await learning.get_step_view.execute(student, course.id, step_id)

    assert viewed.completed is True
    assert [block.passed for block in view.blocks] == [True, True, True]


async def test_an_ungraded_step_opened_now_passes_only_the_seen_blocks(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    """Once any seen marker exists, completion no longer passes unseen blocks."""
    course, step_id = await _reading_step(maker, learning, student)

    viewed = await learning.mark_step_viewed.execute(student, step_id, block_id="intro")
    view = await learning.get_step_view.execute(student, course.id, step_id)

    assert viewed.completed is True
    assert [block.passed for block in view.blocks] == [True, False, False]


async def test_opening_a_non_text_first_block_keeps_the_text_blocks_unseen(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    """Any block may be marked seen; only text and video pass by it."""
    blocks: list[Any] = [cards("deck"), text_block("intro")]
    course = await seed_course(maker, steps=[("s", content("Cards", *blocks))])
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)

    viewed = await learning.mark_step_viewed.execute(student, step_id, block_id="deck")
    view = await learning.get_step_view.execute(student, course.id, step_id)

    assert viewed.completed is True
    assert [block.passed for block in view.blocks] == [False, False]
