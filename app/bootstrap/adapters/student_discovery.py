"""`StudentDiscovery`: discoverable students with names, groups and certificates."""

from uuid import UUID

from app.shared.actor import Role
from app.shared.contracts.academic import AcademicMembership
from app.shared.contracts.certificates import CertificateRoster
from app.shared.contracts.identity import IdentityDirectory, UserStatus
from app.shared.contracts.profile_privacy import (
    DiscoverableStudent,
    ProfilePrivacyDirectory,
)


class StudentDiscoveryAdapter:
    """Joins the privacy rows with identity, academic groups and certificates."""

    def __init__(
        self,
        privacy: ProfilePrivacyDirectory,
        identity: IdentityDirectory,
        membership: AcademicMembership,
        certificates: CertificateRoster,
    ) -> None:
        """Keep the contracts."""
        self._privacy = privacy
        self._identity = identity
        self._membership = membership
        self._certificates = certificates

    async def candidates(self, exclude: UUID) -> list[DiscoverableStudent]:
        """Active discoverable students except `exclude`."""
        rows = [r for r in await self._privacy.discoverable() if r.user_id != exclude]
        if not rows:
            return []
        ids = [r.user_id for r in rows]
        users = await self._identity.get_users(ids)
        certs = await self._certificates.for_students(ids)
        out: list[DiscoverableStudent] = []
        for row in rows:
            user = users.get(row.user_id)
            if (
                user is None
                or user.status is not UserStatus.ACTIVE
                or Role.STUDENT not in user.roles
            ):
                continue
            ref = await self._membership.student(row.user_id)
            out.append(
                DiscoverableStudent(
                    user_id=row.user_id,
                    full_name=f"{user.last_name} {user.first_name}".strip(),
                    group_name=ref.group_name if ref else None,
                    interests=row.interests,
                    certificates=tuple(
                        c.name("en") for c in certs.get(row.user_id, [])
                    ),
                )
            )
        return out
