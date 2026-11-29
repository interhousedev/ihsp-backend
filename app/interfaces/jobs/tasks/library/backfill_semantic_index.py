"""Task library.backfill_semantic_index: queue indexing of new and changed items."""

from app.interfaces.jobs.broker import broker
from app.interfaces.jobs.context import get_container


@broker.task(task_name="library.backfill_semantic_index", retry_on_error=False)
async def backfill_semantic_index(limit: int = 1000) -> int:
    """Queue `library.index_item_semantics` for up to `limit` items; safe to repeat."""
    return await get_container().library.search.backfill.execute(limit=limit)
