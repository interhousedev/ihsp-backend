"""Rename the `language` key of code blocks to `runtime` in drafts and revisions.

Revision ID: lms_0016_code_runtime
Revises: lms_0015_ai_review_user
Create Date: 2026-11-29 16:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "lms_0016_code_runtime"
down_revision: str | Sequence[str] | None = "lms_0015_ai_review_user"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TARGETS = (("course_steps", "draft"), ("step_revisions", "content"))


def _rename(table: str, column: str, old: str, new: str) -> str:
    """SQL that renames a key of every code block; rows without it are untouched."""
    return f"""
        UPDATE lms.{table} AS t
        SET {column} = jsonb_set(
            t.{column},
            '{{blocks}}',
            (
                SELECT jsonb_agg(
                    CASE
                        WHEN b.value->>'type' = 'code' AND b.value ? '{old}'
                        THEN (b.value - '{old}')
                            || jsonb_build_object('{new}', b.value->'{old}')
                        ELSE b.value
                    END
                    ORDER BY b.ordinality
                )
                FROM jsonb_array_elements(t.{column}->'blocks')
                    WITH ORDINALITY AS b(value, ordinality)
            )
        )
        WHERE jsonb_typeof(t.{column}->'blocks') = 'array'
          AND EXISTS (
              SELECT 1
              FROM jsonb_array_elements(t.{column}->'blocks') AS e(value)
              WHERE e.value->>'type' = 'code' AND e.value ? '{old}'
          )
    """


def upgrade() -> None:
    """Rename language -> runtime (idempotent: renamed rows no longer match)."""
    for table, column in _TARGETS:
        op.execute(_rename(table, column, "language", "runtime"))


def downgrade() -> None:
    """Rename runtime -> language."""
    for table, column in _TARGETS:
        op.execute(_rename(table, column, "runtime", "language"))
