"""BYOK vault + routing tests (keys must never leak or cross users)."""

from fastapi.testclient import TestClient

from app.db.key_store import InMemoryKeyStore
from app.main import create_app
from app.security.vault import decrypt_secret, encrypt_secret, mask_key


def test_vault_roundtrip_and_masking():
    enc = encrypt_secret("sk-test-secret-1234")
    assert enc != "sk-test-secret-1234"
    assert decrypt_secret(enc) == "sk-test-secret-1234"
    assert mask_key("sk-test-secret-1234") == "••••1234"


def test_key_store_isolation_between_users():
    store = InMemoryKeyStore()
    store.upsert("user-a", provider="openrouter", api_key="sk-aaaaaaaaaaaa1111",
                 planner_model="model-a")
    store.upsert("user-b", provider="openai", api_key="sk-bbbbbbbbbbbb2222")
    a = store.get_for_user("user-a")
    b = store.get_for_user("user-b")
    assert a is not None and a.api_key == "sk-aaaaaaaaaaaa1111" and a.planner_model == "model-a"
    assert b is not None and b.provider == "openai"
    assert store.get_for_user("user-c") is None
    assert store.delete("user-a") is True
    assert store.get_for_user("user-a") is None


def _auth_headers(client: TestClient) -> dict:
    r = client.post("/api/auth/login", json={
        "email": "demo@autocompute.local", "password": "demo-password-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_byok_endpoints_never_return_key():
    with TestClient(create_app()) as client:
        headers = _auth_headers(client)
        secret = "sk-live-supersecretvalue9876"
        r = client.post("/api/settings/api-key", headers=headers, json={
            "provider": "openrouter", "api_key": secret,
            "planner_model": "openai/gpt-4o-mini"})
        assert r.status_code == 201, r.text
        assert secret not in r.text
        assert r.json()["key_masked"] == "••••9876"

        got = client.get("/api/settings/api-key", headers=headers)
        assert got.status_code == 200
        assert secret not in got.text
        assert got.json()["planner_model"] == "openai/gpt-4o-mini"

        # other user sees nothing configured
        from app.security import auth as auth_mod

        other = auth_mod.create_access_token(user_id="user_other", email="o@x.local")
        got2 = client.get("/api/settings/api-key",
                          headers={"Authorization": f"Bearer {other}"})
        assert got2.json()["configured"] is False

        deleted = client.delete("/api/settings/api-key", headers=headers)
        assert deleted.json()["deleted"] is True
        assert client.get("/api/settings/api-key", headers=headers).json()["configured"] is False


def test_byok_resolution_prefers_user_key():
    from app.agent.llm import resolve_for_user
    from app.db.key_store import get_key_store

    store = get_key_store()
    store.upsert("user_resolve", provider="groq", api_key="gsk_testvalue12345",
                 planner_model="llama-3.3-70b-versatile")
    resolved = resolve_for_user("user_resolve")
    assert resolved is not None
    model, api_key, base_url = resolved
    assert model == "llama-3.3-70b-versatile"
    assert api_key == "gsk_testvalue12345"
    assert "groq" in base_url
    store.delete("user_resolve")
