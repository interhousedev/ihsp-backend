"""Learner drafts of code blocks.

Revision ID: lms_0018_code_drafts
Revises: lms_0017_runtime_assets
Create Date: 2026-11-29 20:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "lms_0018_code_drafts"
down_revision: str | Sequence[str] | None = "lms_0017_runtime_assets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create lms.code_drafts."""
    op.create_table(
        "code_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("block_id", sa.String(64), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("stdin", sa.Text(), nullable=False),
        sa.Column("files", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["step_id"],
            ["lms.course_steps.id"],
            name=op.f("fk_code_drafts_step_id_course_steps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_drafts")),
        sa.UniqueConstraint(
            "user_id", "step_id", "block_id", name="uq_code_drafts_user_step_block"
        ),
        schema="lms",
    )
    op.create_index("ix_code_drafts_step_id", "code_drafts", ["step_id"], schema="lms")


def downgrade() -> None:
    """Drop lms.code_drafts."""
    op.drop_index("ix_code_drafts_step_id", "code_drafts", schema="lms")
    op.drop_table("code_drafts", schema="lms")
