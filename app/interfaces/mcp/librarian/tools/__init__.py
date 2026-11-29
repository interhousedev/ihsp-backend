"""One module per family of librarian tools.

`lazy_library` and how to add a tool: `app.interfaces.mcp.library.tools.common`.
"""

from app.interfaces.mcp.librarian.tools import (
    books,
    external,
    moderation,
    overview,
    semantic,
    taxonomy,
)

TOOL_MODULES = (overview, books, taxonomy, moderation, external, semantic)
