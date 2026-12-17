"""Engine/session factories (async for tasks/users, sync for memory/audit/checkpointer-adjacent stores)."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.dsn import async_dsn, sync_dsn
from app.db.models import Base


def make_async_sessionmaker(database_url: str):
    engine = create_async_engine(async_dsn(database_url), pool_pre_ping=True,
                                   connect_args={"timeout": 15})
    return async_sessionmaker(engine, expire_on_commit=False), engine


def make_sync_engine(database_url: str):
    return create_engine(sync_dsn(database_url), pool_pre_ping=True,
                       connect_args={"connect_timeout": 15})


def init_db_sync(database_url: str) -> None:
    """Create all application tables if they do not exist (idempotent).

    Also applies additive column migrations (IF NOT EXISTS) so existing
    Neon deployments pick up new columns without a migration framework.
    """
    from sqlalchemy import text

    engine = make_sync_engine(database_url)
    try:
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS base_url TEXT"))
    finally:
        engine.dispose()
