"""Runtime asset store: downloaded code runtime versions.

Revision ID: lms_0017_runtime_assets
Revises: lms_0016_code_runtime
Create Date: 2026-11-29 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "lms_0017_runtime_assets"
down_revision: str | Sequence[str] | None = "lms_0016_code_runtime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create lms.runtime_assets."""
    op.create_table(
        "runtime_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("runtime", sa.String(32), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("entry", sa.String(512), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column(
            "bytes_done", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("bytes_total", sa.BigInteger(), nullable=True),
        sa.Column(
            "files",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "active", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("job_token", sa.String(64), nullable=True),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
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
            "kind IN ('file', 'archive')", name=op.f("ck_runtime_assets_kind")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'downloading', 'ready', 'failed')",
            name=op.f("ck_runtime_assets_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runtime_assets")),
        sa.UniqueConstraint("runtime", "version", name="uq_runtime_assets_version"),
        schema="lms",
    )
    op.create_index(
        "uq_runtime_assets_active",
        "runtime_assets",
        ["runtime"],
        unique=True,
        schema="lms",
        postgresql_where=sa.text("active"),
    )


def downgrade() -> None:
    """Drop lms.runtime_assets."""
    op.drop_index("uq_runtime_assets_active", "runtime_assets", schema="lms")
    op.drop_table("runtime_assets", schema="lms")
