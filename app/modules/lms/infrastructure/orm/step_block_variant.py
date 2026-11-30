"""ORM model of lms.step_block_variants."""

from typing import Any
from uuid import UUID

from app.shared.db.base import Base, IdMixin, TimestampMixin

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class StepBlockVariantRow(IdMixin, TimestampMixin, Base):
    """A whole copy of one step block in another language."""

    __tablename__ = "step_block_variants"
    __table_args__ = (
        UniqueConstraint(
            "step_id", "block_id", "lang", name="uq_step_block_variants_block_lang"
        ),
        CheckConstraint("status IN ('draft', 'reviewed')", name="status"),
        CheckConstraint("origin IN ('ai', 'human')", name="origin"),
        CheckConstraint("lang IN ('uz', 'ru', 'en')", name="lang"),
        Index("ix_step_block_variants_course_lang", "course_id", "lang"),
        {"schema": "lms"},
    )

    course_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("lms.courses.id", ondelete="CASCADE")
    )
    step_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("lms.course_steps.id", ondelete="CASCADE")
    )
    block_id: Mapped[str] = mapped_column(String(64))
    lang: Mapped[str] = mapped_column(String(8))
    block: Mapped[dict[str, Any]] = mapped_column(JSONB)
    source_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    origin: Mapped[str] = mapped_column(String(8))
    updated_by: Mapped[UUID | None] = mapped_column(Uuid)
