"""One module per family of library reader tools; see `common` for how to add one."""

from app.interfaces.mcp.library.tools import books, discover, me, overview, reading

TOOL_MODULES = (overview, books, reading, me, discover)
