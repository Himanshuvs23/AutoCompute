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


def build_graph_with_settings(settings=None):
    """Graph wired with the configured checkpointer (used by the API)."""
    global _graph_cache
    if _graph_cache is None:
        from app.agent.graph import build_graph

        _graph_cache = build_graph(get_checkpointer(settings))
    return _graph_cache
