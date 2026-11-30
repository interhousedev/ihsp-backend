"""Add academic.groups.homeroom and students_hidden (groups directory).

Revision ID: academic_0021
Revises: academic_0020
Create Date: 2026-11-30 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "academic_0021"
down_revision: str | Sequence[str] | None = "academic_0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the homeroom and the roster visibility flag."""
    op.add_column(
        "groups", sa.Column("homeroom", sa.String(64), nullable=True), schema="academic"
    )
    op.add_column(
        "groups",
        sa.Column(
            "students_hidden",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        schema="academic",
    )


def downgrade() -> None:
    """Drop both columns."""
    op.drop_column("groups", "students_hidden", schema="academic")
    op.drop_column("groups", "homeroom", schema="academic")
