"""Book suggestions over in-memory fakes."""

from collections.abc import Callable
from typing import Any, cast

from app.modules.library.application.search.suggest_books import SuggestBooks
from app.modules.library.domain.enums import ShelfState
from app.modules.library.domain.semantic import ChunkHit
from app.settings import LibrarySettings
from app.shared.actor import Actor, Role
from app.shared.ids import new_id
from tests.factories.library import make_book
from tests.fakes.clock import FixedClock
from tests.fakes.library.semantic import (
    FakeCardBuilder,
    FakeEmbeddingIndex,
    FakeLibraryUow,
    FakeSemanticIndexRepository,
)

import pytest


@pytest.fixture
def uow() -> FakeLibraryUow:
    """The in-memory unit of work."""
    return FakeLibraryUow()


@pytest.fixture
def repo() -> FakeSemanticIndexRepository:
    """The in-memory index."""
    return FakeSemanticIndexRepository()


@pytest.fixture
def student(make_actor: Callable[..., Actor]) -> Actor:
    """A student."""
    return make_actor(Role.STUDENT)


@pytest.fixture
def suggest(uow: FakeLibraryUow, repo: FakeSemanticIndexRepository) -> SuggestBooks:
    """The use case on the fakes, vectors on."""
    index = FakeEmbeddingIndex()
    return SuggestBooks(
        uow_factory=cast(Any, uow.factory),
        repository=repo,
        embeddings=lambda: index,
        cards=cast(Any, FakeCardBuilder()),
        settings=LibrarySettings(),
        clock=FixedClock(),
    )


def ids(views: list[Any]) -> list[Any]:
    """Item ids of the suggested cards (the fake card is the item)."""
    return [v.card.id for v in views]


async def test_similar_excludes_source_and_done_items(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    suggest: SuggestBooks,
    student: Actor,
) -> None:
    """Neighbours of a book skip the book itself and what is on the done shelf."""
    source, near, done = (uow.add(make_book(title=t)) for t in ("S", "N", "D"))
    uow.shelf_states[done.id] = ShelfState.DONE
    repo.similar = [(source.id, 1.0), (done.id, 0.9), (near.id, 0.8)]

    views = await suggest.execute(student, item_id=source.id)

    assert ids(views) == [near.id]
    assert views[0].reason == "similar"
    assert views[0].score == 0.8


async def test_query_path_uses_metadata_hits(
    uow: FakeLibraryUow,
    repo: FakeSemanticIndexRepository,
    suggest: SuggestBooks,
    student: Actor,
) -> None:
    """A question finds items by their metadata chunk only."""
    book = uow.add(make_book())
    repo.hits = [ChunkHit(book.id, 3, "page", 0.99), ChunkHit(book.id, None, "m", 0.7)]

    views = await suggest.execute(student, query="optics")

    assert ids(views) == [book.id]
    assert views[0].reason == "query"
    assert repo.search_calls[0]["metadata_only"] is True


async def test_subject_fallback(
    uow: FakeLibraryUow, suggest: SuggestBooks, student: Actor
) -> None:
    """Without a query the items of the given subject come first."""
    subject = new_id()
    book = uow.add(make_book(title="Physics"))
    uow.add(make_book(title="Other"))
    uow.subjects[book.id] = [subject]

    views = await suggest.execute(student, subject_id=subject)

    assert ids(views) == [book.id]
    assert views[0].reason == "subject"


async def test_popular_fallback(
    uow: FakeLibraryUow, suggest: SuggestBooks, student: Actor
) -> None:
    """With no query and no history the most opened items are suggested."""
    first, second = uow.add(make_book(title="A")), uow.add(make_book(title="B"))
    uow.popular = [first.id, second.id]

    views = await suggest.execute(student)

    assert ids(views) == [first.id, second.id]
    assert {v.reason for v in views} == {"popular"}


async def test_finished_progress_is_dropped_from_fallback(
    uow: FakeLibraryUow, suggest: SuggestBooks, student: Actor
) -> None:
    """A book read to the end is not suggested again."""
    read, fresh = uow.add(make_book(title="R")), uow.add(make_book(title="F"))
    uow.popular = [read.id, fresh.id]
    uow.percent[read.id] = 100.0

    assert ids(await suggest.execute(student)) == [fresh.id]


async def test_vectors_off_still_falls_back_to_popular(
    uow: FakeLibraryUow, repo: FakeSemanticIndexRepository, student: Actor
) -> None:
    """Without vectors a query gives nothing, a plain request still gives popular."""
    book = uow.add(make_book())
    uow.popular = [book.id]
    off = SuggestBooks(
        uow_factory=cast(Any, uow.factory),
        repository=repo,
        embeddings=lambda: None,
        cards=cast(Any, FakeCardBuilder()),
        settings=LibrarySettings(),
        clock=FixedClock(),
    )

    assert await off.execute(student, query="optics") == []
    assert ids(await off.execute(student)) == [book.id]
