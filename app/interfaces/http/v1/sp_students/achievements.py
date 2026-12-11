"""Response of the achievements pages and the route `/v1/sp/me/achievements`."""

import datetime as dt
from typing import Annotated, Literal
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.modules.identity.application.student_achievements import (
    StudentAchievementsData,
)
from app.shared.actor import Actor

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

router = APIRouter(prefix="/v1/sp/me", tags=["sp-students"])


class _Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AchievementCourseResponse(_Model):
    """An enrolled course."""

    course_id: UUID
    title: str
    progress_pct: int
    completed: bool
    cover_url: str | None


class AchievementBadgeResponse(_Model):
    """An earned badge."""

    id: UUID
    title: str
    image_url: str | None
    awarded_at: dt.datetime
    course_title: str | None


class AchievementCertificateResponse(_Model):
    """A school or course certificate."""

    id: UUID
    title: str
    source: Literal["lms", "school"]
    issued_at: dt.date | None
    url: str | None


class AchievementStatsResponse(_Model):
    """Counts of the achievements."""

    courses_enrolled: int
    courses_completed: int
    badges: int
    certificates: int


class StudentAchievementsResponse(_Model):
    """Courses, badges and certificates of a student."""

    courses: list[AchievementCourseResponse]
    badges: list[AchievementBadgeResponse]
    certificates: list[AchievementCertificateResponse]
    stats: AchievementStatsResponse

    @classmethod
    def of(cls, data: StudentAchievementsData) -> "StudentAchievementsResponse":
        """Build the response from the use case result."""
        return cls.model_validate(data)


async def get_my_achievements(
    container: Annotated[Container, Depends(get_container)],
    actor: Annotated[Actor, Depends(get_actor)],
) -> StudentAchievementsResponse:
    """Return my courses, badges and certificates."""
    return StudentAchievementsResponse.of(
        await container.student_achievements.of(actor.user_id, actor.user_id)
    )


router.add_api_route(
    "/achievements",
    get_my_achievements,
    methods=["GET"],
    response_model=StudentAchievementsResponse,
    operation_id="sp_my_achievements",
)
