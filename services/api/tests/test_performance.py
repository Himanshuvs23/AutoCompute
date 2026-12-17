"""Performance/scalability tests: cache TTL/LRU, rate-limit categories, shared pools."""

import asyncio

from fastapi.testclient import TestClient

from app.cache import InMemoryCache
from app.db.session import make_sync_engine
from app.main import create_app
from app.security.ratelimit import RATE_CATEGORIES, classify_rate_limit


def test_cache_ttl_expiry():
    async def run():
        cache = InMemoryCache()
        await cache.set("k", {"v": 1}, ttl_seconds=0.05)
        assert await cache.get("k") == {"v": 1}
        await asyncio.sleep(0.08)
        assert await cache.get("k") is None

    asyncio.run(run())


def test_cache_lru_eviction_and_copy_isolation():
    async def run():
        cache = InMemoryCache(max_entries=2)
        await cache.set("a", [1], ttl_seconds=60)
        await cache.set("b", [2], ttl_seconds=60)
        _ = await cache.get("a")  # touch -> b is now LRU
        await cache.set("c", [3], ttl_seconds=60)
        assert await cache.get("b") is None
        got = await cache.get("a")
        got.append(99)  # mutating the copy must not corrupt the cache
        assert await cache.get("a") == [1]

    asyncio.run(run())


def test_rate_limit_categories():
    assert classify_rate_limit("POST", "/api/auth/login") == "auth"
    assert classify_rate_limit("POST", "/api/tasks") == "tasks"
    assert classify_rate_limit("GET", "/api/tasks") == "api"
    assert classify_rate_limit("GET", "/health") is None
    assert RATE_CATEGORIES["auth"] == (10, 60.0)
    assert RATE_CATEGORIES["tasks"][0] < RATE_CATEGORIES["api"][0]


def test_shared_sync_engine_per_dsn():
    url = "postgresql://u:p@127.0.0.1:5432/autocompute_perf_test"
    first = make_sync_engine(url)
    second = make_sync_engine(url)
    assert first is second  # one pool per DSN per process


def test_task_creation_rate_limit_returns_429():
    with TestClient(create_app()) as client:
        login = client.post("/api/auth/login", json={
            "email": "demo@autocompute.local", "password": "demo-password-123"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        statuses = []
        for _ in range(21):
            r = client.post("/api/tasks", json={"goal": "calculate 1+1"}, headers=headers)
            statuses.append(r.status_code)
        assert statuses[:20] == [201] * 20
        assert statuses[20] == 429


def test_redis_limiter_fails_open_when_redis_down():
    from app.security.ratelimit import RedisRateLimiter

    async def run():
        limiter = RedisRateLimiter(redis_url="redis://127.0.0.1:6399/0", limit=2, window_seconds=60)
        assert await limiter.allow_async("k") is True
        assert await limiter.allow_async("k") is True
        assert await limiter.allow_async("k") is False  # in-memory fallback enforced the limit

    asyncio.run(run())
