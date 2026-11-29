"""ORM model of lms.exam_templates."""

from typing import Any
from uuid import UUID

from app.shared.db.base import Base, IdMixin, TimestampMixin

from sqlalchemy import CheckConstraint, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import String


class ExamTemplateRow(IdMixin, TimestampMixin, Base):
    """An administrator's Jinja template of one exam kind and device."""

    __tablename__ = "exam_templates"
    __table_args__ = (
        UniqueConstraint("kind", "variant", name="uq_exam_templates_kind_variant"),
        CheckConstraint("kind IN ('sat', 'ap', 'custom')", name="kind"),
        CheckConstraint("variant IN ('desktop', 'mobile')", name="variant"),
        CheckConstraint("octet_length(source) <= 200000", name="source_size"),
        CheckConstraint("jsonb_typeof(params_schema) = 'array'", name="params_schema"),
        {"schema": "lms"},
    )

    kind: Mapped[str] = mapped_column(String(16))
    variant: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(Text)
    params_schema: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid)
