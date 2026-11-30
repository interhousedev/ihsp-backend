"""ORM model of lms.runtime_assets."""

from datetime import datetime
from typing import Any

from app.shared.db.base import Base, IdMixin, TimestampMixin

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class RuntimeAssetRow(IdMixin, TimestampMixin, Base):
    """One downloaded (or downloading) version of a code runtime's files."""

    __tablename__ = "runtime_assets"
    __table_args__ = (
        UniqueConstraint("runtime", "version", name="uq_runtime_assets_version"),
        CheckConstraint("kind IN ('file', 'archive')", name="kind"),
        CheckConstraint(
            "status IN ('pending', 'downloading', 'ready', 'failed')", name="status"
        ),
        Index(
            "uq_runtime_assets_active",
            "runtime",
            unique=True,
            postgresql_where=text("active"),
        ),
        {"schema": "lms"},
    )

    runtime: Mapped[str] = mapped_column(String(32))
    version: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str] = mapped_column(Text)
    entry: Mapped[str] = mapped_column(String(512))
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64))
    size: Mapped[int | None] = mapped_column(BigInteger)
    bytes_done: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    bytes_total: Mapped[int | None] = mapped_column(BigInteger)
    files: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    job_token: Mapped[str | None] = mapped_column(String(64))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
