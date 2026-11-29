"""What a student or staff member sees on a student's profile, and the student search.

The owner's privacy flags hide sections; staff see everything. The GPA is shown only
to staff and to students of the same academic group.
"""

from dataclasses import dataclass
from uuid import UUID

from app.shared.actor import Actor, Role
from app.shared.base_error import NotFoundError, ValidationFailedError
from app.shared.contracts.identity import (
    IdentityDirectory,
    UserRef,
    UserStatus,
    peer_photo_ids,
)
from app.shared.contracts.profile_privacy import (
    ProfilePrivacy,
    ProfilePrivacyDirectory,
)
from app.shared.contracts.student_profile import (
    ShowcaseBadge,
    ShowcaseCertificate,
    ShowcaseCourse,
    StudentGroup,
    StudentShowcase,
    StudentStanding,
)

SEARCH_MIN_CHARS = 2
SEARCH_LIMIT = 20
PHOTO_URL_TTL_SECONDS = 600


@dataclass(frozen=True, slots=True)
class StudentHit:
    """A search result."""

    user_id: UUID
    full_name: str
    group_name: str | None
    photo_url: str | None


@dataclass(frozen=True, slots=True)
class StudentProfileData:
    """A profile as the viewer may see it; None means hidden or not available."""

    user_id: UUID
    full_name: str
    photo_url: str | None
    group: StudentGroup | None
    rating_place: int | None
    certificates: list[ShowcaseCertificate] | None
    courses_passed: list[ShowcaseCourse] | None
    badges: list[ShowcaseBadge] | None
    gpa: float | None
    interests: str | None


def _is_staff(actor: Actor) -> bool:
    return any(role is not Role.STUDENT for role in actor.roles)


def _full_name(user: UserRef) -> str:
    return f"{user.first_name} {user.last_name}".strip()


class StudentProfiles:
    """Profiles of students for other students and staff."""

    def __init__(
        self,
        *,
        identity: IdentityDirectory,
        privacy: ProfilePrivacyDirectory,
        showcase: StudentShowcase,
        standing: StudentStanding,
    ) -> None:
        """Store the ports."""
        self._identity = identity
        self._privacy = privacy
        self._showcase = showcase
        self._standing = standing

    async def _student(self, user_id: UUID) -> UserRef:
        user = await self._identity.get_user(user_id)
        if (
            user is None
            or user.status is not UserStatus.ACTIVE
            or Role.STUDENT not in user.roles
        ):
            raise NotFoundError(params={"user_id": str(user_id)})
        return user

    async def _photo(
        self, actor: Actor, user: UserRef, privacy: ProfilePrivacy
    ) -> str | None:
        if not (_is_staff(actor) or privacy.show_photo):
            return None
        if not peer_photo_ids(actor.user_id, {user.id: user}, actor.roles):
            return None
        urls = await self._identity.photo_urls(
            [user.id], ttl_seconds=PHOTO_URL_TTL_SECONDS
        )
        return urls.get(user.id)

    async def profile(self, actor: Actor, user_id: UUID) -> StudentProfileData:
        """Return the profile of an active student; 404 for anyone else."""
        user = await self._student(user_id)
        privacy = (await self._privacy.for_users([user_id]))[user_id]
        staff = _is_staff(actor)
        viewer = await self._identity.get_user(actor.user_id)
        locale = viewer.locale if viewer is not None else user.locale
        group = await self._standing.group_of(user_id)
        return StudentProfileData(
            user_id=user_id,
            full_name=_full_name(user),
            photo_url=await self._photo(actor, user, privacy),
            group=group,
            rating_place=await self._standing.rating_place(user_id),
            certificates=(
                await self._showcase.certificates(user_id, locale)
                if staff or privacy.show_certificates
                else None
            ),
            courses_passed=(
                await self._showcase.courses_passed(user_id)
                if staff or privacy.show_courses
                else None
            ),
            badges=(
                await self._showcase.badges(user_id, locale)
                if staff or privacy.show_badges
                else None
            ),
            gpa=(
                await self._standing.gpa(user_id)
                if await self._may_see_gpa(actor, group)
                else None
            ),
            interests=(
                (privacy.interests or None) if staff or privacy.discoverable else None
            ),
        )

    async def _may_see_gpa(self, actor: Actor, group: StudentGroup | None) -> bool:
        if _is_staff(actor):
            return True
        if group is None:
            return False
        own = await self._standing.group_of(actor.user_id)
        return own is not None and own.id == group.id

    async def search(self, actor: Actor, query: str) -> list[StudentHit]:
        """Find active students by name; at least two characters, at most 20."""
        text = query.strip()
        if len(text) < SEARCH_MIN_CHARS:
            raise ValidationFailedError(params={"q": "too-short"})
        found = await self._identity.search_users(
            text, roles=[Role.STUDENT], limit=SEARCH_LIMIT * 2
        )
        users = [
            u
            for u in found
            if u.status is UserStatus.ACTIVE and Role.STUDENT in u.roles
        ][:SEARCH_LIMIT]
        flags = await self._privacy.for_users([u.id for u in users])
        staff = _is_staff(actor)
        allowed = {u.id: u for u in users if staff or flags[u.id].show_photo}
        photos = await self._identity.photo_urls(
            peer_photo_ids(actor.user_id, allowed, actor.roles),
            ttl_seconds=PHOTO_URL_TTL_SECONDS,
        )
        hits: list[StudentHit] = []
        for user in users:
            group = await self._standing.group_of(user.id)
            hits.append(
                StudentHit(
                    user_id=user.id,
                    full_name=_full_name(user),
                    group_name=group.name if group else None,
                    photo_url=photos.get(user.id),
                )
            )
        return hits


__all__ = ["StudentHit", "StudentProfileData", "StudentProfiles"]
