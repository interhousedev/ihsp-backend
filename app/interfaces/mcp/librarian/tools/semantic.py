"""Librarian tools for the semantic search index of the library."""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import WRITE_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.library.tools.common import lazy_library
from app.interfaces.mcp.toolkit import ToolKit

from pydantic import Field

FILES = "files:write"


def register(kit: ToolKit) -> None:
    """Register the reindex tools."""
    lib = lazy_library(kit)

    @kit.tool(FILES, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def reindex_library() -> dict[str, Any]:
        """Start indexing every new or changed book for semantic search."""
        await lib.search.backfill.request(current_actor())
        return {"started": True}

    @kit.tool(FILES, read_only=False, limit=WRITE_LIMIT, log=LogSpec())
    async def reindex_book(
        item_id: Annotated[UUID, Field(description="Book id (from list_books).")],
    ) -> dict[str, Any]:
        """Rebuild the semantic search index of one book now."""
        current_actor()
        chunks = await lib.search.index_item.execute(item_id)
        return {"item_id": str(item_id), "chunks": chunks}
