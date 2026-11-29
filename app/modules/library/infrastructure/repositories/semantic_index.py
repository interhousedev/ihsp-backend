"""SQL repository of item chunks and search by meaning (`library.item_chunks`)."""

from collections.abc import Sequence
from uuid import UUID

from app.modules.library.domain.semantic import Chunk, ChunkHit
from app.modules.library.infrastructure.orm import Item as ItemRow
from app.modules.library.infrastructure.orm import ItemChunk as ChunkRow
from app.shared.contracts.embeddings import QueryVector
from app.shared.db.embeddings import EMBEDDING_DIMS
from app.shared.db.embeddings import Embedding as EmbeddingRow
from app.shared.db.halfvec import HalfVec

from sqlalchemy import Float, and_, delete, exists, func, insert, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

INSERT_BATCH = 200


class SqlSemanticIndex:
    """Implements `SemanticIndexRepository`; each call is its own transaction."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self.sessionmaker = sessionmaker

    async def replace(self, item_id: UUID, chunks: Sequence[Chunk]) -> None:
        """Replace all chunks of the item."""
        rows = [
            {
                "item_id": item_id,
                "ordinal": c.ordinal,
                "page": c.page,
                "content_hash": c.content_hash,
                "text": c.text,
            }
            for c in chunks
        ]
        async with self.sessionmaker() as session, session.begin():
            await session.execute(delete(ChunkRow).where(ChunkRow.item_id == item_id))
            for start in range(0, len(rows), INSERT_BATCH):
                await session.execute(
                    insert(ChunkRow), rows[start : start + INSERT_BATCH]
                )

    async def search(
        self,
        vector: QueryVector,
        *,
        limit: int,
        item_id: UUID | None = None,
        metadata_only: bool = False,
    ) -> list[ChunkHit]:
        """Chunks nearest to the vector under the same model, best first."""
        if len(vector.values) != EMBEDDING_DIMS:
            return []
        point = literal(list(vector.values), HalfVec(EMBEDDING_DIMS))
        near = EmbeddingRow.embedding.op("<=>", return_type=Float)(point).label("d")
        stmt = (
            select(ChunkRow.item_id, ChunkRow.page, ChunkRow.text, near)
            .join(
                EmbeddingRow,
                and_(
                    EmbeddingRow.content_hash == ChunkRow.content_hash,
                    EmbeddingRow.model == vector.model,
                ),
            )
            .order_by(near, ChunkRow.item_id, ChunkRow.ordinal)
            .limit(limit)
        )
        if item_id is not None:
            stmt = stmt.where(ChunkRow.item_id == item_id)
        if metadata_only:
            stmt = stmt.where(ChunkRow.page.is_(None))
        async with self.sessionmaker() as session:
            result = await session.execute(stmt)
            return [ChunkHit(i, p, t, 1.0 - float(d)) for i, p, t, d in result]

    async def similar_items(
        self, item_id: UUID, model: str, *, limit: int
    ) -> list[tuple[UUID, float]]:
        """Other items whose metadata vector is nearest to the item's."""
        own = aliased(ChunkRow)
        own_vec = aliased(EmbeddingRow)
        source = (
            select(own_vec.embedding)
            .join(own, own.content_hash == own_vec.content_hash)
            .where(own.item_id == item_id, own.page.is_(None), own_vec.model == model)
            .limit(1)
            .scalar_subquery()
        )
        near = EmbeddingRow.embedding.op("<=>", return_type=Float)(source).label("d")
        stmt = (
            select(ChunkRow.item_id, near)
            .join(
                EmbeddingRow,
                and_(
                    EmbeddingRow.content_hash == ChunkRow.content_hash,
                    EmbeddingRow.model == model,
                ),
            )
            .where(ChunkRow.page.is_(None), ChunkRow.item_id != item_id)
            .order_by(near, ChunkRow.item_id)
            .limit(limit)
        )
        async with self.sessionmaker() as session:
            result = await session.execute(stmt)
            return [(i, 1.0 - float(d)) for i, d in result if d is not None]

    async def stale_items(
        self, model: str, *, after: UUID | None, limit: int
    ) -> list[UUID]:
        """Items without chunks, changed since indexing, or with unembedded chunks."""
        indexed_at = (
            select(func.min(ChunkRow.created_at))
            .where(ChunkRow.item_id == ItemRow.id)
            .scalar_subquery()
        )
        missing_vector = exists().where(
            ChunkRow.item_id == ItemRow.id,
            ~exists().where(
                EmbeddingRow.content_hash == ChunkRow.content_hash,
                EmbeddingRow.model == model,
            ),
        )
        stmt = (
            select(ItemRow.id)
            .where(
                or_(
                    indexed_at.is_(None),
                    ItemRow.updated_at > indexed_at,
                    missing_vector,
                )
            )
            .order_by(ItemRow.id)
            .limit(limit)
        )
        if after is not None:
            stmt = stmt.where(ItemRow.id > after)
        async with self.sessionmaker() as session:
            return list((await session.scalars(stmt)).all())
