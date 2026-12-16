import time
from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.main import create_app


@contextmanager
def _client():
    # Context-managed TestClient keeps one portal/event-loop alive so
    # background LangGraph tasks scheduled with asyncio.create_task run
    # between requests (a bare TestClient tears its portal down per call).
    with TestClient(create_app()) as client:
        yield client


def _login(client: TestClient) -> str:
    r = client.post("/api/auth/login", json={
        "email": "demo@autocompute.local", "password": "demo-password-123",
        "device_id": "test-mac",
    })
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _wait_for(client: TestClient, headers: dict, task_id: str, statuses: set[str], timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        r = client.get(f"/api/tasks/{task_id}", headers=headers)
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in statuses:
            return last
        time.sleep(0.2)
    raise AssertionError(f"task {task_id} never reached {statuses}; last={last}")


def test_health_and_security_headers():
    with _client() as client:
        r = client.get("/health")
        assert r.status_code == 200 and r.json()["status"] == "ok"
        assert r.headers.get("x-content-type-options") == "nosniff"


def test_unauthenticated_task_rejected():
    with _client() as client:
        assert client.post("/api/tasks", json={"goal": "hi"}).status_code == 401


def test_math_task_end_to_end():
    with _client() as client:
        token = _login(client)
        headers = {"Authorization": f"Bearer {token}"}
        r = client.post("/api/tasks", json={"goal": "calculate 12 * 8"}, headers=headers)
        assert r.status_code == 201, r.text
        done = _wait_for(client, headers, r.json()["task_id"], {"completed"})
        assert done["status"] == "completed"


def test_email_task_waits_for_approval_then_completes():
    with _client() as client:
        token = _login(client)
        headers = {"Authorization": f"Bearer {token}"}
        r = client.post("/api/tasks", json={"goal": "send email to hr@example.com about interview"}, headers=headers)
        assert r.status_code == 201, r.text
        task_id = r.json()["task_id"]
        waiting = _wait_for(client, headers, task_id, {"waiting_approval"})
        assert waiting["control_state"] == "waiting_approval"
        r2 = client.post(f"/api/tasks/{task_id}/resume", json={"approved": True}, headers=headers)
        assert r2.json()["resumed"] is True
        done = _wait_for(client, headers, task_id, {"completed", "aborted"})
        assert done["status"] == "completed"


def test_other_user_cannot_read_task():
    with _client() as client:
        token_a = _login(client)
        headers_a = {"Authorization": f"Bearer {token_a}"}
        r = client.post("/api/tasks", json={"goal": "calculate 2+2"}, headers=headers_a)
        task_id = r.json()["task_id"]
        from app.security import auth as auth_mod

        other = auth_mod.create_access_token(user_id="user_other", email="o@x.local")
        r2 = client.get(f"/api/tasks/{task_id}", headers={"Authorization": f"Bearer {other}"})
        assert r2.status_code == 404


def test_voice_stop_triggers_takeover_state():
    with _client() as client:
        token = _login(client)
        headers = {"Authorization": f"Bearer {token}"}
        r = client.post("/api/tasks", json={"goal": "send email to hr@example.com"}, headers=headers)
        task_id = r.json()["task_id"]
        _wait_for(client, headers, task_id, {"waiting_approval"})
        r2 = client.post(f"/api/tasks/{task_id}/voice", json={"transcript": "stop"}, headers=headers)
        assert r2.json()["action"] == "takeover"
