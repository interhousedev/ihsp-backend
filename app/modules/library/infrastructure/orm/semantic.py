"""ORM model of `library.item_chunks`: the texts of an item that get a vector."""

from uuid import UUID

from app.shared.db.base import Base, TimestampMixin

from sqlalchemy import CHAR, ForeignKey, Index, Integer, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column


class ItemChunk(TimestampMixin, Base):
    """One chunk of an item; its vector is `vectors.embeddings` by `content_hash`.

    `page` None is the metadata chunk (title, authors, description, subjects, tags).
    """

    __tablename__ = "item_chunks"
    __table_args__ = (
        Index("ix_item_chunks_content_hash", "content_hash"),
        {"schema": "library"},
    )

    item_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("library.items.id", ondelete="CASCADE"), primary_key=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    page: Mapped[int | None] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(CHAR(64))
    text: Mapped[str] = mapped_column(Text)
