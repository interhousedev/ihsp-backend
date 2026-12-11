"""StudentShowcase and StudentStanding over the lms, certificates and academic modules.

Reads another student's record; who may see which part is decided by the profile use
case (`identity.application.student_profile`), never here.
"""

import datetime as dt
from typing import TYPE_CHECKING
from uuid import UUID

from app.bootstrap.adapters.admission_certificates import AdmissionCertificatesAdapter
from app.shared.actor import Actor, Role
from app.shared.contracts.student_profile import (
    AchievementBadge,
    AchievementCourse,
    ShowcaseBadge,
    ShowcaseCertificate,
    ShowcaseCourse,
    StudentGroup,
)

if TYPE_CHECKING:
    from app.bootstrap.container import Container

PASSED_PCT = 100


def _label(labels: dict[str, str], locale: str) -> str:
    return labels.get(locale) or labels.get("en") or next(iter(labels.values()), "")


def _as(user_id: UUID, role: Role) -> Actor:
    return Actor(user_id=user_id, roles=frozenset({role}))


class StudentProfileAdapter:
    """Achievements and standing of a student, read lazily from the container."""

    def __init__(self, container: "Container") -> None:
        """Keep the container; modules are read when a request needs them."""
        self.container = container

    async def certificates(
        self, user_id: UUID, locale: str
    ) -> list[ShowcaseCertificate]:
        """School certificates and issued course certificates, newest first."""
        certs = self.container.certificates
        school = await AdmissionCertificatesAdapter(
            certs.list_types, certs.list_my_entries
        ).for_student(user_id)
        out = [
            ShowcaseCertificate(
                id=entry.entry_id,
                title=entry.name(locale),
                issued_at=entry.issued_at,
                url=None,
            )
            for entry in school
        ]
        course_certs = self.container.course_certificates
        for held in await course_certs.list_issued_for(user_id):
            out.append(
                ShowcaseCertificate(
                    id=held.id,
                    title=held.course_title,
                    issued_at=held.issued_at.date(),
                    url=course_certs.verify_url(held.code),
                    source="lms",
                )
            )
        return sorted(out, key=lambda c: c.issued_at or dt.date.min, reverse=True)

    async def courses_passed(self, user_id: UUID) -> list[ShowcaseCourse]:
        """Courses finished at 100 percent, newest first."""
        return await self._passed(user_id)

    async def _passed(self, user_id: UUID) -> list[ShowcaseCourse]:
        record = self.container.lms.learning.learning_record
        rows = await record.courses(_as(user_id, Role.STUDENT))
        done = [
            ShowcaseCourse(row.course_id, row.title, row.last_activity_at)
            for row in rows
            if row.progress_pct >= PASSED_PCT and row.last_activity_at is not None
        ]
        return sorted(done, key=lambda c: c.completed_at, reverse=True)

    async def badges(self, user_id: UUID, locale: str) -> list[ShowcaseBadge]:
        """Earned badges; the owner is asked as an LMS administrator to see all."""
        view = await self.container.lms.badges.of_user(
            _as(user_id, Role.LMS_ADMIN), user_id
        )
        return [
            ShowcaseBadge(
                id=earned.badge.id,
                title=_label(earned.badge.name.model_dump(), locale),
                image_url=earned.badge.design.image_url,
            )
            for earned in view.earned
        ]

    async def courses_enrolled(self, user_id: UUID) -> list[AchievementCourse]:
        """Every enrolled course with its progress, finished or not."""
        record = self.container.lms.learning.learning_record
        rows = await record.courses(_as(user_id, Role.STUDENT))
        return [
            AchievementCourse(row.course_id, row.title, row.progress_pct, row.cover_url)
            for row in rows
        ]

    async def badges_earned(self, user_id: UUID, locale: str) -> list[AchievementBadge]:
        """Earned badges with the award time and course, newest first."""
        view = await self.container.lms.badges.of_user(
            _as(user_id, Role.LMS_ADMIN), user_id
        )
        earned = sorted(view.earned, key=lambda e: e.awarded_at, reverse=True)
        return [
            AchievementBadge(
                id=e.badge.id,
                title=_label(e.badge.name.model_dump(), locale),
                image_url=e.badge.design.image_url,
                awarded_at=e.awarded_at,
                course_title=e.course_title or None,
            )
            for e in earned
        ]

    async def group_of(self, user_id: UUID) -> StudentGroup | None:
        """Return the active group of the student."""
        ref = await self.container.academic.schedule.queries.get_student(user_id)
        if ref is None or ref.status != "active":
            return None
        return StudentGroup(id=ref.group_id, name=ref.group_name)

    async def gpa(self, user_id: UUID) -> float | None:
        """Return the overall GPA."""
        gpas = await self.container.academic.marks.queries.gpa_for_users(
            [user_id], None
        )
        return gpas.get(user_id)

    async def rating_place(self, user_id: UUID) -> int | None:
        """Return the place in the overall rating of the year."""
        return await self.container.academic.marks.get_overall_rating.place_of(user_id)
