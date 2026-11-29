"""HTTP contract of course translations: read, edit, staleness, review, AI drafts."""

from types import SimpleNamespace
from typing import Any

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.lms_authoring import ROUTERS
from app.modules.ai.infrastructure.fake_lesson_ai import build_lesson_ai_document
from app.modules.lms.application.authoring.translations import (
    TASK_NAME,
    DraftTranslations,
    StartTranslationDraft,
)
from app.modules.lms.infrastructure.authoring.uow import SqlAuthoringUnitOfWork
from app.modules.lms.infrastructure.block_variant_memory_store import (
    MemoryBlockVariantStore,
)
from app.modules.lms.infrastructure.redis_recent_jobs import RedisRecentJobs
from app.modules.lms.infrastructure.translation_store import (
    SqlContentTranslationStore,
)
from app.modules.lms.ports.authoring.unit_of_work import AuthoringUnitOfWork
from app.modules.lms.ports.lesson_ai import LessonTask
from app.modules.lms.wiring_authoring import AuthoringServices, assemble_authoring
from app.settings import LimitsSettings
from app.shared.actor import Actor
from app.shared.db.uow_testing import noop_audit_writer, noop_outbox_writer
from app.shared.limits import StaticLimits
from app.shared.rate_limit import RateLimiter
from tests.conftest import HttpClientFactory
from tests.fakes.clock import FixedClock
from tests.fakes.lms.files import FakeFilesApi
from tests.fakes.lms.identity import FakeIdentityDirectory
from tests.fakes.tasks import FakeTaskKicker
from tests.lms.authoring.conftest import CourseFixture

import pytest
from fakeredis.aioredis import FakeRedis
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class FakeLessonModel:
    """The lesson model answered by the fake LLM documents."""

    def __init__(self) -> None:
        """Start with no calls."""
        self.tasks: list[str] = []

    async def complete_json(
        self,
        *,
        task: LessonTask,
        system: str,
        messages: list[dict[str, str]],
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int,
    ) -> dict[str, Any]:
        """Return the fake document of the schema."""
        self.tasks.append(task)
        document = build_lesson_ai_document(schema_name, system, list(messages))
        assert document is not None
        return document


def _uow_factory(sessionmaker: async_sessionmaker[AsyncSession]) -> Any:
    def factory() -> AuthoringUnitOfWork:
        return SqlAuthoringUnitOfWork(
            sessionmaker, noop_outbox_writer, noop_audit_writer
        )

    return factory


@pytest.fixture
def store(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
) -> SqlContentTranslationStore:
    """The translation store inside the test transaction."""
    return SqlContentTranslationStore(sessionmaker_in_tx)


@pytest.fixture
def services(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    identity: FakeIdentityDirectory,
    files: FakeFilesApi,
    store: SqlContentTranslationStore,
) -> AuthoringServices:
    """Authoring use cases with the SQL translation store."""
    return assemble_authoring(
        _uow_factory(sessionmaker_in_tx),
        clock=clock,
        identity=identity,
        files=files,
        translations=store,
    )


@pytest.fixture
def limits() -> LimitsSettings:
    """The environment limits; a test may lower one before the client starts."""
    return LimitsSettings()


@pytest.fixture
def start_draft(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    store: SqlContentTranslationStore,
    kicker: FakeTaskKicker,
    redis: FakeRedis,
    limits: LimitsSettings,
) -> StartTranslationDraft:
    """The ai-draft use case on fakeredis, as `container.lms_lesson_ai` builds it."""
    return StartTranslationDraft(
        _uow_factory(sessionmaker_in_tx),
        store,
        kicker,
        StaticLimits(limits),
        RateLimiter(redis),
        RedisRecentJobs(redis),
    )


