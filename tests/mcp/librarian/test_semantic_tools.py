"""Librarian semantic index tools: reindex the library or one book."""

from types import SimpleNamespace
from typing import Any

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.shared.actor import Role
from app.shared.ids import new_id
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of
from tests.mcp.library.fakes import fake_library

SCOPES = SCOPES_BY_SERVER["librarian"]
BOOK = new_id()


class FakeBackfill:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    async def request(self, actor: Any) -> None:
        self.requests.append(actor)


class FakeIndex:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def execute(self, item_id: Any) -> int:
        self.calls.append(item_id)
        return 7


async def test_reindex_tools(world: World) -> None:
    lib = fake_library()
    lib.search = SimpleNamespace(backfill=FakeBackfill(), index_item=FakeIndex())
    world.library = lib
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    async with world.session("librarian", token) as session:
        started = data_of(await call(session, "reindex_library"))
        one = data_of(await call(session, "reindex_book", item_id=str(BOOK)))
    assert started == {"started": True}
    assert one == {"item_id": str(BOOK), "chunks": 7}
    assert len(lib.search.backfill.requests) == 1
    assert lib.search.index_item.calls == [BOOK]
