"""Guests practise in public courses: tests are graded, nothing is stored."""

import sys
from types import SimpleNamespace
from uuid import uuid4

from app.interfaces.http.dependencies import get_client_ip
from app.interfaces.http.v1.lms_public import ROUTERS
from app.modules.lms.infrastructure.orm.course import Course
from app.modules.lms.infrastructure.orm.test_attempt import TestAttempt
from app.modules.lms.wiring_learning import LearningServices
from app.settings import Settings
from tests.conftest import HttpClientFactory
from tests.lms.learning.builders import content, quiz, seed_course
from tests.lms.learning.helpers import FORBIDDEN_KEYS, keys_of
from tests.lms.learning.http.test_public_courses import seed
from tests.lms.learning.scenarios import QUESTIONS, RIGHT, WRONG

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@pytest.fixture
async def guest(
    http_client: HttpClientFactory, learning: LearningServices
) -> AsyncClient:
    """A client with the real authentication and no token."""
    client: AsyncClient = await http_client(
        ROUTERS, None, lms=SimpleNamespace(learning=learning)
    )
    return client


def _base(course_id: object, step_id: object) -> str:
    """The practice prefix of the quiz block of a lesson."""
    return f"/v1/lms/public/courses/{course_id}/steps/{step_id}/tests/quiz"


async def _stored(maker: async_sessionmaker[AsyncSession]) -> int:
    """Count every stored test attempt."""
    async with maker() as session:
        return int(await session.scalar(select(func.count()).select_from(TestAttempt)))


async def test_a_guest_starts_and_checks_a_test_without_storing_it(
    guest: AsyncClient, maker: async_sessionmaker[AsyncSession]
) -> None:
    """The variant hides the answers; the check grades it and stores nothing."""
    course = await seed(maker)
    base = _base(course.id, course.steps["quiz"].step_id)

    started = await guest.post(f"{base}/attempt")
    attempt_id = started.json()["id"]
    right = await guest.post(
        f"{base}/check", json={"attempt_id": attempt_id, "answers": RIGHT}
    )
    wrong = await guest.post(
        f"{base}/check", json={"attempt_id": attempt_id, "answers": WRONG}
    )

    assert started.status_code == 200
    assert not (keys_of(started.json()) & FORBIDDEN_KEYS)
    assert {q["id"] for q in started.json()["questions"]} == {"q1", "q2", "q3"}
    assert right.status_code == 200 and right.json()["passed"] is True
    assert right.json()["score"] == right.json()["max_score"]
    assert wrong.json()["passed"] is False and wrong.json()["score"] == 0
    assert right.headers["cache-control"] == "no-store"
    assert await _stored(maker) == 0


async def test_answers_stay_hidden_when_the_rule_needs_the_last_attempt(
    guest: AsyncClient, maker: async_sessionmaker[AsyncSession]
) -> None:
    """Guests have no counted attempts, so "after the last attempt" never shows."""
    course = await seed_course(
        maker,
        steps=[
            (
                "quiz",
                content(
                    "Quiz",
                    quiz(
                        "quiz",
                        QUESTIONS,
                        max_attempts=1,
                        show_answers="after_last_attempt",
                    ),
                ),
            )
        ],
    )
    async with maker() as session:
        await session.execute(
            update(Course)
            .where(Course.id == course.id)
            .values(publish_state="published")
        )
        await session.commit()
    base = _base(course.id, course.steps["quiz"].step_id)

    checked = await guest.post(
        f"{base}/check", json={"attempt_id": str(uuid4()), "answers": WRONG}
    )

    assert checked.status_code == 200 and checked.json()["review"] is None


