"""DSN normalization helpers.

The configured `DATABASE_URL` may be a Neon/libpq-style URL
(`postgresql://...?sslmode=require&channel_binding=require`). Different
drivers accept different parameters:

- asyncpg (SQLAlchemy async): wants `ssl=require`, rejects `channel_binding`
- psycopg 3 (sync + LangGraph PostgresSaver): accepts libpq params as-is
"""

from __future__ import annotations

import urllib.parse


def _rebuild(parts: urllib.parse.ParseResult, query: dict[str, str]) -> str:
    return urllib.parse.urlunparse(parts._replace(query=urllib.parse.urlencode(query)))


def async_dsn(database_url: str) -> str:
    parts = urllib.parse.urlparse(database_url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    query.pop("channel_binding", None)
    if "sslmode" in query:
        query["ssl"] = query.pop("sslmode")
    scheme = parts.scheme
    if scheme in {"postgresql", "postgres"}:
        scheme = "postgresql+asyncpg"
    return _rebuild(parts._replace(scheme=scheme), query)


def sync_dsn(database_url: str) -> str:
    parts = urllib.parse.urlparse(database_url)
    scheme = parts.scheme.replace("+asyncpg", "").replace("+psycopg", "")
    if scheme == "postgres":
        scheme = "postgresql"
    return _rebuild(parts._replace(scheme=scheme), dict(urllib.parse.parse_qsl(parts.query)))
