"""A student's profile privacy and discovery (identity; readers: sp, admission).

The owner decides which sections of the profile other students see and whether
other students may find them for projects by their interests. Staff always see
everything. The identification (entrance face) photo is never part of a profile.
"""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.shared.actor import Actor
from app.shared.base_error import ForbiddenError, NotFoundError

INTERESTS_MAX = 1000


@dataclass(frozen=True, slots=True)
class ProfilePrivacy:
    """The owner's choices; a student without a stored row has the defaults."""

    user_id: UUID
    show_photo: bool = False
    show_certificates: bool = True
    show_courses: bool = True
    show_badges: bool = True
    discoverable: bool = True
    interests: str = ""
    confirmed_at: dt.datetime | None = None


class ProfilePrivacyStudentOnlyError(ForbiddenError):
    """Only a student has profile privacy settings."""

    code = "identity/profile-privacy-student-only"
    message_key = "profile-privacy-student-only"


class NoAdmissionDataError(NotFoundError):
    """The student's admission application holds nothing to draft interests from."""

    code = "identity/no-admission-data"
    message_key = "profile-privacy-no-admission-data"


class ProfilePrivacyDirectory(Protocol):
    """Read the privacy of other users (defaults for those without a row)."""

    async def for_users(self, user_ids: Sequence[UUID]) -> dict[UUID, ProfilePrivacy]:
        """Return the privacy of every requested user."""
        ...

    async def discoverable(self) -> list[ProfilePrivacy]:
        """Return the stored rows of users who allow discovery.

        Users without a row are discoverable by default but have no interests yet,
        so the reader decides whether it needs them.
        """
        ...


class AdmissionInterestsSource(Protocol):
    """Draft interests from the student's own admission application (admission)."""

    async def execute(self, actor: Actor, locale: str) -> str:
        """Return the draft; `NoAdmissionDataError` when there is nothing to use."""
        ...


@dataclass(frozen=True, slots=True)
class DiscoverableStudent:
    """A student who allows discovery, with what a match may look at."""

    user_id: UUID
    full_name: str
    group_name: str | None
    interests: str
    certificates: tuple[str, ...]


class StudentDiscovery(Protocol):
    """Students other students may find for projects (consumer: admission)."""

    async def candidates(self, exclude: UUID) -> list[DiscoverableStudent]:
        """Active discoverable students except `exclude` (the viewer)."""
        ...
