"""Providers catalog, user settings (skills/plugins/voice/MCP), skills gating."""

from fastapi.testclient import TestClient

from app.agent.graph import heuristic_milestones
from app.main import create_app
from app.security.providers import PROVIDERS


def _headers(client: TestClient) -> dict:
    r = client.post("/api/auth/login", json={
        "email": "demo@autocompute.local", "password": "demo-password-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_provider_catalog_has_20_entries():
    assert len(PROVIDERS) >= 20
    for preset in PROVIDERS.values():
        assert preset.base_url.startswith(("https://", "http://localhost"))
        assert preset.default_planner
    assert "openrouter" in PROVIDERS and "ollama" in PROVIDERS


def test_settings_defaults_and_update_isolation():
    with TestClient(create_app()) as client:
        headers = _headers(client)
        got = client.get("/api/settings", headers=headers)
        assert got.status_code == 200, got.text
        settings = got.json()["settings"]
        assert settings["voice"]["min_hold_ms"] == 300
        assert settings["skills"]["excel-builder"] is True
        assert got.json()["skill_catalog"] and got.json()["plugin_catalog"]

        updated = client.put("/api/settings", headers=headers, json={
            "settings": {"voice": {"min_hold_ms": 450, "auto_start_task": False},
                         "skills": {"excel-builder": False}}})
        assert updated.status_code == 200, updated.text
        s2 = updated.json()["settings"]
        assert s2["voice"]["min_hold_ms"] == 450
        assert s2["voice"]["auto_start_task"] is False
        assert s2["skills"]["excel-builder"] is False
        # untouched defaults survive the merge
        assert s2["skills"]["web-search"] is True

        # second user still sees defaults (isolation)
        from app.security import auth as auth_mod

        other = auth_mod.create_access_token(user_id="user_other2", email="o2@x.local")
        got2 = client.get("/api/settings", headers={"Authorization": f"Bearer {other}"})
        assert got2.json()["settings"]["voice"]["min_hold_ms"] == 300


def test_providers_endpoint():
    with TestClient(create_app()) as client:
        headers = _headers(client)
        r = client.get("/api/providers", headers=headers)
        assert r.status_code == 200
        ids = {p["id"] for p in r.json()["providers"]}
        assert {"openai", "anthropic", "google", "groq", "ollama", "lmstudio"} <= ids


def test_mcp_test_validation():
    with TestClient(create_app()) as client:
        headers = _headers(client)
        r = client.post("/api/settings/mcp/test", headers=headers, json={
            "name": "missing", "transport": "stdio", "command": "definitely-not-a-real-command-xyz"})
        assert r.json()["ok"] is False
        r2 = client.post("/api/settings/mcp/test", headers=headers, json={
            "name": "metadata", "transport": "http", "url": "http://169.254.169.254/latest/meta-data/"})
        assert r2.json()["ok"] is False  # SSRF-blocked


def test_skills_gate_excel_milestones():
    goal = "Open career pages and build an Excel sheet of openings"
    with_excel = heuristic_milestones(goal, ["excel-builder", "web-search"])
    without = heuristic_milestones(goal, ["web-search"])  # excel-builder disabled
    assert any("Excel" in m for m in with_excel)
    assert not any("Excel" in m for m in without)
    # None (unknown) behaves like all-enabled for legacy callers
    assert any("Excel" in m for m in heuristic_milestones(goal, None))
