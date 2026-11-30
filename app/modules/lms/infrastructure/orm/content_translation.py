"""ORM model of lms.content_translations."""

from uuid import UUID

from app.shared.db.base import Base, IdMixin, TimestampMixin

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column


class ContentTranslationRow(IdMixin, TimestampMixin, Base):
    """One translated field of a course, section, module or step in one language."""

    __tablename__ = "content_translations"
    __table_args__ = (
        UniqueConstraint(
            "course_id",
            "entity_kind",
            "entity_id",
            "field_path",
            "lang",
            name="uq_content_translations_field_lang",
        ),
        CheckConstraint(
            "entity_kind IN ('course', 'section', 'module', 'step')",
            name="entity_kind",
        ),
        CheckConstraint("status IN ('draft', 'reviewed')", name="status"),
        CheckConstraint("origin IN ('ai', 'human')", name="origin"),
        CheckConstraint("lang IN ('uz', 'ru', 'en')", name="lang"),
        Index("ix_content_translations_course_lang", "course_id", "lang"),
        {"schema": "lms"},
    )

    course_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("lms.courses.id", ondelete="CASCADE")
    )
    entity_kind: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[str] = mapped_column(String(64))
    field_path: Mapped[str] = mapped_column(String(255))
    lang: Mapped[str] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(Text)
    source_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    origin: Mapped[str] = mapped_column(String(8))
    updated_by: Mapped[UUID | None] = mapped_column(Uuid)
