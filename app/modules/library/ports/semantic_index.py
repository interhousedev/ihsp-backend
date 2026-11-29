"""Port: the chunks of items that have vectors, and search by meaning over them."""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from app.modules.library.domain.semantic import Chunk, ChunkHit
from app.shared.contracts.embeddings import QueryVector


class SemanticIndexRepository(Protocol):
    """`library.item_chunks` joined with `vectors.embeddings` by `content_hash`.

    Visibility is not applied here: the use cases check every hit with
    `domain.access` like `GetItemText` does.
    """

    async def replace(self, item_id: UUID, chunks: Sequence[Chunk]) -> None:
        """Replace all chunks of the item (indexing may run again)."""
        ...

    async def search(
        self,
        vector: QueryVector,
        *,
        limit: int,
        item_id: UUID | None = None,
        metadata_only: bool = False,
    ) -> list[ChunkHit]:
        """Chunks nearest to the vector (same model), best first."""
        ...

    async def similar_items(
        self, item_id: UUID, model: str, *, limit: int
    ) -> list[tuple[UUID, float]]:
        """Other items whose metadata chunk is nearest to the item's, best first."""
        ...

    async def stale_items(
        self, model: str, *, after: UUID | None, limit: int
    ) -> list[UUID]:
        """Items, by id, without chunks, changed since indexing or missing vectors."""
        ...
