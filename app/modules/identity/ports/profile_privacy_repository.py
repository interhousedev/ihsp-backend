"""Port: storage of a student's profile privacy."""

from typing import Protocol
from uuid import UUID

from app.shared.contracts.profile_privacy import ProfilePrivacy


class ProfilePrivacyRepository(Protocol):
    """Read and write the stored privacy of one user."""

    async def get(self, user_id: UUID) -> ProfilePrivacy | None:
        """Return the stored privacy or None."""
        ...

    async def save(self, privacy: ProfilePrivacy) -> None:
        """Insert or replace the user's row."""
        ...
