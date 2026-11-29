"""The librarian server: librarians and administrators only."""

from app.interfaces.mcp.constants import ALLOWED_ROLES_BY_SERVER, SCOPES_BY_SERVER
from app.shared.actor import Role
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, tool_names
from tests.mcp.library.fakes import fake_library

import pytest

SCOPES = SCOPES_BY_SERVER["librarian"]


def test_only_librarians_and_admins_may_connect() -> None:
    assert ALLOWED_ROLES_BY_SERVER["librarian"] == {Role.LIBRARIAN, Role.ADMIN}


@pytest.mark.parametrize("role", [Role.LIBRARIAN, Role.ADMIN])
async def test_overview_lists_every_subject(world: World, role: Role) -> None:
    world.library = fake_library()
    token, _ = world.connector_token("librarian", *SCOPES, roles=(role,))

    async with world.session("librarian", token) as session:
        assert "get_library_overview" in await tool_names(session)
        data = data_of(await call(session, "get_library_overview"))

    assert data["subjects"][0]["item_count"] == 3
    assert world.library.catalogue.list_subjects.calls[0]["include_empty"] is True


async def test_a_student_token_is_rejected_at_connect(world: World) -> None:
    world.library = fake_library()
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.STUDENT,))

    with pytest.raises(BaseExceptionGroup, match="unhandled errors"):
        async with world.session("librarian", token) as session:
            await call(session, "get_library_overview")

    assert world.library.catalogue.list_subjects.calls == []
