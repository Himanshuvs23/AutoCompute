"""Rate limiting with a shared-store seam.

Dev: in-process token buckets. Production: Redis-backed counters so the
limit is global across API pods instead of `limit x instances`.
The Redis limiter is lazily imported (the `redis` package is a prod
extra); if unavailable the factory falls back to in-memory with a warning.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

log = logging.getLogger("autocompute.ratelimit")


class InMemoryRateLimiter:
    def __init__(self, limit: int = 10, window: float = 60.0) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        hits = [t for t in self._hits.get(key, []) if now - t < self.window]
        if len(hits) >= self.limit:
            self._hits[key] = hits
            return False
        hits.append(now)
        self._hits[key] = hits
        return True


@dataclass
class RedisRateLimiter:
    """Fixed-window counter in Redis (INCR + EXPIRE on first hit)."""

    redis_url: str
    limit: int = 10
    window_seconds: int = 60
    _client: object = field(default=None, repr=False)

    def _get_client(self):
        if self._client is None:
            import redis.asyncio as aioredis  # prod extra

            self._client = aioredis.from_url(self.redis_url, decode_responses=True)
        return self._client

    async def allow_async(self, key: str) -> bool:
        client = self._get_client()
        redis_key = f"ratelimit:{key}"
        count = await client.incr(redis_key)  # type: ignore[attr-defined]
        if count == 1:
            await client.expire(redis_key, self.window_seconds)  # type: ignore[attr-defined]
        return int(count) <= self.limit

    def allow(self, key: str) -> bool:
        # Sync bridge for the existing call sites; prefer allow_async in
        # async handlers (main.py does).
        return asyncio.get_event_loop_policy().get_loop().run_until_complete(self.allow_async(key))


def get_rate_limiter(settings=None) -> InMemoryRateLimiter | RedisRateLimiter:
    from app.config import get_settings

    s = settings or get_settings()
    if s.use_in_memory_stores:
        return InMemoryRateLimiter(limit=10, window=60.0)
    try:
        import redis.asyncio  # noqa: F401

        return RedisRateLimiter(redis_url=s.redis_url, limit=10, window_seconds=60)
    except Exception as exc:  # noqa: BLE001
        log.warning("Redis rate limiter unavailable, using in-memory: %s", exc)
        return InMemoryRateLimiter(limit=10, window=60.0)
