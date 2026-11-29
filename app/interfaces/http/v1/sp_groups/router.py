"""Routes of /v1/sp/groups."""

from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.modules.academic.application.schedule.group_directory import (
    DirectoryGroupData,
)
from app.shared.actor import Actor

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict

router = APIRouter(prefix="/v1/sp/groups", tags=["sp-groups"])

ContainerDep = Annotated[Container, Depends(get_container)]
ActorDep = Annotated[Actor, Depends(get_actor)]


class _Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DirectoryPersonResponse(_Model):
    """A person of a group."""

    user_id: UUID
    full_name: str


class DirectoryStudentResponse(_Model):
    """A roster row."""

    user_id: UUID
    full_name: str
    photo_url: str | None


class DirectoryGroupResponse(_Model):
    """A group in the directory."""

    id: UUID
    name: str
    grade: int | None
    curator: DirectoryPersonResponse | None
    head_student: DirectoryPersonResponse | None
    homeroom: str | None
    students_count: int
    students_hidden: bool


class DirectoryGroupDetailResponse(DirectoryGroupResponse):
    """A group with its roster; ``students`` is null while the roster is hidden."""

    students: list[DirectoryStudentResponse] | None


class VisibilityBody(BaseModel):
    """Body of PUT /v1/sp/groups/{id}/visibility."""

    students_hidden: bool


async def list_groups(
    container: ContainerDep, _actor: ActorDep
) -> list[DirectoryGroupResponse]:
    """List the groups, sorted naturally by name."""
    rows: list[DirectoryGroupData] = (
        await container.academic.schedule.list_directory_groups.execute()
    )
    return [DirectoryGroupResponse.model_validate(row) for row in rows]


async def get_group(
    group_id: UUID, container: ContainerDep, actor: ActorDep
) -> DirectoryGroupDetailResponse:
    """Return a group; the roster is null for outsiders when the group hides it."""
    row = await container.academic.schedule.get_directory_group.execute(actor, group_id)
    return DirectoryGroupDetailResponse.model_validate(row)


async def set_visibility(
    group_id: UUID, body: VisibilityBody, container: ContainerDep, actor: ActorDep
) -> Response:
    """Show or hide the roster; only the curator or an admin may."""
    await container.academic.schedule.set_students_hidden.execute(
        actor, group_id, body.students_hidden
    )
    return Response(status_code=204)


router.add_api_route(
    "", list_groups, methods=["GET"], response_model=list[DirectoryGroupResponse]
)
router.add_api_route(
    "/{group_id}",
    get_group,
    methods=["GET"],
    response_model=DirectoryGroupDetailResponse,
)
router.add_api_route(
    "/{group_id}/visibility", set_visibility, methods=["PUT"], status_code=204
)
