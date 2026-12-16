"""Local PII/secret redaction + sensitive-app gate (runs BEFORE upload).

Mirrors the cloud redactor and adds the macOS-specific rule: frames from
password managers, keychain, banking windows or `.env` editors are never
sent at all — the observation is marked `blocked_sensitive_app` instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("credit_card", re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[REDACTED_CARD]"),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("api_key_sk", re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_SECRET]"),
    ("password_assign", re.compile(r"(?i)\b(password|passwd|pwd)\s*[:=]\s*\S+"), r"\1=[REDACTED]"),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_JWT]"),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
]

# Apps / windows whose pixels must never leave the machine.
SENSITIVE_APP_MARKERS = (
    "1password", "bitwarden", "lastpass", "dashlane", "keychain",
    "apple passwords", "passwords", "credential", "authenticator",
)
SENSITIVE_TITLE_MARKERS = (
    "sign in to your bank", "online banking", "chase.com", "wells fargo",
    ".env", "id_rsa", "private key",
)


def is_sensitive_window(active_app: str, window_title: str) -> bool:
    hay = f"{active_app} {window_title}".lower()
    return any(m in hay for m in SENSITIVE_APP_MARKERS + SENSITIVE_TITLE_MARKERS)


@dataclass
class RedactionResult:
    text: str
    redactions: int


def redact_text(text: str) -> RedactionResult:
    out = text or ""
    total = 0
    for _name, pat, repl in PATTERNS:
        out, n = pat.subn(repl, out)
        total += n
    return RedactionResult(text=out, redactions=total)


def sanitize_observation(observation: dict) -> dict:
    """Return a copy safe to upload: sensitive apps blanked, text redacted."""
    out = dict(observation)
    if is_sensitive_window(str(out.get("active_app", "")), str(out.get("window_title", ""))):
        out["screenshot_b64"] = None
        out["a11y_tree"] = []
        out["blocked_sensitive_app"] = True
        out["window_title"] = "[blocked: sensitive app]"
        return out
    out["blocked_sensitive_app"] = False
    title = redact_text(str(out.get("window_title", "")))
    out["window_title"] = title.text
    tree = []
    redactions = title.redactions
    for node in out.get("a11y_tree") or []:
        node = dict(node)
        for key in ("title", "value"):
            if isinstance(node.get(key), str):
                r = redact_text(node[key])
                node[key] = r.text
                redactions += r.redactions
        tree.append(node)
    out["a11y_tree"] = tree
    out["redactions"] = redactions
    return out