@pytest.fixture
async def setup(
    http_client: HttpClientFactory,
    services: AuthoringServices,
    start_draft: StartTranslationDraft,
    identity: FakeIdentityDirectory,
    course: CourseFixture,
) -> SimpleNamespace:
    """A course in Russian, translated into English, with one text step."""
    switch = SimpleNamespace(actor=course.team.admin)
    client = await http_client(
        ROUTERS,
        {get_actor: lambda: switch.actor},
        lms=SimpleNamespace(authoring=services),
        lms_lesson_ai=SimpleNamespace(start_translation_draft=start_draft),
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
            "content": {
                "title": "Введение",
                "blocks": [{"type": "text", "html": "<p>Привет</p>"}],
            },
            "lock_version": step.json()["lock_version"],
        },
    )
    assert saved.status_code == 200, saved.text
    return SimpleNamespace(
        client=client,
        switch=switch,
        base=base,
        step_id=step_id,
        section_id=section_id,
        step_lock=saved.json()["lock_version"],
    )


def _as(setup: SimpleNamespace, actor: Actor) -> AsyncClient:
    setup.switch.actor = actor
    client: AsyncClient = setup.client
    return client


def _field(body: dict[str, Any], kind: str, path: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        f
        for f in body["fields"]
        if f["entity_kind"] == kind and f["field_path"] == path
    )
    return found


async def test_staff_read_the_fields_and_outsiders_get_403(
    setup: SimpleNamespace, course: CourseFixture
) -> None:
    """Every source field is listed as missing; a non-staff teacher is refused."""
    teacher = await _as(setup, course.team.teacher).get(
        f"{setup.base}/translations", params={"lang": "en"}
    )
    tester = await _as(setup, course.team.tester).get(
        f"{setup.base}/translations", params={"lang": "en"}
    )
    outsider = await _as(setup, course.team.outsider).get(
        f"{setup.base}/translations", params={"lang": "en"}
    )
    outsider_put = await _as(setup, course.team.outsider).put(
        f"{setup.base}/translations",
        json={
            "lang": "en",
            "items": [
                {
                    "entity_kind": "course",
                    "entity_id": str(course.id),
                    "field_path": "title",
                    "text": "Hacked",
                }
            ],
        },
    )

    assert teacher.status_code == 200
    body = teacher.json()
    assert body["source_lang"] == "ru" and body["languages"] == ["en"]
    title = _field(body, "course", "title")
    assert title["status"] == "missing" and title["text"] is None
    assert _field(body, "section", "title")["source"] == "Пределы"
    assert _field(body, "step", "title")["entity_id"] == setup.step_id
    assert tester.status_code == 200
    assert outsider.status_code == 403
    assert outsider.json()["type"] == "lms/permission-denied"
    assert outsider_put.status_code == 403


async def test_put_then_get_is_current_and_reviewed(
    setup: SimpleNamespace, course: CourseFixture
) -> None:
    """A human edit is stored as reviewed and reads back as current."""
    client = _as(setup, course.team.teacher)
    item = {
        "entity_kind": "step",
        "entity_id": setup.step_id,
        "field_path": "title",
        "text": "Introduction",
    }

    put = await client.put(
        f"{setup.base}/translations", json={"lang": "en", "items": [item]}
    )
    got = await client.get(
        f"{setup.base}/translations",
        params={"lang": "en", "step_id": setup.step_id},
    )

    assert put.status_code == 200, put.text
    assert [f["field_path"] for f in put.json()["fields"]] == ["title"]
    title = _field(got.json(), "step", "title")
    assert title["text"] == "Introduction"
    assert title["status"] == "current"
    assert title["review"] == "reviewed" and title["origin"] == "human"
    assert {f["entity_kind"] for f in got.json()["fields"]} == {"step"}


async def test_unknown_language_and_field_are_422(
    setup: SimpleNamespace, course: CourseFixture
) -> None:
    """Only the course languages and existing fields are accepted."""
    client = _as(setup, course.team.teacher)

    lang = await client.get(f"{setup.base}/translations", params={"lang": "uz"})
    field = await client.put(
        f"{setup.base}/translations",
        json={
            "lang": "en",
            "items": [
                {
                    "entity_kind": "step",
                    "entity_id": setup.step_id,
                    "field_path": "b:nope/html",
                    "text": "x",
                }
            ],
        },
    )

    assert lang.status_code == 422
    assert lang.json()["type"] == "lms/translation-language-invalid"
    assert field.status_code == 422
    assert field.json()["type"] == "lms/translation-field-unknown"


