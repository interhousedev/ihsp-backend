"""The extra origins LMS lessons may frame, kept in ``admin.platform_settings``.

The built-in embed providers (``lms.domain.embed_providers``) are always approved.
Teachers, course creators and administrators add further sites here without a
deploy; the LMS player frames an ``<iframe>`` or an HTML embed block only when its
origin is built in or listed here, and shows a link otherwise.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

from app.modules.admin.ports.platform_settings_store import PlatformSettingsStore
from app.modules.admin.ports.unit_of_work import AdminUnitOfWork
from app.modules.lms.domain.embed_providers import (
    PROVIDERS,
    EmbedUrlError,
    approved_frame_origins,
    normalize_custom_origin,
)
from app.shared.actor import Actor, Role
from app.shared.base_error import ValidationFailedError
from app.shared.notifications import AuditDraft

SETTING_KEY: Final = "lms_embed_origins"
AUDIT_EMBED_ORIGINS_CHANGED: Final = "admin.embed_origins_changed"
MAX_ORIGINS: Final = 50
LABEL_MAX_LENGTH: Final = 80
EDITOR_ROLES: Final = (Role.ADMIN, Role.LMS_ADMIN, Role.SU)


class EmbedOriginInvalidError(ValidationFailedError):
    """An origin is not an https site, or is one of the platform's own apps."""

    code = "lms/embed-origin-invalid"
    message_key = "lms-embed-origin-invalid"


@dataclass(frozen=True, slots=True)
class EmbedOrigin:
    """One approved site: ``https://host`` and a label for the authors."""

    origin: str
    label: str
    builtin: bool = False


def _stored(value: Any) -> tuple[EmbedOrigin, ...]:
    """Parse the stored list; broken entries are skipped."""
    items: list[EmbedOrigin] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        try:
            origin = normalize_custom_origin(str(entry.get("origin", "")))
        except EmbedUrlError:
            continue
        items.append(EmbedOrigin(origin, str(entry.get("label", ""))[:80]))
    return tuple(items)


class EmbedOriginsService:
    """Read and replace the runtime list of approved frame origins."""

    def __init__(
        self,
        store: PlatformSettingsStore,
        uow_factory: Callable[[], AdminUnitOfWork],
    ) -> None:
        """Keep the settings store (reads) and the unit-of-work factory."""
        self.store = store
        self.uow_factory = uow_factory

    async def custom(self) -> tuple[EmbedOrigin, ...]:
        """Return the origins added at runtime (no actor check: not secret)."""
        return _stored((await self.store.read_all()).get(SETTING_KEY))

    async def all(self) -> tuple[EmbedOrigin, ...]:
        """Return the built-in origins followed by the added ones."""
        labels = {p.frame_origin: p.label for p in PROVIDERS}
        builtin = tuple(
            EmbedOrigin(origin, labels.get(origin, ""), builtin=True)
            for origin in approved_frame_origins()
        )
        return builtin + await self.custom()

    async def replace(
        self,
        actor: Actor,
        items: list[tuple[str, str]],
        own_origins: frozenset[str],
    ) -> tuple[EmbedOrigin, ...]:
        """Validate and save the added origins (``(origin, label)`` pairs).

        Raises `EmbedOriginInvalidError` (params: ``origin``) for a value that is
        not an https host or is one of ``own_origins`` (framing the platform with
        scripts and its own origin would lift the sandbox).
        """
        actor.require(*EDITOR_ROLES)
        builtin = set(approved_frame_origins())
        seen: dict[str, EmbedOrigin] = {}
        for raw, label in items[:MAX_ORIGINS]:
            try:
                origin = normalize_custom_origin(raw)
            except EmbedUrlError as exc:
                raise EmbedOriginInvalidError(params={"origin": raw}) from exc
            if origin in own_origins:
                raise EmbedOriginInvalidError(params={"origin": raw})
            if origin in builtin or origin in seen:
                continue
            seen[origin] = EmbedOrigin(origin, label.strip()[:LABEL_MAX_LENGTH])
        stored = [{"origin": o.origin, "label": o.label} for o in seen.values()]
        before = {o.origin for o in await self.custom()}
        async with self.uow_factory() as uow:
            await uow.platform_settings.write(
                {SETTING_KEY: stored}, updated_by=actor.user_id
            )
            added, removed = sorted(seen.keys() - before), sorted(before - seen.keys())
            if added or removed:
                uow.audit(
                    AuditDraft(
                        type=AUDIT_EMBED_ORIGINS_CHANGED,
                        actor_id=actor.user_id,
                        metadata={"added": added, "removed": removed},
                    )
                )
            await uow.commit()
        return tuple(seen.values())
