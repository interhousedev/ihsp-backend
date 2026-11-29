"""Library tool `get_library_overview`: the subjects a reader can browse."""

from app.interfaces.mcp.library.tools.common import register_overview
from app.interfaces.mcp.toolkit import ToolKit

SCOPE = "books:read"


def register(kit: ToolKit) -> None:
    """Register `get_library_overview` (subjects with visible items only)."""
    register_overview(kit, SCOPE, include_empty=False)
