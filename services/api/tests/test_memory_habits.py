"""Memory & habits: extraction, planner context, CRUD API, takeover learning."""

import time

from fastapi.testclient import TestClient

from app.db.memory_entries import (
    InMemoryMemoryEntriesStore,
    extract_habit_candidates,
)
from app.main import create_app
from app.memory import build_planner_context


def test_extract_explicit_remember_is_confirmed():
    out = extract_habit_candidates("remember that I save reports to ~/AIWorkspace/reports")
    assert out and out[0]["confirmed"] is True and out[0]["confidence"] == 1.0
    assert "~/AIWorkspace/reports" in out[0]["value"]


def test_extract_always_and_save_location_candidates():
    out = extract_habit_candidates("always open Excel first and save files to ~/AIWorkspace")
    keys = {c["key"] for c in out}
    assert "save_location" in keys
    assert any(c["namespace"] == "habit" and not c["confirmed"] for c in out)


def test_store_crud_and_user_isolation():
    store = InMemoryMemoryEntriesStore()
    entry = store.add("u1", namespace="habit", key="open_first", value="open Excel first",
                      confidence=0.8, source="turn", confirmed=False)
    assert store.get(entry.entry_id, user_id="u1") is not None
    assert store.get(entry.entry_id, user_id="u2") is None  # isolation
    confirmed = store.confirm(entry.entry_id, user_id="u1")
    assert confirmed is not None and confirmed.confirmed is True and confirmed.confidence == 1.0
    assert store.delete(entry.entry_id, user_id="u2") is False
    assert store.delete(entry.entry_id, user_id="u1") is True


def test_planner_context_includes_confirmed_and_high_confidence_only():
    from app.db import memory_entries as entries_module

    store = InMemoryMemoryEntriesStore()
    store.add("u-ctx", namespace="habit", key="open_first", value="open Excel first",
              confidence=0.5, source="turn", confirmed=False)  # low-conf candidate: excluded
    store.add("u-ctx", namespace="preference", key="save_location", value="~/AIWorkspace",
              confidence=0.85, source="turn", confirmed=False)  # high-conf: included
    store.add("u-ctx", namespace="habit", key="verify", value="verify with a screenshot",
              confidence=0.4, source="user", confirmed=True)  # confirmed: included

    original = entries_module._store_cache
    entries_module._store_cache = store
    try:
        context = build_planner_context("u-ctx")
    finally:
        entries_module._store_cache = original
    assert "save_location" in context
    assert "verify with a screenshot" in context
    assert "open Excel first" not in context


def _headers(client: TestClient) -> dict:
    r = client.post("/api/auth/login", json={
        "email": "demo@autocompute.local", "password": "demo-password-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_memory_api_crud_and_confirm():
    with TestClient(create_app()) as client:
        headers = _headers(client)
        created = client.post("/api/memory/entries", headers=headers, json={
            "namespace": "habit", "key": "open_first", "value": "open Excel first"})
        assert created.status_code == 201, created.text
        entry_id = created.json()["entry_id"]
        assert created.json()["confirmed"] is True

        listed = client.get("/api/memory/entries", headers=headers)
        assert any(e["entry_id"] == entry_id for e in listed.json()["entries"])

        patched = client.patch(f"/api/memory/entries/{entry_id}", headers=headers,
                               json={"value": "open Notes first"})
        assert patched.json()["value"] == "open Notes first"

        from app.security import auth as auth_mod

        other = auth_mod.create_access_token(user_id="user_other3", email="o3@x.local")
        assert client.get("/api/memory/entries",
                          headers={"Authorization": f"Bearer {other}"}).json()["entries"] == []
        assert client.delete(f"/api/memory/entries/{entry_id}",
                             headers={"Authorization": f"Bearer {other}"}).status_code == 404

        assert client.delete(f"/api/memory/entries/{entry_id}", headers=headers).json()["deleted"] is True


def test_takeover_rest_endpoint_records_correction_memory():
    with TestClient(create_app()) as client:
        headers = _headers(client)
        created = client.post("/api/tasks", json={
            "goal": "send email to hr@example.com about interview"}, headers=headers)
        assert created.status_code == 201, created.text
        task_id = created.json()["task_id"]
        deadline = time.time() + 15
        while time.time() < deadline:
            current = client.get(f"/api/tasks/{task_id}", headers=headers).json()
            if current["control_state"] == "waiting_approval":
                break
            time.sleep(0.2)
        assert current["control_state"] == "waiting_approval", current
        assert client.post(f"/api/tasks/{task_id}/takeover", headers=headers).status_code == 200
        entries = client.get("/api/memory/entries", headers=headers).json()["entries"]
        assert any(e["namespace"] == "correction" and not e["confirmed"] for e in entries)
        # cleanup: approve so the background task finishes cleanly
        client.post(f"/api/tasks/{task_id}/resume", json={"approved": False}, headers=headers)
