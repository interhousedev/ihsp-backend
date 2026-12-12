"""Embed origins and the lyceum logo record who changed them."""

from app.modules.admin.application.embed_origins import EmbedOriginsService
from app.modules.admin.application.lyceum_logo import LyceumLogoService
from app.shared.actor import Actor, Role
from app.shared.ids import new_id
from tests.admin.fakes import AdminWorld
from tests.fakes.files.storage import InMemoryStorage

ADMIN = Actor(user_id=new_id(), roles=frozenset({Role.ADMIN}))
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


async def test_embed_origins_audit_lists_added_and_removed() -> None:
    """The second replace reports the difference to the first."""
    world = AdminWorld()
    service = EmbedOriginsService(world.settings, world.uow)

    none: frozenset[str] = frozenset()
    await service.replace(ADMIN, [("a.example.com", ""), ("b.example.com", "")], none)
    await service.replace(ADMIN, [("b.example.com", ""), ("c.example.com", "")], none)
    await service.replace(ADMIN, [("b.example.com", "x"), ("c.example.com", "")], none)

    first, second = world.audits
    assert first.type == "admin.embed_origins_changed"
    assert first.metadata == {
        "added": ["https://a.example.com", "https://b.example.com"],
        "removed": [],
    }
    assert second.metadata == {
        "added": ["https://c.example.com"],
        "removed": ["https://a.example.com"],
    }
    assert second.actor_id == ADMIN.user_id


async def test_logo_upload_and_clear_are_audited() -> None:
    """Upload names the new hash; clear names the removed one."""
    world = AdminWorld()
    service = LyceumLogoService(world.settings, world.uow, InMemoryStorage())

    logo = await service.upload(ADMIN, PNG)
    await service.clear(ADMIN)

    uploaded, cleared = world.audits
    assert uploaded.type == "admin.lyceum_logo_uploaded"
    assert uploaded.metadata == {
        "sha256": logo.sha256,
        "content_type": "image/png",
        "previous_sha256": None,
    }
    assert cleared.type == "admin.lyceum_logo_cleared"
    assert cleared.metadata == {"previous_sha256": logo.sha256}
    assert cleared.actor_id == ADMIN.user_id
