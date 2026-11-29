"""The librarian MCP server at `/mcp/librarian`: librarians and administrators.

Built like every role server (Hydra and connector tokens, the catalog tool list).
It offers what the librarian pages do: books and files, reading lists,
collections, topics, subjects, the external catalogue, moderation and statistics.
"""

from app.interfaces.mcp.catalog import CatalogMcp
from app.interfaces.mcp.deps import McpDeps
from app.interfaces.mcp.factory import finish_catalog, make_toolkit
from app.interfaces.mcp.librarian.tools import TOOL_MODULES
from app.shared.brand import current_brand

from mcp.server.fastmcp import FastMCP

PINNED = ["get_library_overview"]


def build_librarian_server(deps: McpDeps) -> FastMCP:
    """Create the librarian server with its catalogue tools."""
    kit = make_toolkit(
        deps,
        "librarian",
        title=f"{current_brand().name} Librarian",
        instructions_key="mcp-instructions-librarian",
        cls=CatalogMcp,
    )
    for module in TOOL_MODULES:
        module.register(kit)
    finish_catalog(kit, "librarian", PINNED)
    return kit.mcp
