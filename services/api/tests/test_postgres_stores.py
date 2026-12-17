"""Live-Postgres store tests — opt-in only.

Set AUTOCOMPUTE_TEST_DATABASE_URL to a disposable database to run:
    AUTOCOMPUTE_TEST_DATABASE_URL=postgresql://... pytest services/api/tests/test_postgres_stores.py
Skipped in normal CI (no external DB credentials there).
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy.orm import Session

from app.db.models import TaskRow
from app.db.session import init_db_sync, make_async_sessionmaker, make_sync_engine
from app.db.task_store import PostgresTaskStore
from app.db.user_store import PostgresUserStore

URL = os.environ.get("AUTOCOMPUTE_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(not URL, reason="AUTOCOMPUTE_TEST_DATABASE_URL not set")


@pytest.fixture(scope="module", autouse=True)
def _schema():
    init_db_sync(URL)


async def test_task_store_roundtrip():
    email = f"test-{uuid.uuid4().hex[:8]}@example.local"
    users = PostgresUserStore(URL)
    user = users.create_user(email, "test-password-123")
    assert user is not None
    try:
        sessionmaker, _engine = make_async_sessionmaker(URL)
        store = PostgresTaskStore(sessionmaker)
        rec = await store.create(user_id=user["id"], goal="calculate 2+2")
        await store.append_event(rec.task_id, {"stage": "test", "message": "hello"})
        got = await store.get(rec.task_id, user_id=user["id"])
        assert got is not None and got.goal == "calculate 2+2"
        assert got.events and got.events[-1]["stage"] == "test"
        listed = await store.list_for_user(user["id"])
        assert any(t.task_id == rec.task_id for t in listed)
        # cross-tenant isolation
        assert await store.get(rec.task_id, user_id="someone-else") is None
        with Session(make_sync_engine(URL)) as s:
            s.query(TaskRow).filter_by(task_id=rec.task_id).delete()
            s.commit()
    finally:
        with Session(make_sync_engine(URL)) as s:
            from app.db.models import UserRow

            s.query(UserRow).filter_by(email=email).delete()
            s.commit()


def test_user_store_authenticate_and_dedupe():
    email = f"test-{uuid.uuid4().hex[:8]}@example.local"
    users = PostgresUserStore(URL)
    created = users.create_user(email, "correct horse battery")
    assert created is not None
    assert users.create_user(email, "whatever") is None  # duplicate rejected
    assert users.authenticate(email, "correct horse battery") is not None
    assert users.authenticate(email, "wrong") is None
