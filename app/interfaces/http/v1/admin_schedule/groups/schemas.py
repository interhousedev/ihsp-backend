"""Schemas of the group routes (also used by the staff group routes)."""

from typing import Literal
from uuid import UUID

from app.interfaces.http.v1.admin_schedule.shared_schemas import (
    ApiModel,
    PersonRefResponse,
)

from pydantic import BaseModel, Field


class GroupCreateBody(BaseModel):
    """Body of POST /v1/admin/groups."""

    name: str = Field(min_length=1, max_length=64)
    emis_group_id: int | None = None
    current_semester: int | None = Field(default=None, ge=1, le=12)


class HeadStudentBody(BaseModel):
    """Body of PUT /v1/admin/groups/{id}/head-student; null clears the head student."""

    student_id: UUID | None


class GroupPatchBody(BaseModel):
    """Body of PATCH /v1/admin/groups/{id}; send null to clear curator or head."""

    curator_id: UUID | None = None
    head_student_id: UUID | None = None
    status: Literal["active", "archived"] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=64)
    current_semester: int | None = Field(default=None, ge=1, le=12)
    homeroom: str | None = Field(default=None, max_length=64)
    students_hidden: bool | None = None


class GroupHiddenBody(BaseModel):
    """Body of PUT /v1/admin/groups/{id}/hidden."""

    hidden: bool


class SubgroupAssignmentBody(BaseModel):
    """One student and the subgroup to set (null clears it)."""

    user_id: UUID
    subgroup: Literal[1, 2] | None


class SubgroupsBody(BaseModel):
    """Body of PUT .../subgroups."""

    assignments: list[SubgroupAssignmentBody] = Field(max_length=500)


class GroupItemResponse(ApiModel):
    """GroupItem."""

    id: UUID
    name: str
    slug: str
    current_semester: int | None
    status: Literal["active", "archived"]
    hidden: bool
    students_count: int
    subgroups_assigned: int
    unregistered_count: int
    curator: PersonRefResponse | None
    head_student: PersonRefResponse | None
    homeroom: str | None = None
    students_hidden: bool = False


class GroupStudentResponse(ApiModel):
    """GroupStudent."""

    user_id: UUID
    first_name: str
    last_name: str
    subgroup: Literal[1, 2] | None
    status: Literal["active", "left"]
    registered: bool


class GroupDetailResponse(GroupItemResponse):
    """GroupDetail."""

    emis_group_id: int | None
    students: list[GroupStudentResponse]
