"""Durable idempotency keys of the MCP authoring tools.

Revision ID: lms_0021_mcp_idempotency
Revises: lms_0020_text_html
Create Date: 2026-11-29 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "lms_0021_mcp_idempotency"
down_revision: str | Sequence[str] | None = "lms_0020_text_html"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create lms.mcp_idempotency."""
    op.create_table(
        "mcp_idempotency",
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("actor", sa.Uuid(), nullable=False),
        sa.Column("step_id", sa.Uuid(), nullable=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("response", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
            name=op.f("fk_mcp_idempotency_step_id_course_steps"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("key", "actor", name=op.f("pk_mcp_idempotency")),
        schema="lms",
    )
    op.create_index(
        "ix_mcp_idempotency_step_id",
        "mcp_idempotency",
        ["step_id"],
        schema="lms",
    )


def downgrade() -> None:
    """Drop lms.mcp_idempotency."""
    op.drop_index("ix_mcp_idempotency_step_id", "mcp_idempotency", schema="lms")
    op.drop_table("mcp_idempotency", schema="lms")
