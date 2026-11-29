"""Librarian book tools: each calls the route's use case with the caller as actor."""

import base64
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.modules.library.domain.catalogue_books import BookData
from app.modules.library.domain.enums import ItemLanguage, ItemType
from app.shared.actor import Role
from app.shared.ids import new_id
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, text_of

SCOPES = SCOPES_BY_SERVER["librarian"]
BOOK_ID = new_id()
FILE_ID = new_id()


class Recorder:
    """A use case that records its calls and returns a fixed result."""

    def __init__(self, result: Any = None) -> None:
        self.result = result
        self.calls: list[tuple[Any, ...]] = []
        self.kwargs: list[dict[str, Any]] = []

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(args)
        self.kwargs.append(kwargs)
        return self.result

    request = execute


def _card() -> SimpleNamespace:
    return SimpleNamespace(
        id=BOOK_ID,
        slug="physics-1",
        type="textbook",
        title="Physics",
        author_label="A. Author",
        language="en",
        year_published=2020,
        page_count=10,
        has_text=True,
    )


def _file_view() -> SimpleNamespace:
    return SimpleNamespace(
        id=FILE_ID,
        format="pdf",
        is_primary=True,
        pages=10,
        byte_size=100,
        readable=True,
        text_status="pending",
    )


def _detail(status: str = "draft") -> SimpleNamespace:
    return SimpleNamespace(
        card=_card(),
        status=status,
        status_reason=None,
        status_note=None,
        visibility="lyceum",
        subtitle=None,
        description="About physics",
        publisher=None,
        isbn=None,
        tags=["optics"],
        files=[_file_view()],
    )


def _library() -> SimpleNamespace:
    row = SimpleNamespace(
        card=_card(),
        status="draft",
        visibility="lyceum",
        rights="official",
        text_status="pending",
        updated_at=datetime(2026, 11, 1, tzinfo=UTC),
    )
    data = BookData(title="Physics", language=ItemLanguage.EN, type=ItemType.TEXTBOOK)
    render = SimpleNamespace(
        item_id=BOOK_ID,
        file_id=FILE_ID,
        page=2,
        page_count=10,
        width=512,
        height=700,
        content_type="image/png",
        url="https://files.example/p2.png",
        byte_size=1234,
    )
    catalogue = SimpleNamespace(
        list_books=Recorder(SimpleNamespace(items=[row], next_cursor="c2")),
        get_book_draft=Recorder(
            SimpleNamespace(
                item=_detail(),
                data=data,
                checklist=[SimpleNamespace(key="file", ok=False)],
            )
        ),
        create_book=Recorder(_detail()),
        update_book=Recorder(_detail()),
        attach_book_file=Recorder(_file_view()),
        publish_book=Recorder(_detail("published")),
        unpublish_book=Recorder(_detail("draft")),
        takedown_book=Recorder(_detail("rejected")),
        import_books=Recorder(
            SimpleNamespace(
                created=2, errors=[SimpleNamespace(row=3, message="bad year")]
            )
        ),
        backfill_covers=Recorder(),
        backfill_item_pages=Recorder(),
        render_page=Recorder(render),
    )
    return SimpleNamespace(catalogue=catalogue)


FORM = {
    "title": "Physics",
    "authors": ["A. Author"],
    "language": "en",
    "type": "textbook",
    "years_of_study": [9],
    "subjects": [],
    "topics": [],
    "visibility": "lyceum",
    "download_allowed": False,
}


async def test_reads_use_the_actor_and_filters(world: World) -> None:
    world.library = _library()
    cat = world.library.catalogue
    token, user = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    async with world.session("librarian", token) as s:
        listed = data_of(
            await call(s, "list_books", query="phys", status="draft", limit=5)
        )
        draft = data_of(await call(s, "get_book_draft", book_id=str(BOOK_ID)))
        page = data_of(
            await call(s, "render_book_page", book_id=str(BOOK_ID), page=2, width=512)
        )

    assert listed["books"][0]["id"] == str(BOOK_ID)
    assert listed["next_cursor"] == "c2"
    assert cat.list_books.kwargs[0]["q"] == "phys"
    assert str(cat.list_books.kwargs[0]["status"]) == "draft"
    assert cat.list_books.calls[0][0].user_id == user.user_id
    assert draft["input"]["title"] == "Physics"
    assert draft["checklist"] == [{"key": "file", "ok": False}]
    assert page["url"] == "https://files.example/p2.png"
    assert cat.render_page.calls[0][1] == BOOK_ID
    assert cat.render_page.kwargs[0] == {"page": 2, "file_id": None, "width": 512}


