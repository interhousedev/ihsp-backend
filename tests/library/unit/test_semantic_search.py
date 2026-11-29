"""Search by meaning, indexing and backfill, over in-memory fakes."""

from collections.abc import Callable
from typing import Any, cast

from app.modules.library.application.search.index_item import (
    BACKFILL_TASK,
    INDEX_TASK,
    BackfillSemanticIndex,
    IndexItemSemantics,
)
from app.modules.library.application.search.semantic_search import (
    SemanticSearchLibrary,
)
from app.modules.library.domain.enums import ItemStatus
from app.modules.library.domain.semantic import ChunkHit
from app.settings import LibrarySettings
from app.shared.actor import Actor, Role
from app.shared.base_error import ForbiddenError, ValidationFailedError
from app.shared.ids import new_id
from tests.factories.library import make_book
from tests.fakes.library.semantic import (
    FakeEmbeddingIndex,
    FakeLibraryUow,
    FakeSemanticIndexRepository,
    FakeSubjectNames,
)
from tests.fakes.tasks import FakeTaskKicker

import pytest

PAGE = "Newton's laws describe how a body moves under a force. " * 3


@pytest.fixture
def uow() -> FakeLibraryUow:
    """The in-memory unit of work."""
    return FakeLibraryUow()


@pytest.fixture
def repo() -> FakeSemanticIndexRepository:
    """The in-memory index."""
    return FakeSemanticIndexRepository()


@pytest.fixture
def index() -> FakeEmbeddingIndex:
    """The embedding index."""
    return FakeEmbeddingIndex()


@pytest.fixture
def student(make_actor: Callable[..., Actor]) -> Actor:
    """A student."""
    return make_actor(Role.STUDENT)


def make_search(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex | None,
) -> SemanticSearchLibrary:
    """The use case on the fakes; `index` None means vectors are off."""
    return SemanticSearchLibrary(
        uow_factory=cast(Any, uow.factory),
        repository=repo,
        embeddings=lambda: index,
        settings=LibrarySettings(),
    )


def hit(item_id: Any, page: int | None, score: float = 0.9) -> ChunkHit:
    """A chunk hit."""
    return ChunkHit(item_id, page, PAGE, score)


async def test_hidden_item_and_restricted_pages_are_dropped(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
    student: Actor,
) -> None:
    """A held item never shows; one without readable files shows by metadata only."""
    open_book = uow.add(make_book(title="Open"))
    held = uow.add(make_book(title="Held", status=ItemStatus.HELD))
    no_files = uow.add(make_book(title="No files", files=[]))
    repo.hits = [
        hit(held.id, None),
        hit(no_files.id, 5),
        hit(no_files.id, None),
        hit(open_book.id, 2),
    ]

    views = await make_search(uow, repo, index).execute(student, "force")

    assert [(v.item_id, v.page) for v in views] == [
        (no_files.id, None),
        (open_book.id, 2),
    ]
    assert views[1].title == "Open"


async def test_at_most_three_hits_per_item(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
    student: Actor,
) -> None:
    """The fourth chunk of one item is skipped, other items fill the page."""
    first = uow.add(make_book(title="First"))
    second = uow.add(make_book(title="Second"))
    repo.hits = [hit(first.id, p) for p in (1, 2, 3, 4)] + [hit(second.id, 1)]

    views = await make_search(uow, repo, index).execute(student, "force")

    assert [v.item_id for v in views] == [first.id] * 3 + [second.id]


async def test_limit_is_clamped_and_overfetched(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
    student: Actor,
) -> None:
    """The repository is asked for more than `limit`; the result obeys `limit`."""
    book = uow.add(make_book())
    other = uow.add(make_book(title="Other"))
    repo.hits = [hit(book.id, 1), hit(other.id, 1)]

    views = await make_search(uow, repo, index).execute(student, "force", limit=1)

    assert len(views) == 1
    assert repo.search_calls[0]["limit"] > 1


