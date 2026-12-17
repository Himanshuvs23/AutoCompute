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
    _fallback: object = field(default=None, repr=False)

    def _get_client(self):
        if self._client is None:
            import redis.asyncio as aioredis  # prod extra

            self._client = aioredis.from_url(self.redis_url, decode_responses=True)
        return self._client

    async def allow_async(self, key: str) -> bool:
        try:
            client = self._get_client()
            redis_key = f"ratelimit:{key}"
            count = await client.incr(redis_key)  # type: ignore[attr-defined]
            if count == 1:
                await client.expire(redis_key, self.window_seconds)  # type: ignore[attr-defined]
            return int(count) <= self.limit
        except Exception as exc:  # noqa: BLE001 - fail open to in-memory, never 500 the request
            log.warning("Redis rate limiter unavailable (%s); falling back to in-memory", exc)
            if self._fallback is None:
                self._fallback = InMemoryRateLimiter(limit=self.limit, window=float(self.window_seconds))
            return self._fallback.allow(key)

    def allow(self, key: str) -> bool:
        # Sync bridge for the existing call sites; prefer allow_async in
        # async handlers (main.py does).
        return asyncio.get_event_loop_policy().get_loop().run_until_complete(self.allow_async(key))


def get_rate_limiter(settings=None, *, limit: int = 10, window: float = 60.0):
    from app.config import get_settings

    s = settings or get_settings()
    if s.use_in_memory_stores:
        return InMemoryRateLimiter(limit=limit, window=window)
    try:
        import redis.asyncio  # noqa: F401

        return RedisRateLimiter(redis_url=s.redis_url, limit=limit, window_seconds=int(window))
    except Exception as exc:  # noqa: BLE001
        log.warning("Redis rate limiter unavailable, using in-memory: %s", exc)
        return InMemoryRateLimiter(limit=limit, window=window)


# Category budgets (per minute): strict on auth (credential stuffing),
# moderate on task creation (each spawns a LangGraph run), generous API-wide.
RATE_CATEGORIES: dict[str, tuple[int, float]] = {
    "auth": (10, 60.0),
    "tasks": (20, 60.0),
    "api": (120, 60.0),
}


def classify_rate_limit(method: str, path: str) -> str | None:
    if path.startswith("/api/auth/"):
        return "auth"
    if method.upper() == "POST" and path.rstrip("/") == "/api/tasks":
        return "tasks"
    if path.startswith("/api/"):
        return "api"
    return None


def make_category_limiters(settings=None) -> dict[str, object]:
    return {
        name: get_rate_limiter(settings, limit=limit, window=window)
        for name, (limit, window) in RATE_CATEGORIES.items()
    }
