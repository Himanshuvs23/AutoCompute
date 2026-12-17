"""Persistence factories: in-memory in dev, Postgres in production."""

from __future__ import annotations

from app.config import Settings, get_settings


def get_task_store(settings: Settings | None = None):
    s = settings or get_settings()
    if s.use_in_memory_stores:
        from app.tasks import InMemoryTaskStore

        return InMemoryTaskStore()
    from app.db.session import init_db_sync, make_async_sessionmaker
    from app.db.task_store import PostgresTaskStore

    init_db_sync(s.database_url)
    sessionmaker, _engine = make_async_sessionmaker(s.database_url)
    return PostgresTaskStore(sessionmaker)


def get_user_store(settings: Settings | None = None):
    """None in dev (demo dict auth); PostgresUserStore in production."""
    s = settings or get_settings()
    if s.use_in_memory_stores:
        return None
    from app.db.session import init_db_sync
    from app.db.user_store import PostgresUserStore

    init_db_sync(s.database_url)
    return PostgresUserStore(s.database_url)


__all__ = ["get_task_store", "get_user_store"]
