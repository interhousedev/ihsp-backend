"""Redis index of rendered pages: key to the stored image file; outages just miss."""

import json
from uuid import UUID

from app.modules.library.ports.page_render_cache import CachedRender
from app.shared.redis_util import text, wait

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = structlog.get_logger(__name__)

KEY_TTL_SECONDS = 6 * 24 * 3600


class RedisPageRenderCache:
    """`library:page-render:{key}` holds the render as JSON."""

    def __init__(self, redis: Redis) -> None:
        """Store the client."""
        self.redis = redis

    async def get(self, key: str) -> CachedRender | None:
        """The remembered render, or None."""
        try:
            raw = await wait(self.redis.get(f"library:page-render:{key}"))
        except RedisError:
            log.warning("library_page_render_cache_failed")
            return None
        if raw is None:
            return None
        data = json.loads(text(raw))
        return CachedRender(
            file_id=UUID(data["file_id"]),
            page_count=data["page_count"],
            width=data["width"],
            height=data["height"],
            content_type=data["content_type"],
            byte_size=data["byte_size"],
        )

    async def put(self, key: str, render: CachedRender) -> None:
        """Remember a render for six days."""
        data = {
            "file_id": str(render.file_id),
            "page_count": render.page_count,
            "width": render.width,
            "height": render.height,
            "content_type": render.content_type,
            "byte_size": render.byte_size,
        }
        try:
            await wait(
                self.redis.set(
                    f"library:page-render:{key}", json.dumps(data), ex=KEY_TTL_SECONDS
                )
            )
        except RedisError:
            log.warning("library_page_render_cache_failed")
