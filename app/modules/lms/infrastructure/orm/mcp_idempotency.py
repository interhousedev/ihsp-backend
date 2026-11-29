"""ORM model of lms.mcp_idempotency."""

from datetime import datetime
from typing import Any
from uuid import UUID

from app.shared.db.base import Base

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class McpIdempotencyRow(Base):
    """An MCP authoring call per (scoped key, actor); no response means pending."""

    __tablename__ = "mcp_idempotency"
    __table_args__ = (
        Index("ix_mcp_idempotency_step_id", "step_id"),
        {"schema": "lms"},
    )

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    actor: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    step_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("lms.course_steps.id", ondelete="CASCADE")
    )
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
