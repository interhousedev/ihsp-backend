"""Book suggestions: similar items, items about a question, or the reader's subjects."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal
from uuid import UUID

from app.modules.library.application.cards import CardBuilder
from app.modules.library.application.catalogue.common import (
    anonymous_cards,
    load_visible,
)
from app.modules.library.application.search.index_item import EmbeddingsProvider
from app.modules.library.application.views import ItemCardView
from app.modules.library.domain.access import can_view
from app.modules.library.domain.catalogue_search import ItemFilters, viewer_from_actor
from app.modules.library.domain.entities import Item
from app.modules.library.domain.enums import ShelfState
from app.modules.library.ports.semantic_index import SemanticIndexRepository
from app.modules.library.ports.unit_of_work import LibraryUnitOfWork, UowFactory
from app.settings import LibrarySettings
from app.shared.actor import Actor
from app.shared.clock import Clock

SuggestReason = Literal["similar", "query", "subject", "popular"]

MAX_LIMIT = 50
OVERFETCH = 4
FINISHED_SCAN = 500
HISTORY_SCAN = 50
POPULAR_DAYS = 30
DONE_PERCENT = 100.0


@dataclass(frozen=True, slots=True)
class SuggestionView:
    """A card and why it is suggested; `score` is the similarity when there is one."""

    card: ItemCardView
    reason: SuggestReason
    score: float | None = None


@dataclass(slots=True)
class _Pick:
    item: Item
    reason: SuggestReason
    score: float | None


class SuggestBooks:
    """Suggests items the actor may see and has not finished.

    With `item_id`: items whose metadata is nearest by meaning. With `query`: items
    whose metadata is nearest to the question. Otherwise items of `subject_id`, or of
    the subjects on the actor's shelf and in progress, then the most opened ones.
    """

    def __init__(
        self,
        *,
        uow_factory: UowFactory,
        repository: SemanticIndexRepository,
        embeddings: EmbeddingsProvider,
        cards: CardBuilder,
        settings: LibrarySettings,
        clock: Clock,
    ) -> None:
        """Store the collaborators."""
        self.uow_factory = uow_factory
        self.repository = repository
        self.embeddings = embeddings
        self.cards = cards
        self.settings = settings
        self.clock = clock

    async def execute(
        self,
        actor: Actor | None,
        *,
        query: str | None = None,
        item_id: UUID | None = None,
        subject_id: UUID | None = None,
        limit: int = 10,
        locale: str = "uz",
    ) -> list[SuggestionView]:
        """At most `limit` (1 to 50) suggestions, best first."""
        limit = max(1, min(limit, MAX_LIMIT))
        cards = anonymous_cards(self.settings)
        async with self.uow_factory() as uow:
            if item_id is not None:
                await load_visible(uow, str(item_id), actor, cards=cards)
            skip = await self._finished(uow, actor)
            if item_id is not None:
                skip.add(item_id)
            ranked = await self._ranked(uow, actor, query, item_id, limit)
            picks = await self._visible(uow, actor, ranked, skip, cards)
            if not picks and item_id is None and not (query and query.strip()):
                picks = await self._fallback(uow, actor, subject_id, limit, skip)
            picks = await self._unfinished(uow, actor, picks)
            picks = picks[:limit]
            built = await self.cards.build(
                uow, [p.item for p in picks], viewer=actor, locale=locale
            )
        return [
            SuggestionView(card, pick.reason, pick.score)
            for card, pick in zip(built, picks, strict=True)
        ]

    async def _ranked(
        self,
        uow: LibraryUnitOfWork,
        actor: Actor | None,
        query: str | None,
        item_id: UUID | None,
        limit: int,
    ) -> list[tuple[UUID, SuggestReason, float | None]]:
        index = self.embeddings()
        if index is None:
            return []
        if item_id is not None:
            similar = await self.repository.similar_items(
                item_id, index.model, limit=limit * OVERFETCH
            )
            return [(i, "similar", round(s, 4)) for i, s in similar]
        if query and query.strip():
            vector = await index.embed_query(query)
            if vector is None:
                return []
            hits = await self.repository.search(
                vector, limit=limit * OVERFETCH, metadata_only=True
            )
            return [(h.item_id, "query", round(h.score, 4)) for h in hits]
        return []

    async def _visible(
        self,
        uow: LibraryUnitOfWork,
        actor: Actor | None,
        ranked: list[tuple[UUID, SuggestReason, float | None]],
        skip: set[UUID],
        cards: bool,
    ) -> list[_Pick]:
        items = await uow.items.get_many([i for i, _, _ in ranked if i not in skip])
        picks: list[_Pick] = []
        seen: set[UUID] = set()
        for item_id, reason, score in ranked:
            item = items.get(item_id)
            if item is None or item_id in seen:
                continue
            if not can_view(item, actor, anonymous_cards=cards):
                continue
            seen.add(item_id)
            picks.append(_Pick(item, reason, score))
        return picks

    async def _fallback(
        self,
        uow: LibraryUnitOfWork,
        actor: Actor | None,
        subject_id: UUID | None,
        limit: int,
        skip: set[UUID],
    ) -> list[_Pick]:
        cards = anonymous_cards(self.settings)
        subjects = (subject_id,) if subject_id else await self._subjects(uow, actor)
        ranked: list[tuple[UUID, SuggestReason, float | None]] = []
        if subjects:
            viewer = viewer_from_actor(actor, anonymous_cards=cards)
            hits = await uow.items.search(
                ItemFilters(subject_ids=subjects),
                viewer,
                limit=limit * OVERFETCH,
                offset=0,
            )
            ranked += [(h.item_id, "subject", None) for h in hits]
        if subject_id is None:
            today = self.clock.now().date()
            top = await uow.stats.top_items(
                today - timedelta(days=POPULAR_DAYS), today, limit * OVERFETCH
            )
            ranked += [(i, "popular", None) for i, _ in top]
        return await self._visible(uow, actor, ranked, skip, cards)

    async def _subjects(
        self, uow: LibraryUnitOfWork, actor: Actor | None
    ) -> tuple[UUID, ...]:
        """Subjects of the items on the actor's shelf and in progress, by frequency."""
        if actor is None:
            return ()
        shelf = await uow.shelf.list_page(
            actor.user_id, state=None, after=None, limit=HISTORY_SCAN
        )
        progress = await uow.progress.unfinished(actor.user_id, limit=HISTORY_SCAN)
        opened = [e.item_id for e in shelf] + [p.item_id for p in progress]
        ids = list(dict.fromkeys(opened))
        if not ids:
            return ()
        links = await uow.items.subject_links(ids)
        counts: dict[UUID, int] = {}
        for item_links in links.values():
            for link in item_links:
                counts[link.subject_id] = counts.get(link.subject_id, 0) + 1
        return tuple(sorted(counts, key=lambda s: (-counts[s], str(s))))

    async def _finished(self, uow: LibraryUnitOfWork, actor: Actor | None) -> set[UUID]:
        if actor is None:
            return set()
        done = await uow.shelf.list_page(
            actor.user_id, state=ShelfState.DONE, after=None, limit=FINISHED_SCAN
        )
        return {entry.item_id for entry in done}

    async def _unfinished(
        self, uow: LibraryUnitOfWork, actor: Actor | None, picks: list[_Pick]
    ) -> list[_Pick]:
        """Drop picks the actor has read to the end (progress 100 percent)."""
        if actor is None or not picks:
            return picks
        ids = [p.item.id for p in picks]
        percents = await uow.progress.percents(actor.user_id, ids)
        return [p for p in picks if percents.get(p.item.id, 0.0) < DONE_PERCENT]
