"""SQL store of the platform settings (one short transaction per call)."""

from typing import Any
from uuid import UUID

from app.modules.admin.infrastructure.orm.platform_setting import PlatformSetting

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql import func


class SqlPlatformSettingsWriter:
    """Implements PlatformSettingsWriter on the session of a unit of work."""

    def __init__(self, session: AsyncSession) -> None:
        """Keep the session."""
        self.session = session

    async def write(self, values: dict[str, Any], *, updated_by: UUID) -> None:
        """Upsert the given keys without committing."""
        if not values:
            return
        statement = insert(PlatformSetting).values(
            [
                {"key": key, "value": value, "updated_by": updated_by}
                for key, value in values.items()
            ]
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=[PlatformSetting.key],
                set_={
                    "value": statement.excluded.value,
                    "updated_by": statement.excluded.updated_by,
                    "updated_at": func.now(),
                },
            )
        )

    async def delete(self, keys: list[str]) -> None:
        """Delete the given keys without committing."""
        await self.session.execute(
            delete(PlatformSetting).where(PlatformSetting.key.in_(keys))
        )


class SqlPlatformSettingsStore:
    """Implements PlatformSettingsStore over the sessionmaker."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Keep the sessionmaker."""
        self.sessionmaker = sessionmaker

    async def read_all(self) -> dict[str, Any]:
        """Return every stored key with its value."""
        async with self.sessionmaker() as session:
            rows = await session.execute(
                select(PlatformSetting.key, PlatformSetting.value)
            )
            return {row[0]: row[1] for row in rows.all()}
