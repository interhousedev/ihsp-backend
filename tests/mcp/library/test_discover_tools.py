"""Library discovery tools: semantic search and book suggestions over MCP."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.modules.library.application.search.semantic_search import SemanticHitView
from app.modules.library.application.search.suggest_books import SuggestionView
from app.modules.library.application.views import ItemCardView
from app.modules.library.domain.enums import FileFormat, ItemKind, ItemType
from app.shared.ids import new_id
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of
from tests.mcp.library.fakes import fake_library

SCOPES = SCOPES_BY_SERVER["library"]
ITEM = new_id()
FILE = new_id()


class Recorder:
    """An async `execute` that returns a fixed value and records its calls."""

    def __init__(self, result: Any = None) -> None:
        self.result = result
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        return self.result


def _card() -> ItemCardView:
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
    )


def _library() -> SimpleNamespace:
    lib = fake_library()
    detail = SimpleNamespace(
        description="Mechanics",
        files=[
            SimpleNamespace(
                id=FILE,
                format=FileFormat.PDF,
                is_primary=True,
                pages=100,
                byte_size=2048,
                readable=True,
            )
        ],
    )
    url = SimpleNamespace(
        url="https://files.example/x",
        expires_at=datetime(2030, 1, 1, tzinfo=UTC),
    )
    lib.catalogue.get_item = Recorder(detail)
    lib.catalogue.get_file_url = Recorder(url)
    lib.search = SimpleNamespace(
        semantic=Recorder(
            [SemanticHitView(ITEM, "Physics 9", 12, "force and motion", 0.8)]
        ),
        suggest=Recorder([SuggestionView(_card(), "similar", 0.7)]),
    )
    return lib


async def test_semantic_search_in_one_book(world: World) -> None:
    world.library = _library()
    token, _ = world.connector_token("library", *SCOPES)
    async with world.session("library", token) as session:
        data = data_of(
            await call(
                session, "semantic_search", query="force", limit=5, item_id=str(ITEM)
            )
        )
    hit = data["hits"][0]
    assert hit["item_id"] == str(ITEM) and hit["page"] == 12
    assert "open" in hit["links"] and "hits[].snippet" in data["untrusted_fields"]
    ((args, kwargs),) = world.library.search.semantic.calls
    assert args[1] == "force" and kwargs == {"limit": 5, "item_id": ITEM}


async def test_suggest_books_names_then_full(world: World) -> None:
    world.library = _library()
    token, _ = world.connector_token("library", *SCOPES)
    async with world.session("library", token) as session:
        names = data_of(await call(session, "suggest_books", item_id=str(ITEM)))
        assert not world.library.catalogue.get_item.calls
        full = data_of(
            await call(session, "suggest_books", query="force", detail="full")
        )
    assert names["items"] == [
        {
            "id": str(ITEM),
            "title": "Physics 9",
            "authors": "A. Author",
            "reason": "similar",
        }
    ]
    row = full["items"][0]
    assert row["description"] == "Mechanics" and "open" in row["links"]
    assert row["files"] == [
        {"id": str(FILE), "type": "pdf", "size": 2048, "page_count": 100}
    ]
    assert row["file_link"]["url"] == "https://files.example/x"
    ((_, kwargs),) = world.library.catalogue.get_file_url.calls
    assert kwargs == {"inline": True}
