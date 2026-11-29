"""In-memory fakes for the library semantic layer: index, unit of work, embeddings."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace, TracebackType
from typing import Any, Self
from uuid import UUID

from app.modules.library.domain.entities import Item
from app.modules.library.domain.semantic import Chunk, ChunkHit
from app.shared.contracts.embeddings import (
    EmbedReport,
    QueryVector,
    TextToEmbed,
)


class FakeSemanticIndexRepository:
    """`SemanticIndexRepository` over lists; the test fills `hits` and `similar`."""

    def __init__(self) -> None:
        """Start empty."""
        self.chunks: dict[UUID, list[Chunk]] = {}
        self.hits: list[ChunkHit] = []
        self.similar: list[tuple[UUID, float]] = []
        self.stale: list[UUID] = []
        self.search_calls: list[dict[str, Any]] = []

    async def replace(self, item_id: UUID, chunks: Sequence[Chunk]) -> None:
        """Keep the chunks of the item."""
        self.chunks[item_id] = list(chunks)

    async def search(
        self,
        vector: QueryVector,
        *,
        limit: int,
        item_id: UUID | None = None,
        metadata_only: bool = False,
    ) -> list[ChunkHit]:
        """Prepared hits, narrowed like the real query."""
        self.search_calls.append(
            {"limit": limit, "item_id": item_id, "metadata_only": metadata_only}
        )
        found = [h for h in self.hits if item_id is None or h.item_id == item_id]
        if metadata_only:
            found = [h for h in found if h.page is None]
        return found[:limit]

    async def similar_items(
        self, item_id: UUID, model: str, *, limit: int
    ) -> list[tuple[UUID, float]]:
        """Prepared neighbours (the source item included, as a real query may)."""
        return self.similar[:limit]

    async def stale_items(
        self, model: str, *, after: UUID | None, limit: int
    ) -> list[UUID]:
        """Prepared stale ids after the cursor."""
        ids = sorted(self.stale, key=str)
        if after is not None:
            ids = [i for i in ids if str(i) > str(after)]
        return ids[:limit]


class FakeEmbeddingIndex:
    """`EmbeddingIndex` that records texts; `query_vector` None simulates a timeout."""

    model = "fake-model"

    def __init__(self) -> None:
        """Start with one vector for every query."""
        self.query_vector: QueryVector | None = QueryVector("fake-model", [0.1, 0.2])
        self.ensured: list[list[TextToEmbed]] = []
        self.known: set[str] = set()

    async def embed_query(self, text: str) -> QueryVector | None:
        """The prepared vector."""
        return self.query_vector

    async def ensure(self, texts: Sequence[TextToEmbed]) -> EmbedReport:
        """Embed each distinct unknown hash once."""
        fresh = list(dict.fromkeys(t.content_hash for t in texts))
        self.ensured.append(list(texts))
        embedded = [h for h in fresh if h not in self.known]
        self.known.update(embedded)
        return EmbedReport(embedded=len(embedded), already=len(fresh) - len(embedded))


class _Items:
    def __init__(self, uow: "FakeLibraryUow") -> None:
        self.uow = uow

    async def get(self, item_id: UUID) -> Item | None:
        return self.uow.by_id.get(item_id)

    async def get_by_slug(self, slug: str) -> Item | None:
        return next((i for i in self.uow.by_id.values() if i.slug == slug), None)

    async def get_many(self, ids: Sequence[UUID]) -> dict[UUID, Item]:
        return {i: self.uow.by_id[i] for i in ids if i in self.uow.by_id}

    async def subject_links(self, ids: Sequence[UUID]) -> dict[UUID, list[Any]]:
        return {
            i: [SimpleNamespace(subject_id=s) for s in self.uow.subjects.get(i, [])]
            for i in ids
        }

    async def search(
        self, filters: Any, viewer: Any, *, limit: int, offset: int
    ) -> list[Any]:
        wanted = set(filters.subject_ids)
        return [
            SimpleNamespace(item_id=i)
            for i, subjects in self.uow.subjects.items()
            if wanted & set(subjects)
        ][:limit]


class _Labels:
    def __init__(self, uow: "FakeLibraryUow") -> None:
        self.uow = uow

    async def item_tags(self, ids: Sequence[UUID]) -> dict[UUID, list[str]]:
        return {i: self.uow.tags[i] for i in ids if i in self.uow.tags}


class _Pages:
    def __init__(self, uow: "FakeLibraryUow") -> None:
        self.uow = uow

    async def count(self, item_id: UUID, file_id: UUID) -> int:
        return len(self.uow.page_texts.get(item_id, []))

    async def pages(
        self, item_id: UUID, file_id: UUID, first: int, last: int
    ) -> list[Any]:
        texts = self.uow.page_texts.get(item_id, [])
        return [SimpleNamespace(page=n, text=t) for n, t in enumerate(texts, 1)]


class _Stats:
    def __init__(self, uow: "FakeLibraryUow") -> None:
        self.uow = uow

    async def top_items(self, start: Any, end: Any, limit: int) -> list[Any]:
        return [(i, 10) for i in self.uow.popular][:limit]


class _Shelf:
    def __init__(self, uow: "FakeLibraryUow") -> None:
        self.uow = uow

    async def list_page(
        self, user_id: UUID, *, state: Any, after: Any, limit: int
    ) -> list[Any]:
        return [
            SimpleNamespace(item_id=i)
            for i, s in self.uow.shelf_states.items()
            if state is None or s == state
        ][:limit]

    async def states(self, user_id: UUID, ids: Sequence[UUID]) -> dict[UUID, Any]:
        return {i: self.uow.shelf_states[i] for i in ids if i in self.uow.shelf_states}


class _Progress:
    def __init__(self, uow: "FakeLibraryUow") -> None:
        self.uow = uow

    async def unfinished(self, user_id: UUID, *, limit: int) -> list[Any]:
        return [
            SimpleNamespace(item_id=i) for i, p in self.uow.percent.items() if p < 100.0
        ][:limit]

    async def percents(self, user_id: UUID, ids: Sequence[UUID]) -> dict[UUID, float]:
        return {i: self.uow.percent[i] for i in ids if i in self.uow.percent}


@dataclass
class FakeLibraryUow:
    """The slice of `LibraryUnitOfWork` the semantic use cases read."""

    by_id: dict[UUID, Item] = field(default_factory=dict)
    tags: dict[UUID, list[str]] = field(default_factory=dict)
    subjects: dict[UUID, list[UUID]] = field(default_factory=dict)
    page_texts: dict[UUID, list[str]] = field(default_factory=dict)
    popular: list[UUID] = field(default_factory=list)
    shelf_states: dict[UUID, Any] = field(default_factory=dict)
    percent: dict[UUID, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Wire the repositories."""
        self.items = _Items(self)
        self.labels = _Labels(self)
        self.pages = _Pages(self)
        self.stats = _Stats(self)
        self.shelf = _Shelf(self)
        self.progress = _Progress(self)

    def add(self, item: Item) -> Item:
        """Store an item."""
        self.by_id[item.id] = item
        return item

    def factory(self) -> Self:
        """A `UowFactory` target: every call returns this same unit."""
        return self

    async def __aenter__(self) -> Self:
        """Open."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close."""


class FakeCardBuilder:
    """Cards reduced to the item they were built for."""

    async def build(
        self, uow: Any, items: Sequence[Item], *, viewer: Any, locale: str
    ) -> list[Item]:
        """The items themselves stand for cards."""
        return list(items)


class FakeSubjectNames:
    """`AcademicDirectory.subject_names` with fixed names."""

    def __init__(self, names: dict[UUID, str] | None = None) -> None:
        """Store the names."""
        self.names = names or {}

    async def subject_names(self, ids: Sequence[UUID], locale: str) -> dict[UUID, str]:
        """Names of the known ids."""
        return {i: self.names[i] for i in ids if i in self.names}
