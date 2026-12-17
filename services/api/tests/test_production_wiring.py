"""Production-wiring tests: checkpointer factory, rate limiter, audit log."""

from langgraph.checkpoint.memory import MemorySaver

from app.agent.checkpointer import build_graph_with_settings, get_checkpointer
from app.audit import InMemoryAuditLog
from app.config import Settings
from app.security.ratelimit import InMemoryRateLimiter, get_rate_limiter


def test_in_memory_checkpointer_in_dev():
    s = Settings(_env_file=None, use_in_memory_stores=True)
    assert isinstance(get_checkpointer(s), MemorySaver)


def test_postgres_checkpointer_falls_back_when_unreachable():
    s = Settings(
        _env_file=None,
        use_in_memory_stores=False,
        database_url="postgresql+asyncpg://u:p@127.0.0.1:1/autocompute",
    )
    assert isinstance(get_checkpointer(s), MemorySaver)


def test_graph_builds_with_settings_checkpointer():
    s = Settings(_env_file=None, use_in_memory_stores=True)
    graph = build_graph_with_settings(s)
    assert graph is not None


async def test_async_checkpointer_in_memory():
    from app.agent.checkpointer import get_async_checkpointer

    s = Settings(_env_file=None, use_in_memory_stores=True)
    saver = await get_async_checkpointer(s)
    assert isinstance(saver, MemorySaver)


def test_in_memory_rate_limiter_blocks_after_limit():
    lim = InMemoryRateLimiter(limit=3, window=60.0)
    assert [lim.allow("1.2.3.4") for _ in range(3)] == [True, True, True]
    assert lim.allow("1.2.3.4") is False
    assert lim.allow("9.9.9.9") is True


def test_rate_limiter_factory_dev_returns_in_memory():
    s = Settings(_env_file=None, use_in_memory_stores=True)
    assert isinstance(get_rate_limiter(s), InMemoryRateLimiter)


def test_audit_log_redacts_and_scopes():
    log = InMemoryAuditLog()
    e = log.record(user_id="u1", event="auth.login_success", detail="key sk-supersecret99")
    assert "sk-supersecret" not in e.detail
    log.record(user_id="u2", event="task.created", task_id="t1")
    assert [x.event for x in log.list_for_user("u1")] == ["auth.login_success"]
    assert len(log.list_for_user("u2")) == 1
