"""Exam templates: one Jinja template per exam kind and device.

Revision ID: lms_0023_exam_templates
Revises: lms_0022_block_variants
Create Date: 2026-11-29 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "lms_0023_exam_templates"
down_revision: str | Sequence[str] | None = "lms_0022_block_variants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create lms.exam_templates."""
    op.create_table(
        "exam_templates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("variant", sa.String(16), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "params_schema", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('sat', 'ap', 'custom')", name=op.f("ck_exam_templates_kind")
        ),
        sa.CheckConstraint(
            "variant IN ('desktop', 'mobile')", name=op.f("ck_exam_templates_variant")
        ),
        sa.CheckConstraint(
            "octet_length(source) <= 200000",
            name=op.f("ck_exam_templates_source_size"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(params_schema) = 'array'",
            name=op.f("ck_exam_templates_params_schema"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exam_templates")),
        sa.UniqueConstraint("kind", "variant", name="uq_exam_templates_kind_variant"),
        schema="lms",
    )


def downgrade() -> None:
    """Drop lms.exam_templates."""
    op.drop_table("exam_templates", schema="lms")
