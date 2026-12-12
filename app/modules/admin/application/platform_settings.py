"""Read and change the runtime platform settings (admin only)."""

from collections.abc import Callable
from typing import Any, Final

from app.modules.admin.domain.platform_settings import (
    PlatformSettings,
    apply_changes,
    from_stored,
)
from app.modules.admin.ports.platform_settings_store import PlatformSettingsStore
from app.modules.admin.ports.unit_of_work import AdminUnitOfWork
from app.shared.actor import Actor, Role
from app.shared.notifications import AuditDraft

AUDIT_SETTINGS_CHANGED: Final = "admin.platform_settings_changed"


class PlatformSettingsService:
    """School info and safe defaults kept in the database."""

    def __init__(
        self,
        store: PlatformSettingsStore,
        uow_factory: Callable[[], AdminUnitOfWork],
    ) -> None:
        """Keep the store (reads) and the unit-of-work factory (writes, audit)."""
        self.store = store
        self.uow_factory = uow_factory

    async def get(self, actor: Actor) -> PlatformSettings:
        """Return the settings; keys never saved have their defaults."""
        actor.require(Role.ADMIN)
        return await self.current()

    async def current(self) -> PlatformSettings:
        """Return the settings without an actor check (for other modules)."""
        return from_stored(await self.store.read_all())

    async def update(self, actor: Actor, changes: dict[str, Any]) -> PlatformSettings:
        """Validate and save the given keys; the rest keep their values."""
        actor.require(Role.ADMIN)
        previous = await self.current()
        updated = apply_changes(previous, changes)
        old, stored = previous.as_stored(), updated.as_stored()
        values = {key: stored[key] for key in changes}
        async with self.uow_factory() as uow:
            await uow.platform_settings.write(values, updated_by=actor.user_id)
            diff = {
                key: {"old": old[key], "new": new}
                for key, new in values.items()
                if old[key] != new
            }
            if diff:
                uow.audit(
                    AuditDraft(
                        type=AUDIT_SETTINGS_CHANGED,
                        actor_id=actor.user_id,
                        metadata={"changes": diff},
                    )
                )
            await uow.commit()
        return updated
