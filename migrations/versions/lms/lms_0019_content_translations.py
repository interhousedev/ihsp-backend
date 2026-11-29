"""Translations of course content and the course translation languages.

Revision ID: lms_0019_content_translations
Revises: lms_0018_code_drafts
Create Date: 2026-11-29 21:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "lms_0019_content_translations"
down_revision: str | Sequence[str] | None = "lms_0018_code_drafts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create lms.content_translations and add lms.courses.languages."""
    op.add_column(
        "courses",
        sa.Column(
            "languages",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        schema="lms",
    )
    op.create_table(
        "content_translations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("entity_kind", sa.String(16), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False),
        sa.Column("field_path", sa.String(255), nullable=False),
        sa.Column("lang", sa.String(8), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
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
            "entity_kind IN ('course', 'section', 'module', 'step')",
            name=op.f("ck_content_translations_entity_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'reviewed')",
            name=op.f("ck_content_translations_status"),
        ),
        sa.CheckConstraint(
            "origin IN ('ai', 'human')", name=op.f("ck_content_translations_origin")
        ),
        sa.CheckConstraint(
            "lang IN ('uz', 'ru', 'en')", name=op.f("ck_content_translations_lang")
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["lms.courses.id"],
            name=op.f("fk_content_translations_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_content_translations")),
        sa.UniqueConstraint(
            "course_id",
            "entity_kind",
            "entity_id",
            "field_path",
            "lang",
            name="uq_content_translations_field_lang",
        ),
        schema="lms",
    )
    op.create_index(
        "ix_content_translations_course_lang",
        "content_translations",
        ["course_id", "lang"],
        schema="lms",
    )


def downgrade() -> None:
    """Drop lms.content_translations and lms.courses.languages."""
    op.drop_index(
        "ix_content_translations_course_lang", "content_translations", schema="lms"
    )
    op.drop_table("content_translations", schema="lms")
    op.drop_column("courses", "languages", schema="lms")
