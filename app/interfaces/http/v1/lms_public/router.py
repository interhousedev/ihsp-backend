"""Routes of the guest side of the LMS: the catalogue, a course, a lesson, practice.

No Authorization header is read. Only published, active, public courses answer; a
draft, an unpublished, archived, invite-only or group course is a 404. Nothing
personal (progress, attempts, answers, enrolment) is exposed or written: a guest
keeps progress in the browser, and the practice routes grade without storing.
"""

from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_client_ip, get_container
from app.interfaces.http.v1.lms_learning.grade_replay import (
    IdempotencyKey,
    graded_once,
)
from app.interfaces.http.v1.lms_learning.handlers.grade_code import LearningGradeBody
from app.interfaces.http.v1.lms_learning.schemas import LearningAnswerBody
from app.modules.lms.application.learning.grade_code import LearningGradeView
from app.modules.lms.application.learning.views import (
    LearningAttemptResultView,
    LearningAttemptView,
    LearningCourseCardView,
    LearningGuestCoursePageView,
    LearningLandingView,
    LearningStepView,
)
from app.modules.lms.domain.learning.code_grading import MAX_WASM_BYTES

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

# Shared caches may keep a guest page briefly: it is the same for everyone.
PUBLIC_CACHE = "public, max-age=60"

# Guests are anonymous, so the routes are limited per client address.
GUEST_LIMIT = 120
GUEST_WINDOW_SECONDS = 60


async def limit_guest(
    container: Annotated[Container, Depends(get_container)],
    ip: Annotated[str | None, Depends(get_client_ip)],
) -> None:
    """Count one guest request per client address; over the limit answers 429."""
    await container.rate_limiter.hit(
        f"lms:public:{ip or 'unknown'}",
        limit=GUEST_LIMIT,
        window_seconds=GUEST_WINDOW_SECONDS,
    )


router = APIRouter(
    prefix="/v1/lms/public", tags=["lms-public"], dependencies=[Depends(limit_guest)]
)


@router.get("/courses")
async def list_public_courses(
    response: Response,
    container: Annotated[Container, Depends(get_container)],
    query: Annotated[str | None, Query(max_length=100)] = None,
) -> list[LearningCourseCardView]:
    """List the courses a guest may read, optionally filtered by title."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    cards: list[LearningCourseCardView] = (
        await container.lms.learning.public_courses.catalog(query)
    )
    return cards


@router.get("/courses/{slug}")
async def get_public_course(
    slug: str,
    response: Response,
    container: Annotated[Container, Depends(get_container)],
    lang: Annotated[str | None, Query(max_length=8)] = None,
) -> LearningGuestCoursePageView:
    """Show a public course in `lang`: description, staff names and outline."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    page: LearningGuestCoursePageView = (
        await container.lms.learning.public_courses.page(slug, lang)
    )
    return page


@router.get("/courses/{slug}/landing")
async def get_public_course_landing(
    slug: str,
    response: Response,
    container: Annotated[Container, Depends(get_container)],
    lang: Annotated[str | None, Query(max_length=8)] = None,
) -> LearningLandingView:
    """Describe a public course in `lang` (what it teaches, authors, syllabus)."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    view: LearningLandingView = (
        await container.lms.learning.get_course_landing.execute_public(slug, lang)
    )
    return view


@router.get("/courses/{course_id}/steps/{step_id}")
async def get_public_step(
    course_id: UUID,
    step_id: UUID,
    response: Response,
    container: Annotated[Container, Depends(get_container)],
    lang: Annotated[str | None, Query(max_length=8)] = None,
) -> LearningStepView:
    """Return a public lesson in `lang`, without answers or personal state."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    view: LearningStepView = await container.lms.learning.public_courses.step(
        course_id, step_id, lang
    )
    return view


# Checks are lighter than a page but each one grades; code runs in the sandbox
# (its limits per address and per course are IHSP_LMS__CODE_GUEST_GRADE_*).
CHECK_LIMIT = 30
PRACTICE_WINDOW_SECONDS = 60
NO_STORE = "no-store"

PRACTICE_RESPONSES: dict[int | str, dict[str, str]] = {
    404: {"description": "The course, lesson or block is not public."},
    429: {"description": "Too many checks from this address; try again in a minute."},
}


