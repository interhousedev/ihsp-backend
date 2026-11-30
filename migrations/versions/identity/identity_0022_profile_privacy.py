"""Students' profile privacy and discovery choices.

Revision ID: identity_0022
Revises: identity_0021
Create Date: 2026-12-10 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "identity_0022"
down_revision: str | Sequence[str] | None = "identity_0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the table; a student without a row has the defaults."""
    op.create_table(
        "profile_privacy",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "show_photo", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column(
            "show_certificates",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column(
            "show_courses", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column(
            "show_badges", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column(
            "discoverable", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("interests", sa.Text(), server_default="", nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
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
            ["user_id"],
            ["id.users.id"],
            name=op.f("fk_profile_privacy_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_profile_privacy")),
        schema="id",
    )


def downgrade() -> None:
    """Drop the table."""
    op.drop_table("profile_privacy", schema="id")
