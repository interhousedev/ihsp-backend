"""Connectors may name the library and librarian MCP servers.

Both names fit the VARCHAR(9) column; only the CHECK gains them.

Revision ID: identity_0021
Revises: identity_0020
Create Date: 2026-11-29 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "identity_0021"
down_revision: str | Sequence[str] | None = "identity_0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# op.f() marks the name final (the naming convention must not prefix it again).
_NAME = "ck_mcp_connectors_server"
_OLD = "server IN ('student', 'lms', 'admin', 'teacher', 'app', 'admission')"
_NEW = (
    "server IN ('student', 'lms', 'admin', 'teacher', 'app', 'admission', "
    "'library', 'librarian')"
)


def upgrade() -> None:
    """Recreate the CHECK with the library and librarian servers."""
    op.drop_constraint(op.f(_NAME), "mcp_connectors", schema="id", type_="check")
    op.create_check_constraint(op.f(_NAME), "mcp_connectors", _NEW, schema="id")


def downgrade() -> None:
    """Back to six servers; library and librarian connectors are removed first."""
    op.execute("DELETE FROM id.mcp_connectors WHERE server IN ('library', 'librarian')")
    op.drop_constraint(op.f(_NAME), "mcp_connectors", schema="id", type_="check")
    op.create_check_constraint(op.f(_NAME), "mcp_connectors", _OLD, schema="id")
