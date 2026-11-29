"""Task library.index_item_semantics: chunk and embed one item for search by meaning."""

from uuid import UUID

from app.interfaces.jobs.broker import broker
from app.interfaces.jobs.context import get_container


@broker.task(
    task_name="library.index_item_semantics", retry_on_error=True, max_retries=3
)
async def index_item_semantics(item_id: UUID) -> int:
    """Replace the item's chunks and embed the new texts; safe to repeat."""
    return await get_container().library.search.index_item.execute(item_id)
