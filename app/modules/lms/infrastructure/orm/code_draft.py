"""ORM model of lms.code_drafts."""

from typing import Any
from uuid import UUID

from app.shared.db.base import Base, IdMixin, TimestampMixin

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class CodeDraftRow(IdMixin, TimestampMixin, Base):
    """A learner's unsaved work in one code block: source, stdin, web files."""

    __tablename__ = "code_drafts"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "step_id", "block_id", name="uq_code_drafts_user_step_block"
        ),
        Index("ix_code_drafts_step_id", "step_id"),
        {"schema": "lms"},
    )

    user_id: Mapped[UUID] = mapped_column(Uuid)
    step_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("lms.course_steps.id", ondelete="CASCADE")
    )
    block_id: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(Text)
    stdin: Mapped[str] = mapped_column(Text)
    files: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    runtime: Mapped[str | None] = mapped_column(String(16))
    sources: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
