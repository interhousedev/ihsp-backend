"""SQLAlchemy repository and directory of id.profile_privacy."""

from collections.abc import Sequence
from uuid import UUID

from app.modules.identity.infrastructure.orm.profile_privacy import ProfilePrivacyRow
from app.shared.contracts.profile_privacy import ProfilePrivacy

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def to_domain(row: ProfilePrivacyRow) -> ProfilePrivacy:
    """Map a stored row."""
    return ProfilePrivacy(
        user_id=row.user_id,
        show_photo=row.show_photo,
        show_certificates=row.show_certificates,
        show_courses=row.show_courses,
        show_badges=row.show_badges,
        discoverable=row.discoverable,
        interests=row.interests,
        confirmed_at=row.confirmed_at,
    )


class SqlProfilePrivacyRepository:
    """Profile privacy in short transactions of its own."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self._sessionmaker = sessionmaker

    async def get(self, user_id: UUID) -> ProfilePrivacy | None:
        """Return the stored privacy or None when the user never saved it."""
        async with self._sessionmaker() as session:
            row = await session.get(ProfilePrivacyRow, user_id)
            return to_domain(row) if row else None

    async def save(self, privacy: ProfilePrivacy) -> None:
        """Insert or replace the user's row."""
        values = {
            "show_photo": privacy.show_photo,
            "show_certificates": privacy.show_certificates,
            "show_courses": privacy.show_courses,
            "show_badges": privacy.show_badges,
            "discoverable": privacy.discoverable,
            "interests": privacy.interests,
            "confirmed_at": privacy.confirmed_at,
        }
        stmt = insert(ProfilePrivacyRow).values(user_id=privacy.user_id, **values)
        stmt = stmt.on_conflict_do_update(
            index_elements=["user_id"], set_={**values, "updated_at": func.now()}
        )
        async with self._sessionmaker.begin() as session:
            await session.execute(stmt)


class SqlProfilePrivacyDirectory:
    """The `ProfilePrivacyDirectory` contract for the other modules."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self._sessionmaker = sessionmaker

    async def for_users(self, user_ids: Sequence[UUID]) -> dict[UUID, ProfilePrivacy]:
        """Return the privacy of every requested user (defaults without a row)."""
        found: dict[UUID, ProfilePrivacy] = {
            user_id: ProfilePrivacy(user_id=user_id) for user_id in user_ids
        }
        if not found:
            return found
        async with self._sessionmaker() as session:
            rows = await session.scalars(
                select(ProfilePrivacyRow).where(ProfilePrivacyRow.user_id.in_(found))
            )
            for row in rows:
                found[row.user_id] = to_domain(row)
        return found

    async def discoverable(self) -> list[ProfilePrivacy]:
        """Return the stored rows of users who allow discovery."""
        async with self._sessionmaker() as session:
            rows = await session.scalars(
                select(ProfilePrivacyRow).where(
                    ProfilePrivacyRow.discoverable.is_(True)
                )
            )
            return [to_domain(row) for row in rows]
