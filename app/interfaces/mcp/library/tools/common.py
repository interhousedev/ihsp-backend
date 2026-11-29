"""Shared pieces of the library and librarian tools: lazy access to the library.

How to add a tool (both servers work the same way):

1. Add a module under `app/interfaces/mcp/library/tools/` (readers) or
   `app/interfaces/mcp/librarian/tools/` (librarians) with a `register(kit)`:

       SCOPE = "books:search"

       def register(kit: ToolKit) -> None:
           lib = lazy_library(kit)

           @kit.tool(SCOPE, limit=SEARCH_LIMIT, log=LogSpec(keep=("limit",)))
           async def search_books(query: str, limit: int = 10) -> dict[str, Any]:
               # The first docstring line becomes the catalog summary.
               views = await lib.catalogue.list_items.execute(current_actor(), ...)
               return mark_untrusted({...}, "items[].title")

   Writes pass `read_only=False` (plus `destructive=True` for deletes) and
   `limit=WRITE_LIMIT`; `roles=` narrows a tool below the server roles.
2. Name the tool under its scope in `SCOPE_CATALOG["library"]` or
   `SCOPE_CATALOG["librarian"]` (`app/shared/mcp_scopes.py`).
3. Append the module to `TOOL_MODULES` of that server's `tools/__init__.py`.

`lib` proxies `LibraryServices` (`catalogue`, `taxonomy`, `materials`, `reader`,
`external`, `bridge`, `core`); the use cases enforce visibility and the librarian
rules themselves, exactly as for the HTTP routes.
"""

from typing import Any

from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.toolkit import ToolKit


def library(kit: ToolKit) -> Any:  # LibraryServices; deps keep it untyped
    """The library services; call it inside a tool body, never at register time.

    `deps.library` is unset when the server is built without the library module
    (tests, processes without it), so it is resolved per call.
    """
    lib = kit.deps.library
    if lib is None:
        raise RuntimeError("the library module is not wired into the MCP server")
    return lib


class _LazyLibrary:
    """Resolves every attribute through `library` at the moment it is used."""

    def __init__(self, kit: ToolKit) -> None:
        self._kit = kit

    def __getattr__(self, name: str) -> Any:  # one of the LibraryServices fields
        return getattr(library(self._kit), name)


def lazy_library(kit: ToolKit) -> Any:  # proxies LibraryServices
    """A register-time alias of `library(kit)` that still resolves per call."""
    return _LazyLibrary(kit)


def register_overview(kit: ToolKit, scope: str, *, include_empty: bool) -> None:
    """Register `get_library_overview`: subjects and how many items each holds."""
    lib = lazy_library(kit)

    @kit.tool(scope)
    async def get_library_overview() -> dict[str, Any]:
        """Library subjects with their number of items."""
        views = await lib.catalogue.list_subjects.execute(
            current_actor(), include_empty=include_empty, accept_language=None
        )
        subjects = [
            {
                "id": str(view.id),
                "name": view.name,
                "code": view.code,
                "parent_id": str(view.parent_id) if view.parent_id else None,
                "item_count": view.item_count,
            }
            for view in views
        ]
        return {"subjects": subjects}
