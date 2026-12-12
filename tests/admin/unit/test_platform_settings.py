"""Platform settings: validation, defaults and the admin-only service."""

from typing import Any

from app.modules.admin.application.platform_settings import PlatformSettingsService
from app.modules.admin.domain.platform_settings import (
    PlatformSettings,
    PlatformSettingsInvalidError,
    apply_changes,
    from_stored,
)
from app.shared.actor import Actor, Role
from app.shared.base_error import ForbiddenError
from app.shared.ids import new_id
from tests.admin.fakes import AdminWorld, InMemoryPlatformSettings

import pytest


def _service() -> tuple[PlatformSettingsService, InMemoryPlatformSettings, AdminWorld]:
    world = AdminWorld()
    return PlatformSettingsService(world.settings, world.uow), world.settings, world


ADMIN = Actor(user_id=new_id(), roles=frozenset({Role.ADMIN}))
TEACHER = Actor(user_id=new_id(), roles=frozenset({Role.TEACHER}))


async def test_defaults_when_nothing_is_saved() -> None:
    """A fresh install reads the defaults."""
    service = _service()[0]

    assert await service.get(ADMIN) == PlatformSettings()
    assert PlatformSettings().change_password_on_login is False
    assert PlatformSettings().default_language == "ru"


async def test_update_saves_and_trims_and_keeps_the_rest() -> None:
    """Texts are trimmed; keys not given keep their value; the editor is recorded."""
    service, store, _ = _service()

    await service.update(ADMIN, {"school_name": "  IHSU  ", "default_language": "uz"})
    updated = await service.update(ADMIN, {"change_password_on_login": True})

    assert updated.school_name == "IHSU"
    assert updated.default_language == "uz"
    assert updated.change_password_on_login is True
    assert store.updated_by == ADMIN.user_id
    assert (await service.get(ADMIN)).support_contact == ""


@pytest.mark.parametrize(
    "changes",
    [
        {"school_name": "x" * 121},
        {"support_contact": "y" * 256},
        {"school_name": 5},
        {"change_password_on_login": "yes"},
        {"default_language": "de"},
        {"unknown_key": 1},
    ],
)
async def test_invalid_values_are_refused_and_nothing_is_saved(
    changes: dict[str, Any],
) -> None:
    """Wrong type, length, language or key: no write."""
    service, store, world = _service()

    with pytest.raises(PlatformSettingsInvalidError):
        await service.update(ADMIN, changes)

    assert store.rows == {}
    assert world.audits == []


async def test_only_administration_reads_or_writes() -> None:
    """A teacher gets 403 on both calls."""
    service = _service()[0]

    with pytest.raises(ForbiddenError):
        await service.get(TEACHER)
    with pytest.raises(ForbiddenError):
        await service.update(TEACHER, {"school_name": "x"})


def test_a_broken_stored_value_falls_back_to_the_default() -> None:
    """Hand-edited rows never break the page."""
    stored = {"default_language": "xx", "school_name": "IHSU", "gone": 1}

    assert from_stored(stored) == apply_changes(
        PlatformSettings(), {"school_name": "IHSU"}
    )


def test_honours_defaults_and_validation() -> None:
    """The honours rules default on, are stored as JSON and reject bad values."""
    base = PlatformSettings()
    assert base.honours.red_diploma_max_fours.max == 1
    assert base.honours.medal_certificate.serials == ("TM-A", "TMA")
    assert not base.honours.silver_controls_all_five.enabled
    full = base.honours.as_stored()
    full["red_diploma_max_fours"] = {"enabled": True, "max": 3}
    changed = apply_changes(
        base,
        {"honours": full},
    )
    assert changed.honours.red_diploma_max_fours.max == 3
    assert from_stored(changed.as_stored()) == changed
    for bad in (
        {"red_diploma_max_fours": {"enabled": True, "max": 21}},
        {"medal_certificate": {"enabled": True, "serials": []}},
    ):
        with pytest.raises(PlatformSettingsInvalidError):
            apply_changes(base, {"honours": {**full, **bad}})


async def test_update_audits_only_the_changed_keys_with_old_and_new() -> None:
    """An unchanged value is not listed; no change at all writes no event."""
    service, _, world = _service()
    await service.update(ADMIN, {"school_name": "IHSU", "default_language": "ru"})
    world.audits.clear()

    await service.update(ADMIN, {"school_name": "New", "default_language": "ru"})
    await service.update(ADMIN, {"school_name": "New"})

    (event,) = world.audits
    assert event.type == "admin.platform_settings_changed"
    assert event.actor_id == ADMIN.user_id
    assert event.metadata == {"changes": {"school_name": {"old": "IHSU", "new": "New"}}}
