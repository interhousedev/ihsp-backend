"""Semantic index on real Postgres (pgvector) and page rendering through the module."""

import hashlib
import io
from collections.abc import Awaitable, Callable, Sequence
from typing import cast

from app.modules.library.application.search.semantic_search import (
    SemanticSearchLibrary,
)
from app.modules.library.domain.entities import Item, ItemFile
from app.modules.library.domain.enums import ItemStatus, Visibility
from app.modules.library.domain.semantic import Chunk
from app.modules.library.infrastructure.repositories.semantic_index import (
    SqlSemanticIndex,
)
from app.modules.library.ports.unit_of_work import UowFactory
from app.modules.library.wiring import LibraryServices
from app.shared.actor import Actor
from app.shared.contracts.embeddings import EmbeddingIndex, QueryVector
from app.shared.db.embeddings import EMBEDDING_DIMS
from app.shared.db.embeddings import Embedding as EmbeddingRow
from tests.factories.library import make_book
from tests.fakes.library.files import FakeFilesApi

from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

MODEL = "test-sem-render-model"
PNG_MAGIC = b"\x89PNG"


def axis(index: int, mix: float = 0.0) -> list[float]:
    """A vector along axis `index`, tilted towards axis 0 by `mix`."""
    values = [0.0] * EMBEDDING_DIMS
    values[index] = 1.0
    values[0] += mix
    return values


def digest(text: str) -> str:
    """sha256 of a test text."""
    return hashlib.sha256(f"sem-render-test:{text}".encode()).hexdigest()


class QueryOnly:
    """An embedding index that answers every question with one vector."""

    model = MODEL

    def __init__(self, values: Sequence[float]) -> None:
        self.values = values

    async def embed_query(self, text: str) -> QueryVector | None:
        return QueryVector(MODEL, self.values)


async def index_item(
    session_maker: async_sessionmaker[AsyncSession],
    repo: SqlSemanticIndex,
    item: Item,
    text: str,
    vector: list[float],
) -> None:
    """Store the vector of `text` and a metadata chunk plus a page chunk of the item."""
    async with session_maker() as session, session.begin():
        for body, vec in ((f"{text} meta", vector), (f"{text} page", vector)):
            await session.merge(
                EmbeddingRow(
                    content_hash=digest(body),
                    model=MODEL,
                    dims=EMBEDDING_DIMS,
                    embedding=vec,
                )
            )
    await repo.replace(
        item.id,
        [
            Chunk(0, None, f"{text} meta", digest(f"{text} meta")),
            Chunk(1, 1, f"{text} page", digest(f"{text} page")),
        ],
    )


async def test_semantic_search_ranks_and_hides_unlisted_items(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    uow_factory: UowFactory,
    store_item: Callable[[Item], Awaitable[Item]],
    student: Actor,
    library: LibraryServices,
) -> None:
    """Nearest chunks come first; held and hidden items never reach the student."""
    near = await store_item(make_book(title="SEMTEST near"))
    far = await store_item(make_book(title="SEMTEST far"))
    held = await store_item(make_book(title="SEMTEST held", status=ItemStatus.HELD))
    hidden = await store_item(
        make_book(title="SEMTEST hidden", visibility=Visibility.HIDDEN)
    )
    repo = SqlSemanticIndex(sessionmaker_in_tx)
    await index_item(sessionmaker_in_tx, repo, held, "held", axis(0, 0.0))
    await index_item(sessionmaker_in_tx, repo, hidden, "hidden", axis(0, 0.0))
    await index_item(sessionmaker_in_tx, repo, near, "near", axis(1, 1.0))
    await index_item(sessionmaker_in_tx, repo, far, "far", axis(5, 0.0))

    raw = await repo.search(QueryVector(MODEL, axis(0)), limit=20)
    assert {h.item_id for h in raw} == {near.id, far.id, held.id, hidden.id}
    assert raw[0].item_id in {held.id, hidden.id}  # the repository does not filter
    assert [h.score for h in raw] == sorted((h.score for h in raw), reverse=True)
    assert await repo.search(QueryVector("other-model", axis(0)), limit=5) == []
    assert await repo.search(QueryVector(MODEL, [1.0, 2.0]), limit=5) == []
    meta = await repo.search(QueryVector(MODEL, axis(0)), limit=20, metadata_only=True)
    assert meta and all(h.page is None for h in meta)
    own = await repo.search(QueryVector(MODEL, axis(0)), limit=20, item_id=far.id)
    assert {h.item_id for h in own} == {far.id}

    search = SemanticSearchLibrary(
        uow_factory=uow_factory,
        repository=repo,
        embeddings=lambda: cast(EmbeddingIndex, QueryOnly(axis(0))),
        settings=library.core.settings,
    )
    views = await search.execute(student, "kinematics", limit=10)
    seen = {v.item_id for v in views}
    assert near.id in seen and far.id in seen
    assert held.id not in seen and hidden.id not in seen
    assert views[0].item_id == near.id and views[0].score > views[-1].score

    assert views[0].title == "SEMTEST near"


async def test_replace_swaps_chunks_and_stale_items_see_missing_vectors(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    store_item: Callable[[Item], Awaitable[Item]],
) -> None:
    """`replace` drops old chunks; an unembedded chunk marks the item stale."""
    item = await store_item(make_book(title="SEMTEST stale"))
    repo = SqlSemanticIndex(sessionmaker_in_tx)
    await repo.replace(item.id, [Chunk(0, None, "a", digest("stale-a"))])
    assert item.id in await repo.stale_items(MODEL, after=None, limit=10_000)

    await index_item(sessionmaker_in_tx, repo, item, "stale", axis(3))
    hits = await repo.search(QueryVector(MODEL, axis(3)), limit=10, item_id=item.id)
    assert [h.text for h in hits] == ["stale meta", "stale page"]
    assert item.id not in await repo.stale_items(MODEL, after=None, limit=10_000)


def make_pdf(pages: int) -> bytes:
    """A small PDF with `pages` blank pages."""
    out = io.BytesIO()
    first = Image.new("RGB", (200, 300), "white")
    rest = [Image.new("RGB", (200, 300), "white") for _ in range(pages - 1)]
    first.save(out, format="PDF", save_all=True, append_images=rest)
    return out.getvalue()


async def test_render_page_returns_png_url_and_second_call_hits_cache(
    library: LibraryServices,
    files_api: FakeFilesApi,
    store_item: Callable[[Item], Awaitable[Item]],
    student: Actor,
) -> None:
    """A page is rendered once; the repeat reuses the cached PNG file."""
    owner = student.user_id
    file_id = files_api.add_file(owner_id=owner, data=make_pdf(2), name="semtest.pdf")
    book = make_book(title="SEMTEST pdf", file_id=file_id)
    primary: ItemFile = book.files[0]
    primary.pages = 2
    primary.sha256 = None
    await store_item(book)

    render = library.catalogue.render_page
    first = await render.execute(student, book.id, page=1, width=300)
    stored_after_first = len(files_api.files)
    second = await render.execute(student, book.id, page=1, width=300)

    assert first.content_type == "image/png" and first.page_count == 2
    assert first.url.startswith("https://files.test/") and first.byte_size > 0
    assert first.width == 300
    png_id = next(f for f in files_api.files if f != file_id)
    assert files_api.files[png_id].data.startswith(PNG_MAGIC)
    assert len(files_api.files) == stored_after_first == 2  # no second render
    assert second.url == first.url and second.byte_size == first.byte_size
