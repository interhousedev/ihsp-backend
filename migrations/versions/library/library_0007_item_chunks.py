"""Library: item chunks for search by meaning (vectors by content hash).

Revision ID: library_0007
Revises: library_0006
Create Date: 2026-11-29 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "library_0007"
down_revision: str | Sequence[str] | None = "library_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `library.item_chunks` and its content hash index."""
    op.create_table(
        "item_chunks",
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("content_hash", sa.CHAR(64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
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
            ["item_id"],
            ["library.items.id"],
            name=op.f("fk_item_chunks_item_id_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("item_id", "ordinal", name=op.f("pk_item_chunks")),
        schema="library",
    )
    op.create_index(
        "ix_item_chunks_content_hash",
        "item_chunks",
        ["content_hash"],
        schema="library",
    )


def downgrade() -> None:
    """Drop the table."""
    op.drop_index(
        "ix_item_chunks_content_hash", table_name="item_chunks", schema="library"
    )
    op.drop_table("item_chunks", schema="library")
