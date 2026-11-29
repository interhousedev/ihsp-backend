"""The library server: every signed-in role connects and reads the overview."""

from app.interfaces.mcp.constants import ALLOWED_ROLES_BY_SERVER, SCOPES_BY_SERVER
from app.shared.actor import Role
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, tool_names
from tests.mcp.library.fakes import fake_library

import pytest

SCOPES = SCOPES_BY_SERVER["library"]


def test_every_role_may_connect() -> None:
    assert ALLOWED_ROLES_BY_SERVER["library"] == frozenset(Role)


@pytest.mark.parametrize("role", [Role.STUDENT, Role.TEACHER, Role.LIBRARIAN])
async def test_overview_lists_visible_subjects(world: World, role: Role) -> None:
    world.library = fake_library()
    token, _ = world.connector_token("library", *SCOPES, roles=(role,))

    async with world.session("library", token) as session:
        assert "get_library_overview" in await tool_names(session)
        data = data_of(await call(session, "get_library_overview"))

    assert data["subjects"][0]["name"] == "Physics"
    assert world.library.catalogue.list_subjects.calls[0]["include_empty"] is False
