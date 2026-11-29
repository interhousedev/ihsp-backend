"""Librarian tool `get_library_overview`: every subject, empty ones included."""

from app.interfaces.mcp.library.tools.common import register_overview
from app.interfaces.mcp.toolkit import ToolKit

SCOPE = "catalogue:read"


def register(kit: ToolKit) -> None:
    """Register `get_library_overview` (all subjects with their item counts)."""
    register_overview(kit, SCOPE, include_empty=True)
