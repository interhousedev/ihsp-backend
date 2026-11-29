"""RecentJobs on Redis: SET NX with an expiry, one key per deduplicated job."""

from redis.asyncio import Redis


class RedisRecentJobs:
    """Job ids under `recent_job:<key>`; the key expires by itself."""

    def __init__(self, redis: Redis) -> None:
        """Store the Redis client."""
        self.redis = redis

    async def claim(self, key: str, job_id: str, ttl_seconds: int) -> str | None:
        """Store ``job_id`` unless a job holds the key; return that job's id."""
        full_key = f"recent_job:{key}"
        if await self.redis.set(full_key, job_id, nx=True, ex=ttl_seconds):
            return None
        return await self.get(key) or job_id

    async def get(self, key: str) -> str | None:
        """Return the job id holding the key, if any."""
        value = await self.redis.get(f"recent_job:{key}")
        if value is None:
            return None
        return value.decode() if isinstance(value, bytes) else str(value)
