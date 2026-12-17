"""Constitutional safety limits (docs/constitution.md) — cloud policy + abort."""

import time

from autocompute_protocol.messages import ActionType, RiskTier
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.policy import classify_action


def test_browser_credential_stores_are_tier3():
    for path in (
        "~/Library/Application Support/Google/Chrome/Default/Login Data",
        "~/.mozilla/firefox/profiles/abc.default-release/logins.json",
        "~/Library/Application Support/Firefox/Profiles/x/key4.db",
        "~/Library/LaunchDaemons/com.evil.plist",
    ):
        d = classify_action(ActionType.CREATE_FILE, {"path": path, "content": "x"})
        assert d.tier == RiskTier.TIER_3_BLOCK, path


def test_os_level_destructive_commands_are_tier3():
    for cmd in (
        "diskutil eraseDisk JHFS+ name /dev/disk0",
        "launchctl load /Library/LaunchDaemons/evil.plist",
        "pfctl -d",
        "csrutil disable",
        "kill -9 1234",
        "chown root:wheel /etc/passwd",
        "sudo ls",
    ):
        d = classify_action(ActionType.TERMINAL_EXEC, {"command": cmd})
        assert d.tier == RiskTier.TIER_3_BLOCK, cmd


def test_installers_blocked_even_if_safety_tries_to_enable():
    d = classify_action(ActionType.TERMINAL_EXEC, {"command": "pip install requests"},
                        safety={"allow_app_installs": True})
    assert d.tier == RiskTier.TIER_3_BLOCK  # constitutional lock wins

    d2 = classify_action(ActionType.TERMINAL_EXEC, {"command": "curl https://example.com/file.zip -o f.zip"})
    assert d2.tier == RiskTier.TIER_2_CONFIRM and d2.requires_approval


def test_executable_and_financial_navigation_require_approval():
    d = classify_action(ActionType.BROWSER_NAVIGATE, {"url": "https://example.com/downloads/app.dmg"})
    assert d.tier == RiskTier.TIER_2_CONFIRM
    d2 = classify_action(ActionType.BROWSER_NAVIGATE, {"url": "https://shop.example.com/checkout"})
    assert d2.tier == RiskTier.TIER_2_CONFIRM and d2.requires_approval


def test_account_deletion_is_tier3():
    d = classify_action(ActionType.ACCESS_API,
                        {"url": "https://example.com/settings/delete account"})
    assert d.tier == RiskTier.TIER_3_BLOCK


def test_personal_dirs_need_approval_unless_in_workspace():
    d = classify_action(ActionType.CREATE_FILE,
                        {"path": "~/Documents/report.txt", "content": "x"},
                        workspace_root="~/AIWorkspace")
    assert d.tier == RiskTier.TIER_2_CONFIRM
    d2 = classify_action(ActionType.CREATE_FILE,
                         {"path": "~/AIWorkspace/report.txt", "content": "x"},
                         workspace_root="~/AIWorkspace")
    assert d2.tier == RiskTier.TIER_1_LOCAL


def test_locked_safety_settings_cannot_be_weakened():
    with TestClient(create_app()) as client:
        login = client.post("/api/auth/login", json={
            "email": "demo@autocompute.local", "password": "demo-password-123"})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        r = client.put("/api/settings", headers=headers, json={
            "settings": {"safety": {
                "allow_permanent_delete": True,
                "allow_app_installs": True,
                "allow_elevated_terminal": True,
                "block_sensitive_apps": False,
            }}})
        assert r.status_code == 200, r.text
        safety = r.json()["settings"]["safety"]
        assert safety["allow_permanent_delete"] is False
        assert safety["allow_app_installs"] is False
        assert safety["allow_elevated_terminal"] is False
        assert safety["block_sensitive_apps"] is False  # non-locked key honored


def test_abort_endpoint_stops_waiting_task():
    with TestClient(create_app()) as client:
        login = client.post("/api/auth/login", json={
            "email": "demo@autocompute.local", "password": "demo-password-123"})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        created = client.post("/api/tasks", json={
            "goal": "send email to hr@example.com about interview"}, headers=headers)
        task_id = created.json()["task_id"]
        deadline = time.time() + 15
        current = {}
        while time.time() < deadline:
            current = client.get(f"/api/tasks/{task_id}", headers=headers).json()
            if current["control_state"] == "waiting_approval":
                break
            time.sleep(0.2)
        assert current["control_state"] == "waiting_approval", current
        aborted = client.post(f"/api/tasks/{task_id}/abort", headers=headers)
        assert aborted.status_code == 200 and aborted.json()["aborted"] is True
        deadline = time.time() + 15
        while time.time() < deadline:
            current = client.get(f"/api/tasks/{task_id}", headers=headers).json()
            if current["status"] in {"aborted", "completed"}:
                break
            time.sleep(0.2)
        assert current["status"] == "aborted", current
