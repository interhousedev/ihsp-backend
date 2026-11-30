"""HTTP contract of whole-block variants: put, get, delete, review, AI draft skip."""

import copy
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.lms_authoring import ROUTERS
from app.modules.lms.application.authoring.translations import DraftTranslations
from app.modules.lms.infrastructure.block_variant_memory_store import (
    MemoryBlockVariantStore,
)
from app.modules.lms.infrastructure.translation_store import (
    SqlContentTranslationStore,
)
from app.modules.lms.wiring_authoring import AuthoringServices, assemble_authoring
from app.shared.actor import Actor
from tests.conftest import HttpClientFactory
from tests.fakes.clock import FixedClock
from tests.fakes.lms.files import FakeFilesApi
from tests.fakes.lms.identity import FakeIdentityDirectory
from tests.lms.authoring.conftest import CourseFixture
from tests.lms.authoring.http.test_translations import FakeLessonModel, _uow_factory

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

QUIZ: dict[str, Any] = {
    "type": "test",
    "questions": [
        {
            "type": "single",
            "prompt": "Какой?",
            "points": 2,
            "options": [
                {"text": "Альфа", "correct": True},
                {"text": "Бета"},
            ],
        }
    ],
}
INTRO: dict[str, Any] = {"type": "text", "html": "<p>Привет</p>"}


def _english(source: dict[str, Any]) -> dict[str, Any]:
    """The quiz in English; it tries to move the answer and the points."""
    block = copy.deepcopy(source)
    question = block["questions"][0]
    question.update(prompt="Which one?", points=99)
    first, second = question["options"]
    first.update(text="Alpha", correct=False)
    second.update(text="Beta", correct=True)
    return block


@pytest.fixture
def variants() -> MemoryBlockVariantStore:
    """The block variant store shared by the routes and the AI draft job."""
    return MemoryBlockVariantStore()


@pytest.fixture
def translations(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
) -> SqlContentTranslationStore:
    """The field translation store inside the test transaction."""
    return SqlContentTranslationStore(sessionmaker_in_tx)


@pytest.fixture
def services(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    identity: FakeIdentityDirectory,
    files: FakeFilesApi,
    translations: SqlContentTranslationStore,
    variants: MemoryBlockVariantStore,
) -> AuthoringServices:
    """Authoring use cases with the shared stores."""
    return assemble_authoring(
        _uow_factory(sessionmaker_in_tx),
        clock=clock,
        identity=identity,
        files=files,
        translations=translations,
        block_variants=variants,
    )


@pytest.fixture
async def setup(
    http_client: HttpClientFactory,
    services: AuthoringServices,
    identity: FakeIdentityDirectory,
    course: CourseFixture,
) -> SimpleNamespace:
    """A Russian course translated into English with a text and a quiz block."""
    switch = SimpleNamespace(actor=course.team.admin)
    client = await http_client(
        ROUTERS,
        {get_actor: lambda: switch.actor},
        lms=SimpleNamespace(authoring=services),
        identity=identity,
    )
    base = f"/v1/lms/courses/{course.id}"
    settings = await client.patch(
        f"{base}/settings/details", json={"language": "ru", "languages": ["en"]}
    )
    assert settings.status_code == 200, settings.text
    draft = await client.get(f"{base}/draft")
    outline = await client.post(
        f"{base}/draft/outline",
        json={
            "ops": [{"op": "add_section", "title": "Пределы"}],
            "lock_version": draft.json()["lock_version"],
        },
    )
    section_id = outline.json()["outline"][0]["id"]
    step = await client.post(
        f"{base}/steps", json={"section_id": section_id, "title": "Введение"}
    )
    step_id = step.json()["step_id"]
    saved = await client.put(
        f"/v1/lms/steps/{step_id}/draft",
        json={
            "content": {"title": "Введение", "blocks": [INTRO, QUIZ]},
            "lock_version": step.json()["lock_version"],
        },
    )
    assert saved.status_code == 200, saved.text
    steps = f"{base}/steps/{step_id}/block-variants"
    listed = (await client.get(steps, params={"lang": "en"})).json()["blocks"]
    intro, quiz = listed
    return SimpleNamespace(
        client=client,
        switch=switch,
        step_id=step_id,
        steps=steps,
        intro=intro["block_id"],
        quiz=quiz["block_id"],
        quiz_source=quiz["source"],
        intro_source=intro["source"],
        variant=f"{steps}/{quiz['block_id']}",
        english=_english(quiz["source"]),
        step_lock=saved.json()["lock_version"],
    )


def _as(setup: SimpleNamespace, actor: Actor) -> AsyncClient:
    setup.switch.actor = actor
    client: AsyncClient = setup.client
    return client