@pytest.mark.parametrize("query", ["", "   "])
async def test_empty_query_is_a_validation_error(
    query: str,
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
    student: Actor,
) -> None:
    """A blank question is refused before any lookup."""
    with pytest.raises(ValidationFailedError):
        await make_search(uow, repo, index).execute(student, query)


async def test_vectors_off_returns_nothing(
    uow: FakeLibraryUow, repo: FakeSemanticIndexRepository, student: Actor
) -> None:
    """Without an embedding index there is no search by meaning."""
    book = uow.add(make_book())
    repo.hits = [hit(book.id, 1)]

    assert await make_search(uow, repo, None).execute(student, "force") == []
    assert repo.search_calls == []


async def test_query_timeout_returns_nothing(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
    student: Actor,
) -> None:
    """When the question cannot be embedded the result is empty."""
    index.query_vector = None
    assert await make_search(uow, repo, index).execute(student, "force") == []


async def test_index_item_chunks_metadata_and_pages(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
) -> None:
    """One metadata chunk plus one chunk per long-enough page."""
    book = uow.add(make_book())
    uow.page_texts[book.id] = [PAGE, "short", PAGE + "more"]
    use_case = IndexItemSemantics(
        uow_factory=cast(Any, uow.factory),
        repository=repo,
        academic=cast(Any, FakeSubjectNames()),
        embeddings=lambda: index,
    )

    count = await use_case.execute(book.id)

    assert count == 3
    assert [c.page for c in repo.chunks[book.id]] == [None, 1, 3]
    assert len(index.ensured[0]) == 3


async def test_index_item_embeds_equal_texts_once(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
) -> None:
    """Two equal pages share a hash; a repeat run embeds nothing new."""
    book = uow.add(make_book())
    uow.page_texts[book.id] = [PAGE, PAGE]
    use_case = IndexItemSemantics(
        uow_factory=cast(Any, uow.factory),
        repository=repo,
        academic=cast(Any, FakeSubjectNames()),
        embeddings=lambda: index,
    )

    assert await use_case.execute(book.id) == 3
    assert len(index.known) == 2
    await use_case.execute(book.id)
    assert len(index.known) == 2


async def test_index_item_off_or_missing_returns_zero(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
) -> None:
    """No vectors, or an unknown item, indexes nothing."""
    academic = cast(Any, FakeSubjectNames())
    off = IndexItemSemantics(
        uow_factory=cast(Any, uow.factory),
        repository=repo,
        academic=academic,
        embeddings=lambda: None,
    )
    on = IndexItemSemantics(
        uow_factory=cast(Any, uow.factory),
        repository=repo,
        academic=academic,
        embeddings=lambda: index,
    )

    assert await off.execute(new_id()) == 0
    assert await on.execute(new_id()) == 0
    assert repo.chunks == {}


async def test_backfill_request_is_for_librarians(
    repo: FakeSemanticIndexRepository,
    index: FakeEmbeddingIndex,
    student: Actor,
    make_actor: Callable[..., Actor],
) -> None:
    """A student is refused; a librarian kicks the backfill task."""
    kicker = FakeTaskKicker()
    backfill = BackfillSemanticIndex(
        repository=repo, kicker=kicker, embeddings=lambda: index
    )

    with pytest.raises(ForbiddenError):
        await backfill.request(student)
    assert kicker.calls == []

    await backfill.request(make_actor(Role.LIBRARIAN))
    assert kicker.names() == [BACKFILL_TASK]


async def test_backfill_kicks_one_task_per_stale_item(
    repo: FakeSemanticIndexRepository, index: FakeEmbeddingIndex
) -> None:
    """Every stale id (up to the limit) gets an index task."""
    repo.stale = [new_id() for _ in range(5)]
    kicker = FakeTaskKicker()
    backfill = BackfillSemanticIndex(
        repository=repo, kicker=kicker, embeddings=lambda: index
    )

    assert await backfill.execute(limit=3) == 3
    assert kicker.names() == [INDEX_TASK] * 3
