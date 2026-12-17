"""Initialize the AutoCompute Postgres schema + seed the demo user.

Usage (from repo root, with DATABASE_URL set in .env or the environment):
    .venv/bin/python services/api/scripts/init_db.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packages" / "protocol" / "python"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.db.session import init_db_sync
from app.db.user_store import PostgresUserStore


def main() -> int:
    settings = get_settings()
    if settings.use_in_memory_stores and not settings.database_url:
        print("DATABASE_URL is not configured", file=sys.stderr)
        return 1
    init_db_sync(settings.database_url)
    store = PostgresUserStore(settings.database_url)
    user = store.ensure_demo_user()
    print(f"tables ready; demo user: {user['email']} (id={user['id']})")
    print("demo password: demo-password-123 (dev only — change in production)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
