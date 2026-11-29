"""Whole-block translation variants of steps.

Revision ID: lms_0022_block_variants
Revises: lms_0021_mcp_idempotency
Create Date: 2026-11-29 23:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "lms_0022_block_variants"
down_revision: str | Sequence[str] | None = "lms_0021_mcp_idempotency"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create lms.step_block_variants."""
    op.create_table(
        "step_block_variants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("block_id", sa.String(64), nullable=False),
        sa.Column("lang", sa.String(8), nullable=False),
        sa.Column("block", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("origin", sa.String(8), nullable=False),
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
            "status IN ('draft', 'reviewed')",
            name=op.f("ck_step_block_variants_status"),
        ),
        sa.CheckConstraint(
            "origin IN ('ai', 'human')", name=op.f("ck_step_block_variants_origin")
        ),
        sa.CheckConstraint(
            "lang IN ('uz', 'ru', 'en')", name=op.f("ck_step_block_variants_lang")
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["lms.courses.id"],
            name=op.f("fk_step_block_variants_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["step_id"],
            ["lms.course_steps.id"],
            name=op.f("fk_step_block_variants_step_id_course_steps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_step_block_variants")),
        sa.UniqueConstraint(
            "step_id", "block_id", "lang", name="uq_step_block_variants_block_lang"
        ),
        schema="lms",
    )
    op.create_index(
        "ix_step_block_variants_course_lang",
        "step_block_variants",
        ["course_id", "lang"],
        schema="lms",
    )


def downgrade() -> None:
    """Drop lms.step_block_variants."""
    op.drop_index(
        "ix_step_block_variants_course_lang", "step_block_variants", schema="lms"
    )
    op.drop_table("step_block_variants", schema="lms")
