"""A student's achievements: courses with progress, badges and certificates.

The page of the student themself and the counselor view share this use case; who may
open which student is decided by the caller, never here, and no privacy flag applies.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.shared.contracts.identity import IdentityDirectory
from app.shared.contracts.student_profile import StudentAchievementsSource

COMPLETED_PCT = 100


@dataclass(frozen=True, slots=True)
class AchievementCourseItem:
    """An enrolled course."""

    course_id: UUID
    title: str
    progress_pct: int
    completed: bool
    cover_url: str | None


@dataclass(frozen=True, slots=True)
class AchievementBadgeItem:
    """An earned badge."""

    id: UUID
    title: str
    image_url: str | None
    awarded_at: dt.datetime
    course_title: str | None


@dataclass(frozen=True, slots=True)
class AchievementCertificateItem:
    """A school or course certificate."""

    id: UUID
    title: str
    source: Literal["lms", "school"]
    issued_at: dt.date | None
    url: str | None


@dataclass(frozen=True, slots=True)
class AchievementStats:
    """Counts shown at the top of the page."""

    courses_enrolled: int
    courses_completed: int
    badges: int
    certificates: int


@dataclass(frozen=True, slots=True)
class StudentAchievementsData:
    """Everything the achievements page shows."""

    courses: list[AchievementCourseItem]
    badges: list[AchievementBadgeItem]
    certificates: list[AchievementCertificateItem]
    stats: AchievementStats


class StudentAchievements:
    """Collect the achievements of a student."""

    def __init__(
        self, *, identity: IdentityDirectory, source: StudentAchievementsSource
    ) -> None:
        """Store the ports."""
        self._identity = identity
        self._source = source

    async def of(self, viewer_id: UUID, user_id: UUID) -> StudentAchievementsData:
        """Return the achievements of `user_id`, titled in the viewer's language."""
        viewer = await self._identity.get_user(viewer_id)
        locale = viewer.locale if viewer is not None else "en"
        courses = [
            AchievementCourseItem(
                course_id=c.id,
                title=c.title,
                progress_pct=c.progress_pct,
                completed=c.progress_pct >= COMPLETED_PCT,
                cover_url=c.cover_url,
            )
            for c in await self._source.courses_enrolled(user_id)
        ]
        badges = [
            AchievementBadgeItem(
                b.id, b.title, b.image_url, b.awarded_at, b.course_title
            )
            for b in await self._source.badges_earned(user_id, locale)
        ]
        certificates = [
            AchievementCertificateItem(c.id, c.title, c.source, c.issued_at, c.url)
            for c in await self._source.certificates(user_id, locale)
        ]
        return StudentAchievementsData(
            courses=courses,
            badges=badges,
            certificates=certificates,
            stats=AchievementStats(
                courses_enrolled=len(courses),
                courses_completed=sum(c.completed for c in courses),
                badges=len(badges),
                certificates=len(certificates),
            ),
        )


__all__ = ["StudentAchievements", "StudentAchievementsData"]
