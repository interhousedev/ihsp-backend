"""Completion of the ecosystem welcome tour.

Revision ID: onboarding_0002
Revises: onboarding_0001
Create Date: 2026-11-30 12:00:00.000000

A nullable column: every existing user has not finished the tour yet.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "onboarding_0002"
down_revision: str | Sequence[str] | None = "onboarding_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the column."""
    op.add_column(
        "onboarding_progress",
        sa.Column("welcome_completed_at", sa.DateTime(timezone=True), nullable=True),
        schema="onboarding",
    )


def downgrade() -> None:
    """Drop the column."""
    op.drop_column("onboarding_progress", "welcome_completed_at", schema="onboarding")
