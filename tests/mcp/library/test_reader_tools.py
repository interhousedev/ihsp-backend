"""Library reader tools: search, read, render, shelf and progress over MCP."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.modules.library.application.catalogue.render_page import PageRenderView
from app.modules.library.application.views import ItemCardView
from app.modules.library.domain.enums import ItemKind, ItemType, ShelfState
from app.shared.ids import new_id
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of
from tests.mcp.library.fakes import fake_library

SCOPES = SCOPES_BY_SERVER["library"]
ITEM = new_id()
FILE = new_id()


def card() -> ItemCardView:
    return ItemCardView(
        id=ITEM,
        slug="physics",
        kind=ItemKind.BOOK,
        type=ItemType.TEXTBOOK,
        title="Physics 9",
        author_label="A. Author",
        language="en",
        year_published=2020,
        cover_url=None,
        description_excerpt=None,
        subjects=(),
        years_of_study=(9,),
        has_text=True,
        page_count=100,
        shelf_state=None,
        progress_percent=None,
        tag_source="book",
        tag_label="Book",
        snippet="force and motion",
        snippet_page=12,
    )


class Recorder:
    """An async `execute` that returns a fixed value and records its calls."""

    def __init__(self, result: Any = None) -> None:
        self.result = result
        self.calls: list[tuple[Any, dict[str, Any]]] = []

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        return self.result


def library() -> SimpleNamespace:
    lib = fake_library()
    lib.catalogue.list_items = Recorder(
        SimpleNamespace(items=[card()], next_cursor="n")
    )
    lib.catalogue.get_item_text = Recorder(
        [SimpleNamespace(page=p, text="x" * 30_000) for p in (1, 2, 3)]
    )
    lib.catalogue.render_page = Recorder(
        PageRenderView(ITEM, FILE, 4, 100, 1024, 1448, "image/png", "https://u/p", 9)
    )
    lib.catalogue.search_item_text = Recorder(
        SimpleNamespace(
            query="force",
            truncated=False,
            hits=[
                SimpleNamespace(
                    page=7,
                    snippet=SimpleNamespace(pre="a ", match="force", post=" b"),
                )
            ],
        )
    )
    lib.core = SimpleNamespace(
        identity=SimpleNamespace(get_user=Recorder(None).execute)
    )
    lib.reader = SimpleNamespace(
        put_shelf_entry=Recorder(
            SimpleNamespace(state=ShelfState.WANT, updated_at=datetime.now(UTC))
        ),
        save_progress=Recorder(None),
    )
    return lib


async def test_search_books_returns_cards_with_links(world: World) -> None:
    world.library = library()
    token, _ = world.connector_token("library", *SCOPES)
    async with world.session("library", token) as session:
        data = data_of(
            await call(session, "search_books", query="force", year_of_study=9)
        )
    item = data["items"][0]
    assert item["id"] == str(ITEM) and item["snippet_page"] == 12
    assert "open" in item["links"] and data["next_cursor"] == "n"
    ((args, _),) = world.library.catalogue.list_items.calls
    assert args[1].q == "force" and args[1].year_of_study == 9


async def test_read_pages_clips_and_hints_continuation(world: World) -> None:
    world.library = library()
    token, _ = world.connector_token("library", *SCOPES)
    async with world.session("library", token) as session:
        data = data_of(await call(session, "read_pages", book_id=str(ITEM), page_to=3))
    assert [p["page"] for p in data["pages"]] == [1, 2]
    assert sum(len(p["text"]) for p in data["pages"]) == 40_000
    assert data["continue_from_page"] == 2


async def test_search_in_book_and_render_page(world: World) -> None:
    world.library = library()
    token, _ = world.connector_token("library", *SCOPES)
    async with world.session("library", token) as session:
        hits = data_of(
            await call(session, "search_in_book", book_id=str(ITEM), query="force")
        )
        page = data_of(await call(session, "render_page", book_id=str(ITEM), page=4))
    assert hits["hits"][0] == {"page": 7, "snippet": "a force b", "match": "force"}
    assert page["url"] == "https://u/p" and page["height"] == 1448
    ((_, kwargs),) = world.library.catalogue.render_page.calls
    assert kwargs == {"page": 4, "file_id": None, "width": 1024}


async def test_shelf_and_progress_writes_use_the_caller(world: World) -> None:
    world.library = library()
    token, _ = world.connector_token("library", *SCOPES)
    async with world.session("library", token) as session:
        shelf = data_of(
            await call(session, "put_shelf_entry", book_id=str(ITEM), state="want")
        )
        saved = data_of(
            await call(
                session,
                "save_progress",
                book_id=str(ITEM),
                file_id=str(FILE),
                percent=12.5,
                page=12,
            )
        )
    assert shelf["state"] == "want" and saved["saved"] is True
    ((args, kwargs),) = world.library.reader.save_progress.calls
    assert kwargs["locator"] == {"page": 12} and isinstance(args[1], UUID)
