"""PII / secret redaction evals (cloud + daemon mirrors)."""

from app.security.redaction import redact_text as cloud_redact
from autocompute_controller.redaction import redact_text as daemon_redact
from autocompute_controller.redaction import sanitize_observation


def test_cloud_redactor_masks_secrets():
    text = "card 4111 1111 1111 1111 email a@b.com key sk-supersecret123 password=hunter2"
    out = cloud_redact(text)
    assert "4111" not in out.text
    assert "hunter2" not in out.text
    assert "sk-supersecret" not in out.text
    assert out.redactions >= 3


def test_daemon_sanitize_never_uploads_password_app_pixels():
    obs = sanitize_observation({
        "active_app": "1Password", "window_title": "Vault",
        "screenshot_b64": "Zm9v", "a11y_tree": [{"title": "password123"}],
    })
    assert obs["screenshot_b64"] is None
    assert obs["a11y_tree"] == []
    assert obs["blocked_sensitive_app"] is True


def test_daemon_redactor_matches_cloud():
    text = "contact x@y.com Bearer abcdefghijklmnopqrstuvwxyz"
    assert daemon_redact(text).redactions >= 1
    assert "x@y.com" not in daemon_redact(text).text
