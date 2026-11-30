"""The groups directory of the student app: every group, its curator and roster."""

import re
from collections import Counter
from dataclasses import dataclass
from uuid import UUID

from app.modules.academic.application.schedule.common import UowFactory
from app.modules.academic.application.schedule.group_access import (
    ensure_curator_or_admin,
)
from app.modules.academic.application.schedule.ports.unit_of_work import (
    ScheduleUnitOfWork,
)
from app.modules.academic.domain.schedule.errors import GroupNotFoundError
from app.modules.academic.domain.schedule.group import Group
from app.modules.academic.domain.schedule.photo_export import full_name
from app.modules.academic.domain.schedule.student import Student
from app.shared.actor import Actor, Role
from app.shared.contracts.identity import IdentityDirectory, UserRef


@dataclass(frozen=True, slots=True)
class DirectoryPersonData:
    """A person with the full name."""

    user_id: UUID
    full_name: str


@dataclass(frozen=True, slots=True)
class DirectoryStudentData:
    """A roster row."""

    user_id: UUID
    full_name: str
    photo_url: str | None


@dataclass(frozen=True, slots=True)
class DirectoryGroupData:
    """One group of the directory; ``students`` is None when the roster is hidden."""

    id: UUID
    name: str
    grade: int | None
    curator: DirectoryPersonData | None
    head_student: DirectoryPersonData | None
    homeroom: str | None
    students_count: int
    students_hidden: bool
    students: list[DirectoryStudentData] | None = None


def natural_key(name: str) -> list[tuple[int, int, str]]:
    """Sort key where "2TN2" < "2TN10" and digits compare as numbers."""
    return [
        (0, int(part), "") if part.isdigit() else (1, 0, part.casefold())
        for part in re.split(r"(\d+)", name)
        if part
    ]


def _person(
    users: dict[UUID, UserRef], user_id: UUID | None
) -> DirectoryPersonData | None:
    user = users.get(user_id) if user_id else None
    if user is None:
        return None
    return DirectoryPersonData(
        user_id=user.id,
        full_name=full_name(user.last_name, user.first_name, user.middle_name),
    )


class _Directory:
    def __init__(self, uow_factory: UowFactory, identity: IdentityDirectory) -> None:
        self.uow_factory = uow_factory
        self.identity = identity

    async def _rows(
        self, uow: ScheduleUnitOfWork, groups: list[Group], counts: Counter[UUID]
    ) -> list[DirectoryGroupData]:
        ids = {i for g in groups for i in (g.curator_id, g.head_student_id) if i}
        users = await self.identity.get_users(sorted(ids)) if ids else {}
        return [
            DirectoryGroupData(
                id=g.id,
                name=g.name,
                grade=g.course,
                curator=_person(users, g.curator_id),
                head_student=_person(users, g.head_student_id),
                homeroom=g.homeroom,
                students_count=counts[g.id],
                students_hidden=g.students_hidden,
            )
            for g in groups
        ]


class ListDirectoryGroups(_Directory):
    """Return the active, visible groups sorted naturally by name."""

    async def execute(self) -> list[DirectoryGroupData]:
        """List the groups with student counts."""
        async with self.uow_factory() as uow:
            groups = await uow.groups.list_all("active")
            groups.sort(key=lambda g: natural_key(g.name))
            counts: Counter[UUID] = Counter(
                s.group_id
                for s in await uow.students.list_filtered(status="active")
                if s.group_id is not None
            )
            return await self._rows(uow, groups, counts)


class GetDirectoryGroup(_Directory):
    """Return one group; the roster only for those who may see it."""

    async def execute(self, actor: Actor, group_id: UUID) -> DirectoryGroupData:
        """Hide the roster when the group asks for it and the viewer is an outsider."""
        async with self.uow_factory() as uow:
            group = await uow.groups.get(group_id)
            if group is None or group.hidden:
                raise GroupNotFoundError()
            roster = await uow.students.list_filtered(
                group_id=group_id, status="active"
            )
            row = (await self._rows(uow, [group], Counter({group.id: len(roster)})))[0]
            if group.students_hidden and not _may_see_roster(actor, group, roster):
                return row
        ids = [s.user_id for s in roster]
        users = await self.identity.get_users(ids) if ids else {}
        photos = await self.identity.photo_urls(ids) if ids else {}
        students = [
            DirectoryStudentData(
                user_id=i,
                full_name=full_name(u.last_name, u.first_name, u.middle_name),
                photo_url=photos.get(i),
            )
            for i, u in users.items()
        ]
        students.sort(key=lambda s: s.full_name.casefold())
        return _with(row, students)


def _with(
    row: DirectoryGroupData, students: list[DirectoryStudentData]
) -> DirectoryGroupData:
    return DirectoryGroupData(
        id=row.id,
        name=row.name,
        grade=row.grade,
        curator=row.curator,
        head_student=row.head_student,
        homeroom=row.homeroom,
        students_count=row.students_count,
        students_hidden=row.students_hidden,
        students=students,
    )


def _may_see_roster(actor: Actor, group: Group, roster: list[Student]) -> bool:
    if actor.has(Role.ADMIN) or group.curator_id == actor.user_id:
        return True
    return any(s.user_id == actor.user_id for s in roster)


class SetStudentsHidden(_Directory):
    """The curator (or an admin) hides or shows the roster to other groups."""

    async def execute(
        self, actor: Actor, group_id: UUID, students_hidden: bool
    ) -> None:
        """Save the flag; anyone else gets 403."""
        async with self.uow_factory() as uow:
            group = await uow.groups.get(group_id)
            if group is None:
                raise GroupNotFoundError()
            ensure_curator_or_admin(actor, group)
            group.students_hidden = students_hidden
            await uow.groups.save(group)
            await uow.commit()
