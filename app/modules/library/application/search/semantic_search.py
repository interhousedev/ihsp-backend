"""Search the library by meaning: item metadata and page text."""

from dataclasses import dataclass
from uuid import UUID

from app.modules.library.application.catalogue.common import (
    anonymous_cards,
    load_visible,
)
from app.modules.library.application.search.index_item import EmbeddingsProvider
from app.modules.library.domain.access import can_read_content, can_view
from app.modules.library.domain.semantic import ChunkHit, snippet
from app.modules.library.ports.semantic_index import SemanticIndexRepository
from app.modules.library.ports.unit_of_work import LibraryUnitOfWork, UowFactory
from app.settings import LibrarySettings
from app.shared.actor import Actor
from app.shared.base_error import ValidationFailedError

MAX_LIMIT = 50
OVERFETCH = 5
MAX_HITS_PER_ITEM = 3


@dataclass(frozen=True, slots=True)
class SemanticHitView:
    """A chunk near the question; `page` None means the item's metadata matched."""

    item_id: UUID
    title: str
    page: int | None
    snippet: str
    score: float


async def visible_hits(
    uow: LibraryUnitOfWork,
    hits: list[ChunkHit],
    actor: Actor | None,
    *,
    cards: bool,
) -> list[tuple[ChunkHit, str]]:
    """Hits the actor may see with the item title, in order.

    Metadata hits need `can_view`; page hits also need `can_read_content`, exactly
    as `GetItemText` does before it returns text.
    """
    items = await uow.items.get_many(list({hit.item_id for hit in hits}))
    kept: list[tuple[ChunkHit, str]] = []
    for hit in hits:
        item = items.get(hit.item_id)
        if item is None or not can_view(item, actor, anonymous_cards=cards):
            continue
        if hit.page is not None and not can_read_content(
            item, actor, anonymous_cards=cards
        ):
            continue
        kept.append((hit, item.title))
    return kept


class SemanticSearchLibrary:
    """Chunks nearest to the question among the items the actor may see."""

    def __init__(
        self,
        *,
        uow_factory: UowFactory,
        repository: SemanticIndexRepository,
        embeddings: EmbeddingsProvider,
        settings: LibrarySettings,
    ) -> None:
        """Store the collaborators."""
        self.uow_factory = uow_factory
        self.repository = repository
        self.embeddings = embeddings
        self.settings = settings

    async def execute(
        self,
        actor: Actor | None,
        query: str,
        *,
        limit: int = 10,
        item_id: UUID | None = None,
    ) -> list[SemanticHitView]:
        """Best hits first, at most `limit` (1 to 50) and 3 per item.

        Empty when search by meaning is off or the question cannot be embedded in
        time; `item_id` narrows to one item the actor may see (else not-found).
        """
        if not query.strip():
            raise ValidationFailedError(params={"field": "query"})
        limit = max(1, min(limit, MAX_LIMIT))
        cards = anonymous_cards(self.settings)
        if item_id is not None:
            async with self.uow_factory() as uow:
                await load_visible(uow, str(item_id), actor, cards=cards)
        index = self.embeddings()
        vector = await index.embed_query(query) if index is not None else None
        if vector is None:
            return []
        hits = await self.repository.search(
            vector, limit=limit * OVERFETCH, item_id=item_id
        )
        async with self.uow_factory() as uow:
            kept = await visible_hits(uow, hits, actor, cards=cards)
        per_item: dict[UUID, int] = {}
        views: list[SemanticHitView] = []
        for hit, title in kept:
            if per_item.get(hit.item_id, 0) >= MAX_HITS_PER_ITEM:
                continue
            per_item[hit.item_id] = per_item.get(hit.item_id, 0) + 1
            views.append(
                SemanticHitView(
                    hit.item_id, title, hit.page, snippet(hit.text), round(hit.score, 4)
                )
            )
            if len(views) >= limit:
                break
        return views
