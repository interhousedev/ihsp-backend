"""The library MCP server at `/mcp/library`: every signed-in person finds and reads.

Built like every role server (Hydra and connector tokens, the catalog tool list).
The library use cases decide what each caller may see, as on the HTTP routes.
"""

from app.interfaces.mcp.catalog import CatalogMcp
from app.interfaces.mcp.deps import McpDeps
from app.interfaces.mcp.factory import finish_catalog, make_toolkit
from app.interfaces.mcp.library.tools import TOOL_MODULES
from app.shared.brand import current_brand

from mcp.server.fastmcp import FastMCP

PINNED = ["get_library_overview"]


def build_library_server(deps: McpDeps) -> FastMCP:
    """Create the library server with its reader tools."""
    kit = make_toolkit(
        deps,
        "library",
        title=f"{current_brand().name} Library",
        instructions_key="mcp-instructions-library",
        cls=CatalogMcp,
    )
    for module in TOOL_MODULES:
        module.register(kit)
    finish_catalog(kit, "library", PINNED)
    return kit.mcp
