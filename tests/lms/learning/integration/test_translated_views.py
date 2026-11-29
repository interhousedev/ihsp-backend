"""Learner views in another language: same ids, attempts and progress; text fallback.

Fallback rule: a current or stale translation is shown (a stale one is only
flagged for the author, an outdated text reads better than a mid-lesson
language switch); a missing or blank one shows the source text. A language the
course does not offer shows the source.
"""

from typing import Any
from uuid import UUID

from app.modules.lms.domain.step_content import InteractiveVideoBlock
from app.modules.lms.domain.translations import (
    TranslationVariant,
    extract_fields,
    field_states,
    source_hash,
)
from app.modules.lms.infrastructure.orm.course import Course
from app.modules.lms.infrastructure.translation_store import (
    SqlContentTranslationStore,
)
from app.modules.lms.ports.translation_store import FieldKey, TranslationWrite
from app.modules.lms.wiring_learning import LearningServices
from app.shared.actor import Actor
from tests.lms.learning.builders import content, seed_course

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _video() -> InteractiveVideoBlock:
    return InteractiveVideoBlock.model_validate(
        {
            "id": "iv",
            "url": "https://youtu.be/abc",
            "captions": [
                {
                    "lang": "en",
                    "label": "English",
                    "url": "https://x.test/en.vtt",
                    "default": True,
                },
                {"lang": "uz", "label": "Oʻzbekcha", "url": "https://x.test/uz.vtt"},
            ],
            "transcripts": [
                {"lang": "en", "text": "Hello"},
                {"lang": "uz", "text": "Salom"},
            ],
            "interactions": [
                {
                    "id": "q1",
                    "at_sec": 10,
                    "text": "Which one?",
                    "options": [
                        {"id": "a", "text": "Alpha", "correct": True},
                        {"id": "b", "text": "Beta"},
                    ],
                }
            ],
        }
    )


def _write(
    step_id: UUID, lang: str, path: str, text: str, source: str
) -> TranslationWrite:
    return TranslationWrite(
        key=FieldKey("step", str(step_id), path),
        lang=lang,
        text=text,
        source_hash=source_hash(source),
        status="reviewed",
        origin="human",
        updated_by=None,
    )


def _block(view: Any) -> Any:  # noqa: ANN401
    return next(b for b in view.blocks if b.id == "iv")


async def test_switching_language_keeps_answers_and_progress(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    lesson = content("Lesson", _video())
    course = await seed_course(maker, steps=[("s", lesson)])
    step_id = course.step("s").step_id
    async with maker() as db:
        await db.execute(
            update(Course)
            .where(Course.id == course.id)
            .values(language="en", languages=["uz", "ru"])
        )
        await db.commit()
    store = SqlContentTranslationStore(maker)
    await store.upsert(
        course.id,
        [
            _write(step_id, "ru", "title", "Урок", "Lesson"),
            _write(step_id, "ru", "b:iv/i:q1/text", "Какой?", "Which one?"),
            _write(step_id, "uz", "title", "Dars", "Lesson"),
            _write(step_id, "uz", "b:iv/i:q1/o:a/text", "Alfa", "Alpha"),
            # Made from an older source text: stale, but still shown.
            _write(step_id, "uz", "b:iv/i:q1/text", "Qaysi biri?", "Which?"),
        ],
    )
    await learning.enroll_in_course.execute(student, course.id)

    # Answer in Russian.
    ru = await learning.get_step_view.execute(student, course.id, step_id, "ru")
    assert ru.title == "Урок"
    assert _block(ru).interactions[0].text == "Какой?"
    answered = await learning.answer_interaction.execute(
        student, step_id, "iv", "q1", ["a"]
    )
    assert answered.result.completed

    # View in Uzbek: same ids, the answer and the progress are still there.
    uz = await learning.get_step_view.execute(student, course.id, step_id, "uz")
    block = _block(uz)
    assert uz.step_id == step_id and uz.revision_id == ru.revision_id
    assert block.answers["q1"].option_ids == ["a"] and block.answers["q1"].correct
    assert block.passed and uz.completed and uz.blocks_passed == ru.blocks_passed + 1
    # The Uzbek text; the untranslated option falls back to the source.
    assert uz.title == "Dars"
    options = {o.id: o.text for o in block.interactions[0].options}
    assert options == {"a": "Alfa", "b": "Beta"}
    # The stale translation (source changed since) is still shown, and flagged.
    assert block.interactions[0].text == "Qaysi biri?"
    variants = {
        item.key.field_path: TranslationVariant(item.text, item.source_hash)
        for item in await store.list(course.id, lang="uz")
    }
    states = field_states(extract_fields(lesson), variants)
    assert states["b:iv/i:q1/text"] == "stale"
    assert states["b:iv/i:q1/o:b/text"] == "missing"
    assert states["title"] == "current"
    # The Uzbek caption track becomes the default and its transcript comes first.
    assert [c.lang for c in block.captions if c.default] == ["uz"]
    assert block.transcripts[0].lang == "uz"

    # The course page: same progress, outline step title in Uzbek.
    page = await learning.get_course_page.execute(student, course.slug, "uz")
    step = page.outline[0].steps[0]
    assert step.step_id == step_id and step.title == "Dars" and step.completed

    # Unconfigured and source languages show the source with the same state.
    for lang in ("de", "en", None):
        view = await learning.get_step_view.execute(student, course.id, step_id, lang)
        assert view.title == "Lesson"
        assert _block(view).interactions[0].text == "Which one?"
        assert _block(view).answers["q1"].option_ids == ["a"] and view.completed
