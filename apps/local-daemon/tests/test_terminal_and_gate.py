from pathlib import Path

import pytest
from autocompute_protocol.messages import ActionType, RiskTier

from autocompute_daemon.excel import build_excel
from autocompute_daemon.perception import is_sensitive_window, sanitize_observation
from autocompute_daemon.policy import check_locally
from autocompute_daemon.terminal import resolve_workspace_path, run_terminal, split_command


def test_split_command_honours_quotes():
    assert split_command('echo "hello world"') == ["echo", "hello world"]


def test_terminal_ls_inside_workspace(tmp_path: Path):
    res = run_terminal("ls", workspace_root=tmp_path)
    assert res["success"] is True


def test_terminal_rejects_unallowlisted_command(tmp_path: Path):
    res = run_terminal("rm -rf /", workspace_root=tmp_path)
    assert res["success"] is False


def test_workspace_jail_blocks_traversal(tmp_path: Path):
    with pytest.raises(ValueError):
        resolve_workspace_path("../escape.txt", tmp_path)


def test_excel_build(tmp_path: Path):
    p = build_excel("out.xlsx", [{"a": 1}], workspace_root=tmp_path)
    assert p.exists()


def test_sensitive_window_detection():
    assert is_sensitive_window("1Password", "")
    assert is_sensitive_window("Google Chrome", "Sign in to your bank")
    assert not is_sensitive_window("Microsoft Excel", "career_results.xlsx")


def test_sanitize_blanks_sensitive_screenshot():
    obs = sanitize_observation({
        "active_app": "Bitwarden", "window_title": "Vault",
        "screenshot_b64": "AAA", "a11y_tree": [{"title": "secret"}],
    })
    assert obs["screenshot_b64"] is None and obs["blocked_sensitive_app"] is True


def test_sanitize_redacts_emails():
    obs = sanitize_observation({
        "active_app": "Mail", "window_title": "contact a@b.com",
        "a11y_tree": [{"title": "x@y.com"}],
    })
    assert "a@b.com" not in obs["window_title"]
    assert obs["redactions"] >= 1


def test_local_gate_tier2_needs_token(tmp_path: Path):
    d = check_locally(ActionType.SEND_EMAIL, {"recipient": "a@b.com"}, workspace_root=tmp_path)
    assert not d.allowed and d.tier == RiskTier.TIER_2_CONFIRM
    d2 = check_locally(ActionType.SEND_EMAIL, {"recipient": "a@b.com", "approval_token": "t"},
                      workspace_root=tmp_path)
    assert d2.allowed


def test_local_gate_blocks_sudo_and_protected_paths(tmp_path: Path):
    assert not check_locally(ActionType.TERMINAL_EXEC, {"command": "sudo ls"},
                             workspace_root=tmp_path).allowed
    assert not check_locally(ActionType.CREATE_FILE, {"path": "~/.ssh/id_rsa"},
                             workspace_root=tmp_path).allowed


def test_local_gate_blocks_hid_into_password_app(tmp_path: Path):
    d = check_locally(ActionType.HID_CLICK, {"x": 1, "y": 1}, active_app="1Password",
                      workspace_root=tmp_path)
    assert not d.allowed
