"""Async cache abstraction: Redis in production, in-memory in dev/tests.

Used for settings responses, provider catalog, and short-TTL task lists.
Cache failures must never break requests — callers treat a miss as
"load from source". Keys are always scoped (`settings:<user_id>`, …).
"""

from __future__ import annotations

import asyncio
import copy
import logging
import time
from collections import OrderedDict

log = logging.getLogger("autocompute.cache")


class InMemoryCache:
    """TTL + LRU-bounded in-process cache."""

    def __init__(self, max_entries: int = 2048) -> None:
        self._max = max_entries
        self._store: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self._lock = asyncio.Lock()

    async def get(self, key: str):
        async with self._lock:
            item = self._store.get(key)
            if item is None:
                return None
            expires_at, value = item
            if expires_at < time.monotonic():
                del self._store[key]
                return None
            self._store.move_to_end(key)
            return copy.deepcopy(value)

    async def set(self, key: str, value, ttl_seconds: float) -> None:
        async with self._lock:
            self._store[key] = (time.monotonic() + ttl_seconds, copy.deepcopy(value))
            self._store.move_to_end(key)
            while len(self._store) > self._max:
                self._store.popitem(last=False)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._store.pop(key, None)


class RedisCache:
    """Async Redis cache (values must be JSON-serialisable)."""

    def __init__(self, redis_url: str) -> None:
        self._url = redis_url
        self._client = None

    def _get_client(self):
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(self._url, decode_responses=True)
        return self._client

    async def get(self, key: str):
        import json

        raw = await self._get_client().get(key)
        return json.loads(raw) if raw is not None else None

    async def set(self, key: str, value, ttl_seconds: float) -> None:
        import json

        await self._get_client().set(key, json.dumps(value), ex=max(1, int(ttl_seconds)))

    async def delete(self, key: str) -> None:
        await self._get_client().delete(key)


_cache_instance = None


def get_cache():
    """Redis when configured + available, in-memory otherwise (cached)."""
    global _cache_instance
    if _cache_instance is not None:
        return _cache_instance
    from app.config import get_settings

    settings = get_settings()
    if settings.use_in_memory_stores:
        _cache_instance = InMemoryCache()
        return _cache_instance
    try:
        import redis.asyncio  # noqa: F401

        _cache_instance = RedisCache(settings.redis_url)
        log.info("cache: Redis (%s)", settings.redis_url.split("@")[-1])
    except Exception as exc:  # noqa: BLE001
        log.warning("cache: Redis unavailable (%s), using in-memory", exc)
        _cache_instance = InMemoryCache()
    return _cache_instance


async def cache_get(key: str):
    try:
        return await get_cache().get(key)
    except Exception as exc:  # noqa: BLE001
        log.debug("cache get failed for %s: %s", key, exc)
        return None


async def cache_set(key: str, value, ttl_seconds: float) -> None:
    try:
        await get_cache().set(key, value, ttl_seconds)
    except Exception as exc:  # noqa: BLE001
        log.debug("cache set failed for %s: %s", key, exc)


async def cache_delete(key: str) -> None:
    try:
        await get_cache().delete(key)
    except Exception as exc:  # noqa: BLE001
        log.debug("cache delete failed for %s: %s", key, exc)
