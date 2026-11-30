"""Routes /v1/sp/students: search and the profile of a student."""

import datetime as dt
from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.modules.identity.application.student_profile import (
    SEARCH_LIMIT,
    SEARCH_MIN_CHARS,
    StudentHit,
    StudentProfileData,
)
from app.shared.actor import Actor

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

router = APIRouter(prefix="/v1/sp/students", tags=["sp-students"])

ContainerDep = Annotated[Container, Depends(get_container)]
ActorDep = Annotated[Actor, Depends(get_actor)]


class _Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class StudentHitResponse(_Model):
    """A student found by name."""

    user_id: UUID
    full_name: str
    group_name: str | None
    photo_url: str | None


class ProfileGroupResponse(_Model):
    """The group of a student."""

    id: UUID
    name: str


class ProfileCertificateResponse(_Model):
    """A certificate on the profile."""

    id: UUID
    title: str
    issued_at: dt.date | None
    url: str | None


class ProfileCourseResponse(_Model):
    """A passed course."""

    id: UUID
    title: str
    completed_at: dt.datetime


class ProfileBadgeResponse(_Model):
    """An earned badge."""

    id: UUID
    title: str
    image_url: str | None


class StudentProfileResponse(_Model):
    """A student's profile; a null section is hidden by the owner or not allowed."""

    user_id: UUID
    full_name: str
    photo_url: str | None
    group: ProfileGroupResponse | None
    rating_place: int | None
    certificates: list[ProfileCertificateResponse] | None
    courses_passed: list[ProfileCourseResponse] | None
    badges: list[ProfileBadgeResponse] | None
    gpa: float | None
    interests: str | None


async def search_students(
    container: ContainerDep,
    actor: ActorDep,
    q: Annotated[str, Query(min_length=SEARCH_MIN_CHARS, max_length=100)],
) -> list[StudentHitResponse]:
    """Find active students by name (at least 2 characters, at most 20 results)."""
    hits: list[StudentHit] = await container.student_profiles.search(actor, q)
    return [StudentHitResponse.model_validate(hit) for hit in hits]


async def get_student_profile(
    user_id: UUID, container: ContainerDep, actor: ActorDep
) -> StudentProfileResponse:
    """Return a student's profile as the caller may see it."""
    data: StudentProfileData = await container.student_profiles.profile(actor, user_id)
    return StudentProfileResponse.model_validate(data)


router.add_api_route(
    "/search",
    search_students,
    methods=["GET"],
    response_model=list[StudentHitResponse],
    summary=f"Search students by name (up to {SEARCH_LIMIT})",
)
router.add_api_route(
    "/{user_id}/profile",
    get_student_profile,
    methods=["GET"],
    response_model=StudentProfileResponse,
)
