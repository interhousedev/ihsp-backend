"""Where rendered page images are remembered (the bytes live in the files module)."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class CachedRender:
    """A stored page image and what is known about it."""

    file_id: UUID
    page_count: int
    width: int
    height: int
    content_type: str
    byte_size: int


class PageRenderCache(Protocol):
    """Deterministic key to stored render."""

    async def get(self, key: str) -> CachedRender | None:
        """The remembered render, or None."""
        ...

    async def put(self, key: str, render: CachedRender) -> None:
        """Remember a render."""
        ...
