"""Learner step views with whole-block variants: variant texts, source answers.

A variant wins over field translations; a stale one (source changed since it was
saved) is still shown; one whose ids no longer match the published block falls
back to the field translations.
"""

from typing import Any
from uuid import UUID

from app.modules.lms.domain.step_content import InteractiveVideoBlock
from app.modules.lms.domain.translations import source_hash
from app.modules.lms.infrastructure.block_variant_store import SqlBlockVariantStore
from app.modules.lms.infrastructure.orm.course import Course
from app.modules.lms.infrastructure.translation_store import (
    SqlContentTranslationStore,
)
from app.modules.lms.ports.block_variant_store import BlockVariantWrite
from app.modules.lms.ports.translation_store import FieldKey, TranslationWrite
from app.modules.lms.wiring_learning import LearningServices
from app.shared.actor import Actor
from tests.lms.learning.builders import content, seed_course, text_block

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _video(text: str, a: str, b: str, *, correct: str = "a") -> dict[str, Any]:
    return {
        "id": "iv",
        "type": "interactive_video",
        "url": "https://youtu.be/abc",
        "interactions": [
            {
                "id": "q1",
                "at_sec": 10,
                "text": text,
                "options": [
                    {"id": "a", "text": a, "correct": correct == "a"},
                    {"id": "b", "text": b, "correct": correct == "b"},
                ],
            }
        ],
    }


def _variant(
    course_id: UUID, step_id: UUID, block: dict[str, Any]
) -> BlockVariantWrite:
    return BlockVariantWrite(
        course_id=course_id,
        step_id=step_id,
        block_id=block["id"],
        lang="ru",
        block=block,
        # Made for an older source: stale for the author, still shown.
        source_hash="0" * 64,
        status="reviewed",
        origin="human",
        updated_by=None,
    )


def _iv(view: Any) -> Any:  # noqa: ANN401
    return next(b for b in view.blocks if b.id == "iv")


async def _seed(maker: async_sessionmaker[AsyncSession]) -> Any:  # noqa: ANN401
    lesson = content(
        "Lesson",
        text_block("intro", "<p>Hello</p>"),
        InteractiveVideoBlock.model_validate(_video("Which one?", "Alpha", "Beta")),
    )
    course = await seed_course(maker, steps=[("s", lesson)])
    async with maker() as db:
        await db.execute(
            update(Course)
            .where(Course.id == course.id)
            .values(language="en", languages=["ru"])
        )
        await db.commit()
    return course


async def test_variant_text_with_source_answers(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    course = await _seed(maker)
    step_id = course.step("s").step_id
    variants = SqlBlockVariantStore(maker)
    await variants.upsert(
        _variant(
            course.id,
            step_id,
            _video("Какой?", "Альфа", "Бета", correct="b"),
        )
    )
    await variants.upsert(
        _variant(
            course.id,
            step_id,
            {"id": "intro", "type": "text", "html": "<p>Привет</p>"},
        )
    )
    await learning.enroll_in_course.execute(student, course.id)

    ru = await learning.get_step_view.execute(student, course.id, step_id, "ru")
    block = _iv(ru)
    assert block.interactions[0].text == "Какой?"
    assert [o.text for o in block.interactions[0].options] == ["Альфа", "Бета"]
    intro = next(b for b in ru.blocks if b.id == "intro")
    assert "Привет" in intro.html

    # The source answer ("a") still grades as correct.
    answered = await learning.answer_interaction.execute(
        student, step_id, "iv", "q1", ["a"]
    )
    assert answered.result.completed
    again = _iv(await learning.get_step_view.execute(student, course.id, step_id, "ru"))
    assert again.answers["q1"].correct

    source = await learning.get_step_view.execute(student, course.id, step_id, None)
    assert _iv(source).interactions[0].text == "Which one?"


async def test_a_variant_with_other_ids_falls_back(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    course = await _seed(maker)
    step_id = course.step("s").step_id
    broken = _video("Какой?", "Альфа", "Бета")
    broken["interactions"][0]["options"][1]["id"] = "z"
    await SqlBlockVariantStore(maker).upsert(_variant(course.id, step_id, broken))
    await SqlContentTranslationStore(maker).upsert(
        course.id,
        [
            TranslationWrite(
                key=FieldKey("step", str(step_id), "b:iv/i:q1/text"),
                lang="ru",
                text="Который?",
                source_hash=source_hash("Which one?"),
                status="reviewed",
                origin="human",
                updated_by=None,
            )
        ],
    )
    await learning.enroll_in_course.execute(student, course.id)

    ru = await learning.get_step_view.execute(student, course.id, step_id, "ru")

    item = _iv(ru).interactions[0]
    assert item.text == "Который?"
    assert [o.text for o in item.options] == ["Alpha", "Beta"]