async def test_a_source_edit_makes_the_translation_stale(
    setup: SimpleNamespace, course: CourseFixture
) -> None:
    """Changing the source text keeps the translation but flags it stale."""
    client = _as(setup, course.team.teacher)
    await client.put(
        f"{setup.base}/translations",
        json={
            "lang": "en",
            "items": [
                {
                    "entity_kind": "step",
                    "entity_id": setup.step_id,
                    "field_path": "title",
                    "text": "Introduction",
                }
            ],
        },
    )

    edited = await client.put(
        f"/v1/lms/steps/{setup.step_id}/draft",
        json={
            "content": {
                "title": "Введение в пределы",
                "blocks": [{"type": "text", "html": "<p>Привет</p>"}],
            },
            "lock_version": setup.step_lock,
        },
    )
    got = await client.get(
        f"{setup.base}/translations",
        params={"lang": "en", "step_id": setup.step_id},
    )

    assert edited.status_code == 200, edited.text
    title = _field(got.json(), "step", "title")
    assert title["status"] == "stale"
    assert title["text"] == "Introduction"
    assert title["source"] == "Введение в пределы"


async def test_ai_draft_queues_a_job_that_stores_drafts_for_review(
    setup: SimpleNamespace,
    course: CourseFixture,
    kicker: FakeTaskKicker,
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    store: SqlContentTranslationStore,
) -> None:
    """202 with a job id; the job drafts every field, then the teacher reviews."""
    client = _as(setup, course.team.teacher)

    started = await client.post(
        f"{setup.base}/translations/ai-draft",
        json={"lang": "en", "step_id": setup.step_id},
    )
    assert started.status_code == 202, started.text
    assert kicker.names() == [TASK_NAME]
    kwargs = kicker.calls[0][1]
    assert kwargs["job_id"] == started.json()["job_id"]
    assert kwargs["lang"] == "en" and kwargs["step_id"] == setup.step_id
    repeat = await client.post(
        f"{setup.base}/translations/ai-draft",
        json={"lang": "en", "step_id": setup.step_id},
    )
    assert repeat.status_code == 202
    assert repeat.json()["job_id"] == started.json()["job_id"]
    assert kicker.names() == [TASK_NAME]

    model = FakeLessonModel()
    job = DraftTranslations(
        _uow_factory(sessionmaker_in_tx), store, model, MemoryBlockVariantStore()
    )
    written = await job.execute(course.id, "en", None, course.team.teacher.user_id)
    got = await client.get(f"{setup.base}/translations", params={"lang": "en"})
    fields = got.json()["fields"]
    html = next(f for f in fields if f["field_path"].endswith("/html"))
    reviewed = await client.post(
        f"{setup.base}/translations/review",
        json={
            "lang": "en",
            "items": [
                {
                    "entity_kind": html["entity_kind"],
                    "entity_id": html["entity_id"],
                    "field_path": html["field_path"],
                }
            ],
        },
    )
    again = await job.execute(course.id, "en", None, course.team.teacher.user_id)

    assert model.tasks and set(model.tasks) == {"lms_translation"}
    assert written == len(fields)
    assert all(f["status"] == "current" for f in fields)
    assert all(f["review"] == "draft" and f["origin"] == "ai" for f in fields)
    assert _field(got.json(), "step", "title")["text"] == "(fake) Введение"
    assert html["text"].startswith("(fake)")
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["fields"][0]["review"] == "reviewed"
    assert again == 0


async def test_ai_draft_is_rate_limited_per_author(
    setup: SimpleNamespace,
    course: CourseFixture,
    limits: LimitsSettings,
    kicker: FakeTaskKicker,
) -> None:
    """A new draft past the per-minute limit is 429; nothing more is queued."""
    limits.lms_ai_chat_per_minute = 1
    client = _as(setup, course.team.teacher)

    first = await client.post(
        f"{setup.base}/translations/ai-draft", json={"lang": "en"}
    )
    second = await client.post(
        f"{setup.base}/translations/ai-draft",
        json={"lang": "en", "step_id": setup.step_id},
    )

    assert first.status_code == 202, first.text
    assert second.status_code == 429, second.text
    assert kicker.names() == [TASK_NAME]