async def test_book_changes_and_status(world: World) -> None:
    world.library = _library()
    cat = world.library.catalogue
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.ADMIN,))
    async with world.session("librarian", token) as s:
        created = data_of(await call(s, "create_book", book=FORM))
        updated = data_of(
            await call(s, "update_book", book_id=str(BOOK_ID), changes={"title": "New"})
        )
        published = data_of(await call(s, "publish_book", book_id=str(BOOK_ID)))
        await call(s, "unpublish_book", book_id=str(BOOK_ID), reason="typo")
        await call(s, "takedown_book", book_id=str(BOOK_ID), reason="rights")
        missing = await call(s, "takedown_book", book_id=str(BOOK_ID))

    assert created["status"] == "draft"
    assert created["links"]["open"].endswith(str(BOOK_ID))
    assert updated["title"] == "Physics"
    assert cat.update_book.calls[0][2] == {"title": "New"}
    assert published["status"] == "published"
    assert cat.unpublish_book.kwargs[0]["reason"] == "typo"
    assert cat.takedown_book.kwargs[0]["reason"] == "rights"
    assert missing.isError
    assert len(cat.takedown_book.calls) == 1


async def test_attach_file_by_id_and_base64(world: World) -> None:
    world.library = _library()
    cat = world.library.catalogue
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    content = base64.b64encode(b"%PDF-1.4 x").decode()
    async with world.session("librarian", token) as s:
        by_id = data_of(
            await call(
                s,
                "attach_book_file",
                book_id=str(BOOK_ID),
                format="pdf",
                file_id=str(FILE_ID),
            )
        )
        await call(
            s,
            "attach_book_file",
            book_id=str(BOOK_ID),
            format="pdf",
            name="b.pdf",
            content_base64=content,
        )
        both = await call(
            s,
            "attach_book_file",
            book_id=str(BOOK_ID),
            format="pdf",
            file_id=str(FILE_ID),
            content_base64=content,
        )

    assert by_id["file_id"] == str(FILE_ID)
    assert cat.attach_book_file.kwargs[0]["file_id"] == FILE_ID
    stored_id, data = world.files.uploads[0]
    assert data == b"%PDF-1.4 x"
    assert cat.attach_book_file.kwargs[1]["file_id"] == stored_id
    assert both.isError
    assert len(cat.attach_book_file.calls) == 2


async def test_import_and_backfills(world: World) -> None:
    world.library = _library()
    cat = world.library.catalogue
    token, _ = world.connector_token("librarian", *SCOPES, roles=(Role.LIBRARIAN,))
    csv = base64.b64encode(b"title\nPhysics\n").decode()
    async with world.session("librarian", token) as s:
        result = data_of(
            await call(s, "import_books", name="b.csv", content_base64=csv)
        )
        covers = data_of(await call(s, "backfill_covers"))
        pages = data_of(await call(s, "backfill_pages"))

    assert result == {"created": 2, "errors": [{"row": 3, "message": "bad year"}]}
    assert covers == pages == {"started": True}
    assert len(cat.backfill_covers.calls) == len(cat.backfill_item_pages.calls) == 1
    assert cat.import_books.calls[0][1] == world.files.uploads[0][0]


async def test_a_read_only_scope_cannot_write(world: World) -> None:
    world.library = _library()
    token, _ = world.connector_token(
        "librarian", "catalogue:read", roles=(Role.LIBRARIAN,)
    )
    async with world.session("librarian", token) as s:
        denied = await call(s, "publish_book", book_id=str(BOOK_ID))
        assert denied.isError, text_of(denied)

    assert world.library.catalogue.publish_book.calls == []