def _block(body: dict[str, Any], block_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(b for b in body["blocks"] if b["block_id"] == block_id)
    return found


async def test_put_get_review_delete(
    setup: SimpleNamespace, course: CourseFixture
) -> None:
    """A saved variant keeps source answers, reads back current, is idempotent."""
    client = _as(setup, course.team.teacher)

    empty = await client.get(setup.steps, params={"lang": "en"})
    put = await client.put(f"{setup.variant}/en", json={"block": setup.english})
    again = await client.put(f"{setup.variant}/en", json={"block": setup.english})
    got = await client.get(setup.steps, params={"lang": "en"})
    reviewed = await client.post(f"{setup.variant}/en/review")
    deleted = await client.delete(f"{setup.variant}/en")
    missing = await client.delete(f"{setup.variant}/en")
    after = await client.get(setup.steps, params={"lang": "en"})

    assert empty.status_code == 200, empty.text
    assert [b["block_id"] for b in empty.json()["blocks"]] == [
        setup.intro,
        setup.quiz,
    ]
    assert _block(empty.json(), setup.quiz)["status"] == "missing"
    source = _block(empty.json(), setup.quiz)["source"]
    assert source["questions"][0]["prompt"] == "Какой?"
    assert put.status_code == 200, put.text
    assert again.status_code == 200 and again.json() == put.json()
    quiz = _block(got.json(), setup.quiz)
    assert quiz["status"] == "current" and quiz["review"] == "reviewed"
    assert quiz["origin"] == "human"
    question = quiz["block"]["questions"][0]
    assert question["prompt"] == "Which one?" and question["points"] == 2
    assert [(o["text"], o["correct"]) for o in question["options"]] == [
        ("Alpha", True),
        ("Beta", False),
    ]
    assert _block(got.json(), setup.intro)["status"] == "missing"
    assert reviewed.status_code == 200 and reviewed.json()["review"] == "reviewed"
    assert deleted.status_code == 204
    assert missing.status_code == 404
    assert missing.json()["type"] == "lms/block-variant-not-found"
    assert _block(after.json(), setup.quiz)["status"] == "missing"


async def test_a_source_edit_makes_the_variant_stale(
    setup: SimpleNamespace, course: CourseFixture
) -> None:
    """Editing the source block keeps the variant but flags it stale."""
    client = _as(setup, course.team.teacher)
    await client.put(f"{setup.variant}/en", json={"block": setup.english})
    edited_quiz = copy.deepcopy(setup.quiz_source)
    edited_quiz["questions"][0]["prompt"] = "Что?"

    edited = await client.put(
        f"/v1/lms/steps/{setup.step_id}/draft",
        json={
            "content": {
                "title": "Введение",
                "blocks": [setup.intro_source, edited_quiz],
            },
            "lock_version": setup.step_lock,
        },
    )
    got = await client.get(setup.steps, params={"lang": "en"})

    assert edited.status_code == 200, edited.text
    quiz = _block(got.json(), setup.quiz)
    assert quiz["status"] == "stale"
    assert quiz["block"]["questions"][0]["prompt"] == "Which one?"


async def test_invalid_variants_and_languages_are_422(
    setup: SimpleNamespace, course: CourseFixture
) -> None:
    """Another type, other ids or a language the course does not offer: 422."""
    client = _as(setup, course.team.teacher)
    other_ids = copy.deepcopy(setup.english)
    other_ids["questions"][0]["options"][1]["id"] = "z"

    wrong_type = await client.put(
        f"{setup.variant}/en", json={"block": {"type": "text", "html": "x"}}
    )
    wrong_ids = await client.put(f"{setup.variant}/en", json={"block": other_ids})
    lang = await client.put(f"{setup.variant}/uz", json={"block": setup.english})
    source_lang = await client.get(setup.steps, params={"lang": "ru"})
    unknown_block = await client.put(
        f"{setup.steps}/nope/en", json={"block": setup.english}
    )

    assert wrong_type.status_code == 422
    assert wrong_type.json()["type"] == "lms/block-variant-invalid"
    assert wrong_ids.status_code == 422
    assert wrong_ids.json()["type"] == "lms/block-variant-invalid"
    assert lang.status_code == 422
    assert lang.json()["type"] == "lms/translation-language-invalid"
    assert source_lang.status_code == 422
    assert unknown_block.status_code == 404


async def test_non_editors_are_refused(
    setup: SimpleNamespace, course: CourseFixture
) -> None:
    """Testers read but cannot write; outsiders get 403; a foreign step is 404."""
    tester = _as(setup, course.team.tester)
    tester_get = await tester.get(setup.steps, params={"lang": "en"})
    tester_put = await tester.put(f"{setup.variant}/en", json={"block": setup.english})
    outsider = _as(setup, course.team.outsider)
    outsider_get = await outsider.get(setup.steps, params={"lang": "en"})
    outsider_put = await outsider.put(
        f"{setup.variant}/en", json={"block": setup.english}
    )
    outsider_delete = await outsider.delete(f"{setup.variant}/en")
    teacher = _as(setup, course.team.teacher)
    foreign = await teacher.get(
        f"/v1/lms/courses/{course.id}/steps/{uuid4()}/block-variants",
        params={"lang": "en"},
    )

    assert tester_get.status_code == 200
    assert tester_put.status_code == 403
    assert outsider_get.status_code == 403
    assert outsider_put.status_code == 403
    assert outsider_delete.status_code == 403
    assert foreign.status_code == 404


async def test_ai_draft_skips_blocks_with_a_variant(
    setup: SimpleNamespace,
    course: CourseFixture,
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    translations: SqlContentTranslationStore,
    variants: MemoryBlockVariantStore,
) -> None:
    """The draft job translates the fields of the text block, not of the quiz."""
    client = _as(setup, course.team.teacher)
    put = await client.put(f"{setup.variant}/en", json={"block": setup.english})
    assert put.status_code == 200, put.text

    job = DraftTranslations(
        _uow_factory(sessionmaker_in_tx), translations, FakeLessonModel(), variants
    )
    written = await job.execute(course.id, "en", None, course.team.teacher.user_id)
    stored = await translations.list(course.id, lang="en")
    paths = {item.key.field_path for item in stored}

    assert written > 0
    assert f"b:{setup.intro}/html" in paths
    assert not [p for p in paths if p.startswith(f"b:{setup.quiz}/")]
