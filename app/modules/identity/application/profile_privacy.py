"""A student's profile privacy: read, save, draft interests from admission."""

import dataclasses
from dataclasses import dataclass

from app.modules.identity.ports.profile_privacy_repository import (
    ProfilePrivacyRepository,
)
from app.shared.actor import Actor, Role
from app.shared.base_error import ValidationFailedError
from app.shared.clock import Clock
from app.shared.contracts.profile_privacy import (
    INTERESTS_MAX,
    AdmissionInterestsSource,
    NoAdmissionDataError,
    ProfilePrivacy,
    ProfilePrivacyStudentOnlyError,
)


@dataclass(frozen=True, slots=True)
class ProfilePrivacyChange:
    """What the student sends: every owner's choice, not the confirmation time."""

    show_photo: bool
    show_certificates: bool
    show_courses: bool
    show_badges: bool
    discoverable: bool
    interests: str


class ProfilePrivacyService:
    """Only a student has profile privacy; saving confirms it."""

    def __init__(self, repo: ProfilePrivacyRepository, clock: Clock) -> None:
        """Store the ports; the admission source is attached later."""
        self._repo = repo
        self._clock = clock
        self._interests: AdmissionInterestsSource | None = None

    def attach_interests_source(self, source: AdmissionInterestsSource) -> None:
        """Set the admission drafter once the admission module is built."""
        self._interests = source

    @staticmethod
    def _student_only(actor: Actor) -> None:
        if not actor.has(Role.STUDENT):
            raise ProfilePrivacyStudentOnlyError()

    async def get(self, actor: Actor) -> ProfilePrivacy:
        """Return the stored privacy or the defaults."""
        self._student_only(actor)
        stored = await self._repo.get(actor.user_id)
        return stored or ProfilePrivacy(user_id=actor.user_id)

    async def save(self, actor: Actor, change: ProfilePrivacyChange) -> ProfilePrivacy:
        """Store the choices and mark them confirmed now."""
        self._student_only(actor)
        interests = change.interests.strip()
        if len(interests) > INTERESTS_MAX:
            raise ValidationFailedError(params={"field": "interests"})
        privacy = ProfilePrivacy(
            user_id=actor.user_id,
            **dataclasses.asdict(change) | {"interests": interests},
            confirmed_at=self._clock.now(),
        )
        await self._repo.save(privacy)
        return privacy

    async def import_admission(self, actor: Actor, locale: str) -> str:
        """Return interests drafted from the student's admission application."""
        self._student_only(actor)
        if self._interests is None:
            raise NoAdmissionDataError()
        return (await self._interests.execute(actor, locale))[:INTERESTS_MAX]
