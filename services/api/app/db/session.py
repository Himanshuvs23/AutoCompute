"""Engine/session factories with shared pools.

One engine per DSN per process (all stores share it — previously every
store created its own pool, multiplying connections against Neon).
Pool sizing guide: `pods × pool_size` must stay under the database's
connection budget; the Neon *pooler* endpoint already multiplexes, so
modest pools here are correct. Recycle guards against stale pooler
connections; pre-ping detects dead connections before checkout.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.dsn import async_dsn, sync_dsn
from app.db.models import Base

_sync_engines: dict[str, object] = {}
_async_engines: dict[str, object] = {}


def make_async_sessionmaker(database_url: str):
    key = async_dsn(database_url)
    engine = _async_engines.get(key)
    if engine is None:
        engine = create_async_engine(
            key,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            pool_recycle=1800,
            pool_timeout=30,
            connect_args={"timeout": 15},
        )
        _async_engines[key] = engine
    return async_sessionmaker(engine, expire_on_commit=False), engine


def make_sync_engine(database_url: str):
    key = sync_dsn(database_url)
    engine = _sync_engines.get(key)
    if engine is None:
        engine = create_engine(
            key,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            pool_recycle=1800,
            pool_timeout=30,
            connect_args={"connect_timeout": 15} if key.startswith("postgresql") else {},
        )
        _sync_engines[key] = engine
    return engine


def init_db_sync(database_url: str) -> None:
    """Create all application tables if they do not exist (idempotent).

    Also applies additive column migrations (IF NOT EXISTS) so existing
    Neon deployments pick up new columns without a migration framework.
    """
    from sqlalchemy import text

    engine = make_sync_engine(database_url)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:  # type: ignore[attr-defined]
        conn.execute(text("ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS base_url TEXT"))
