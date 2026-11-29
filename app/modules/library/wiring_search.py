"""Builds the search area of the library: search by meaning and suggestions."""

from dataclasses import dataclass

from app.modules.library.application.search.index_item import (
    BackfillSemanticIndex,
    EmbeddingsProvider,
    IndexItemSemantics,
)
from app.modules.library.application.search.semantic_search import (
    SemanticSearchLibrary,
)
from app.modules.library.application.search.suggest_books import SuggestBooks
from app.modules.library.infrastructure.repositories.semantic_index import (
    SqlSemanticIndex,
)
from app.modules.library.ports.semantic_index import SemanticIndexRepository
from app.modules.library.wiring_core import LibraryCore


@dataclass(frozen=True, slots=True)
class SearchServices:
    """Use cases of the search area."""

    semantic: SemanticSearchLibrary
    suggest: SuggestBooks
    index_item: IndexItemSemantics
    backfill: BackfillSemanticIndex


def build_search(
    core: LibraryCore,
    embeddings: EmbeddingsProvider,
    repository: SemanticIndexRepository | None = None,
) -> SearchServices:
    """Wire the use cases; `embeddings` returns None while vectors are off."""
    repo = repository or SqlSemanticIndex(core.deps.sessionmaker)
    return SearchServices(
        semantic=SemanticSearchLibrary(
            uow_factory=core.uow_factory,
            repository=repo,
            embeddings=embeddings,
            settings=core.settings,
        ),
        suggest=SuggestBooks(
            uow_factory=core.uow_factory,
            repository=repo,
            embeddings=embeddings,
            cards=core.cards,
            settings=core.settings,
            clock=core.clock,
        ),
        index_item=IndexItemSemantics(
            uow_factory=core.uow_factory,
            repository=repo,
            academic=core.academic,
            embeddings=embeddings,
        ),
        backfill=BackfillSemanticIndex(
            repository=repo, kicker=core.kicker, embeddings=embeddings
        ),
    )
