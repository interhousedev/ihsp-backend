"""Code drafts keep the picked language and the code per language.

Revision ID: lms_0024_code_draft_sources
Revises: lms_0023_exam_templates
Create Date: 2026-11-30 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "lms_0024_code_draft_sources"
down_revision: str | Sequence[str] | None = "lms_0023_exam_templates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add lms.code_drafts.runtime and lms.code_drafts.sources."""
    op.add_column(
        "code_drafts",
        sa.Column("runtime", sa.String(16), nullable=True),
        schema="lms",
    )
    op.add_column(
        "code_drafts",
        sa.Column("sources", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        schema="lms",
    )


def downgrade() -> None:
    """Drop the two columns."""
    op.drop_column("code_drafts", "sources", schema="lms")
    op.drop_column("code_drafts", "runtime", schema="lms")
