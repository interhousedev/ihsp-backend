"""A student's profile sections (provider: lms, certificates, academic).

The sections come from different modules; the profile use case (identity) joins them
and applies the owner's privacy flags. Nothing here decides who may see what.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ShowcaseCertificate:
    """A school certificate entry or an issued course certificate."""

    id: UUID
    title: str
    issued_at: dt.date | None
    url: str | None
    source: Literal["lms", "school"] = "school"


@dataclass(frozen=True, slots=True)
class ShowcaseCourse:
    """A course the student has passed."""

    id: UUID
    title: str
    completed_at: dt.datetime


@dataclass(frozen=True, slots=True)
class ShowcaseBadge:
    """A badge the student earned."""

    id: UUID
    title: str
    image_url: str | None


class StudentShowcase(Protocol):
    """Read the achievements of a student; the caller applies the privacy flags."""

    async def certificates(
        self, user_id: UUID, locale: str
    ) -> list[ShowcaseCertificate]:
        """School certificates and issued course certificates, newest first."""
        ...

    async def courses_passed(self, user_id: UUID) -> list[ShowcaseCourse]:
        """Courses finished at 100 percent, newest first."""
        ...

    async def badges(self, user_id: UUID, locale: str) -> list[ShowcaseBadge]:
        """Earned badges across all courses."""
        ...


@dataclass(frozen=True, slots=True)
class AchievementCourse:
    """An enrolled course with the student's progress."""

    id: UUID
    title: str
    progress_pct: int
    cover_url: str | None


@dataclass(frozen=True, slots=True)
class AchievementBadge:
    """An earned badge with when and in which course it was awarded."""

    id: UUID
    title: str
    image_url: str | None
    awarded_at: dt.datetime
    course_title: str | None


class StudentAchievementsSource(Protocol):
    """Everything a student has achieved, for the student's own achievements page."""

    async def certificates(
        self, user_id: UUID, locale: str
    ) -> list[ShowcaseCertificate]:
        """School and course certificates, newest first."""
        ...

    async def courses_enrolled(self, user_id: UUID) -> list[AchievementCourse]:
        """All enrolled courses with progress, in progress or finished."""
        ...

    async def badges_earned(self, user_id: UUID, locale: str) -> list[AchievementBadge]:
        """Earned badges, newest first."""
        ...


@dataclass(frozen=True, slots=True)
class StudentGroup:
    """The group a student belongs to."""

    id: UUID
    name: str


class StudentStanding(Protocol):
    """Group, GPA and rating place of a student (provider: academic)."""

    async def group_of(self, user_id: UUID) -> StudentGroup | None:
        """Return the active group of the student, or None."""
        ...

    async def gpa(self, user_id: UUID) -> float | None:
        """Return the overall GPA, or None when there are no marks."""
        ...

    async def rating_place(self, user_id: UUID) -> int | None:
        """Return the place in the overall rating of the year, or None when unranked."""
        ...
