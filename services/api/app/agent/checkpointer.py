"""LangGraph checkpointer factory.

- Dev (`USE_IN_MEMORY_STORES=true`): `MemorySaver` (process-local).
- Production: Postgres-backed saver (durable interrupts across restarts
  and pods). The DSN is derived from `DATABASE_URL`; if Postgres is
  unreachable we fall back to memory with a loud warning rather than
  crashing the gateway — swap in your managed PG and the same code path
  becomes durable with zero changes.
"""

from __future__ import annotations

import logging
from contextlib import ExitStack

from langgraph.checkpoint.memory import MemorySaver

log = logging.getLogger("autocompute.checkpointer")

_stack = ExitStack()


def _sync_pg_dsn(database_url: str) -> str:
    # psycopg (used by langgraph-checkpoint-postgres) wants a plain DSN.
    dsn = database_url
    for prefix in ("postgresql+asyncpg://", "postgres+asyncpg://", "postgresql+psycopg://"):
        if dsn.startswith(prefix):
            dsn = "postgresql://" + dsn[len(prefix):]
            break
    return dsn


def get_checkpointer(settings=None):
    from app.config import get_settings

    s = settings or get_settings()
    if s.use_in_memory_stores:
        return MemorySaver()
    try:
        from langgraph.checkpoint.postgres import PostgresSaver

        saver = _stack.enter_context(PostgresSaver.from_conn_string(_sync_pg_dsn(s.database_url)))
        saver.setup()
        log.info("LangGraph Postgres checkpointer ready")
        return saver
    except Exception as exc:  # noqa: BLE001
        log.warning("Postgres checkpointer unavailable, falling back to MemorySaver: %s", exc)
        return MemorySaver()


_graph_cache = None
_async_graph_cache = None
_async_saver_cache = None


def build_graph_with_settings(settings=None):
    """Sync graph wiring (dev/tests use MemorySaver here)."""
    global _graph_cache
    if _graph_cache is None:
        from app.agent.graph import build_graph

        _graph_cache = build_graph(get_checkpointer(settings))
    return _graph_cache


async def get_async_checkpointer(settings=None):
    """Checkpointer for async runs (the API path).

    Production must use `AsyncPostgresSaver`: the sync `PostgresSaver`
    raises NotImplementedError on `aget_tuple` during `ainvoke`.
    Falls back to MemorySaver (loudly) if Postgres is unreachable.
    """
    global _async_saver_cache
    if _async_saver_cache is not None:
        return _async_saver_cache
    from app.config import get_settings

    s = settings or get_settings()
    if s.use_in_memory_stores:
        _async_saver_cache = MemorySaver()
        return _async_saver_cache
    try:
        from contextlib import AsyncExitStack

        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        stack = AsyncExitStack()
        saver = await stack.enter_async_context(
            AsyncPostgresSaver.from_conn_string(_sync_pg_dsn(s.database_url))
        )
        await saver.setup()
        # Keep the stack alive for the process lifetime (module-global).
        globals()["_async_stack"] = stack
        log.info("LangGraph AsyncPostgresSaver ready")
        _async_saver_cache = saver
        return saver
    except Exception as exc:  # noqa: BLE001
        log.warning("AsyncPostgresSaver unavailable, falling back to MemorySaver: %s", exc)
        _async_saver_cache = MemorySaver()
        return _async_saver_cache


async def build_graph_async(settings=None):
    """Graph wired with the async checkpointer (production API path)."""
    global _async_graph_cache
    if _async_graph_cache is None:
        from app.agent.graph import build_graph

        _async_graph_cache = build_graph(await get_async_checkpointer(settings))
    return _async_graph_cache