class LearningGuestCheckBody(BaseModel):
    """`POST .../tests/{block_id}/check`: the guest attempt id and its answers."""

    attempt_id: UUID
    answers: dict[str, LearningAnswerBody] = Field(max_length=500)


async def _hit(container: Container, kind: str, ip: str | None, limit: int) -> None:
    """Count one practice request of ``kind`` per client address."""
    await container.rate_limiter.hit(
        f"lms:public:{kind}:{ip or 'unknown'}",
        limit=limit,
        window_seconds=PRACTICE_WINDOW_SECONDS,
    )


@router.post(
    "/courses/{course_id}/steps/{step_id}/tests/{block_id}/attempt",
    responses=PRACTICE_RESPONSES,
)
async def start_public_test(
    course_id: UUID,
    step_id: UUID,
    block_id: str,
    response: Response,
    container: Annotated[Container, Depends(get_container)],
    ip: Annotated[str | None, Depends(get_client_ip)],
    lang: Annotated[str | None, Query(max_length=8)] = None,
) -> LearningAttemptView:
    """Draw a guest variant of a test; nothing is stored, keep the id to check it."""
    response.headers["Cache-Control"] = NO_STORE
    await _hit(container, "check", ip, CHECK_LIMIT)
    view: LearningAttemptView = await container.lms.learning.public_practice.start_test(
        course_id, step_id, block_id, lang
    )
    return view


@router.post(
    "/courses/{course_id}/steps/{step_id}/tests/{block_id}/check",
    responses=PRACTICE_RESPONSES,
)
async def check_public_test(
    course_id: UUID,
    step_id: UUID,
    block_id: str,
    body: LearningGuestCheckBody,
    response: Response,
    container: Annotated[Container, Depends(get_container)],
    ip: Annotated[str | None, Depends(get_client_ip)],
    lang: Annotated[str | None, Query(max_length=8)] = None,
) -> LearningAttemptResultView:
    """Grade a guest's answers; correct answers follow the test's reveal rule.

    Attempts are not counted, so "after the last attempt" never reveals them.
    """
    response.headers["Cache-Control"] = NO_STORE
    await _hit(container, "check", ip, CHECK_LIMIT)
    answers = {
        question_id: answer.model_dump(exclude_none=True)
        for question_id, answer in body.answers.items()
    }
    result: LearningAttemptResultView = (
        await container.lms.learning.public_practice.check_test(
            course_id, step_id, block_id, body.attempt_id, answers, lang
        )
    )
    return result


@router.post(
    "/courses/{course_id}/steps/{step_id}/code/{block_id}/grade",
    responses={
        **PRACTICE_RESPONSES,
        409: {"description": "A grade with this Idempotency-Key is still running."},
        413: {"description": f"The WASI module is larger than {MAX_WASM_BYTES} bytes."},
        503: {"description": "Every grading slot is busy; see Retry-After."},
    },
)
async def grade_public_code(
    course_id: UUID,
    step_id: UUID,
    block_id: str,
    body: LearningGradeBody,
    response: Response,
    container: Annotated[Container, Depends(get_container)],
    ip: Annotated[str | None, Depends(get_client_ip)],
    idempotency_key: IdempotencyKey = None,
) -> LearningGradeView:
    """Grade a guest's code against the block's tests; the score is not kept.

    Hidden tests report only whether they passed and an error category. Limited
    per client address and per course; a retry with the same ``Idempotency-Key``
    replays the first grade.
    """
    response.headers["Cache-Control"] = NO_STORE
    limits = container.settings.lms

    async def grade() -> LearningGradeView:
        await _hit(container, "grade", ip, limits.code_guest_grade_per_minute)
        await container.rate_limiter.hit(
            f"lms:public:grade-course:{course_id}",
            limit=limits.code_guest_grade_course_per_minute,
            window_seconds=PRACTICE_WINDOW_SECONDS,
        )
        practice = container.lms.learning.public_practice
        view: LearningGradeView = await practice.grade_code(
            course_id, step_id, block_id, body.source, body.wasm_b64, body.runtime
        )
        return view

    return await graded_once(
        container.redis,
        f"guest:{ip or 'unknown'}:{course_id}:{step_id}:{block_id}",
        idempotency_key,
        ttl_seconds=limits.code_grade_idempotency_seconds,
        queue_seconds=limits.code_grade_queue_seconds,
        grade=grade,
    )