@pytest.mark.parametrize(
    "options",
    [
        {"state": "draft"},
        {"visibility": "invite", "invite_code": "secret"},
    ],
)
async def test_practice_answers_only_for_public_courses(
    guest: AsyncClient,
    maker: async_sessionmaker[AsyncSession],
    options: dict[str, object],
) -> None:
    """A draft or invite-only course looks missing to every practice route."""
    course = await seed(maker, **options)  # type: ignore[arg-type]
    step_id = course.steps["quiz"].step_id
    base = _base(course.id, step_id)
    grade = f"/v1/lms/public/courses/{course.id}/steps/{step_id}/code/code/grade"

    started = await guest.post(f"{base}/attempt")
    checked = await guest.post(
        f"{base}/check", json={"attempt_id": str(uuid4()), "answers": RIGHT}
    )
    graded = await guest.post(grade, json={"source": "print(1)"})

    assert started.status_code == checked.status_code == graded.status_code == 404


async def test_a_lesson_of_another_course_or_a_missing_block_is_404(
    guest: AsyncClient, maker: async_sessionmaker[AsyncSession]
) -> None:
    """The course must own the step and the block must be a test or a code block."""
    course = await seed(maker)
    other = await seed(maker, slug="geometry")
    step_id = course.steps["quiz"].step_id

    foreign = await guest.post(f"{_base(other.id, step_id)}/attempt")
    missing = await guest.post(
        f"/v1/lms/public/courses/{course.id}/steps/{step_id}/tests/nope/attempt"
    )
    not_code = await guest.post(
        f"/v1/lms/public/courses/{course.id}/steps/{step_id}/code/quiz/grade",
        json={"source": "print(1)"},
    )

    assert foreign.status_code == missing.status_code == not_code.status_code == 404


async def test_checks_are_rate_limited_per_address(
    guest: AsyncClient,
    maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Over the per-address check limit the practice routes answer 429."""
    module = sys.modules["app.interfaces.http.v1.lms_public.router"]
    monkeypatch.setattr(module, "CHECK_LIMIT", 2)
    course = await seed(maker)
    base = _base(course.id, course.steps["quiz"].step_id)
    body = {"attempt_id": str(uuid4()), "answers": RIGHT}

    codes = [
        (await guest.post(f"{base}/check", json=body)).status_code for _ in range(3)
    ]

    assert codes == [200, 200, 429]


async def _guest_by_address(
    http_client: HttpClientFactory, learning: LearningServices, address: dict[str, str]
) -> AsyncClient:
    """A guest client whose client address is ``address["ip"]``."""
    client: AsyncClient = await http_client(
        ROUTERS,
        {get_client_ip: lambda: address["ip"]},
        lms=SimpleNamespace(learning=learning),
    )
    return client


async def test_guest_grades_are_limited_per_address(
    http_client: HttpClientFactory,
    learning: LearningServices,
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Over the per-address grade limit a guest gets 429; another address does not."""
    monkeypatch.setattr(settings.lms, "code_guest_grade_per_minute", 1)
    address = {"ip": "203.0.113.1"}
    guest = await _guest_by_address(http_client, learning, address)
    course = await seed(maker)
    url = (
        f"/v1/lms/public/courses/{course.id}/steps/"
        f"{course.steps['quiz'].step_id}/code/code/grade"
    )

    first = await guest.post(url, json={"source": "print(1)"})
    limited = await guest.post(url, json={"source": "print(1)"})
    address["ip"] = "203.0.113.2"
    other = await guest.post(url, json={"source": "print(1)"})

    assert first.status_code != 429 and other.status_code != 429
    assert limited.status_code == 429
    assert 1 <= int(limited.headers["retry-after"]) <= 60


async def test_guest_grades_are_limited_per_course(
    http_client: HttpClientFactory,
    learning: LearningServices,
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The course limit counts every address together."""
    monkeypatch.setattr(settings.lms, "code_guest_grade_course_per_minute", 1)
    address = {"ip": "203.0.113.1"}
    guest = await _guest_by_address(http_client, learning, address)
    course = await seed(maker)
    url = (
        f"/v1/lms/public/courses/{course.id}/steps/"
        f"{course.steps['quiz'].step_id}/code/code/grade"
    )

    first = await guest.post(url, json={"source": "print(1)"})
    address["ip"] = "203.0.113.2"
    limited = await guest.post(url, json={"source": "print(1)"})

    assert first.status_code != 429
    assert limited.status_code == 429 and "retry-after" in limited.headers
