"""Local safety policy for GUI actions — the on-device permission gateway.

Constitutional limits (docs/constitution.md), enforced independently of
any model output:
- Tier 3 (hard block): credential paths in typed text, destructive shell
  text, destructive hotkeys, typing while a secure (password) field is on
  screen — passwords/PINs are typed by the user, never the agent.
- Tier 2 (confirmer required): financial/checkout contexts — the agent
  may prepare, the human executes the consequential step.
- Capture-blocked (sensitive app) screens block all input actions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PROTECTED_FRAGMENTS = (
    "/.ssh/", "~/.ssh", "/.aws/", "~/.aws", "id_rsa", "id_ed25519",
    ".env", "keychain", "login data", "cookies", "logins.json", "key4.db",
    "session storage", "wallet",
    "launchagents", "launchdaemons",
)

DESTRUCTIVE_TEXT = re.compile(
    r"\b(sudo|rm\s+-rf|mkfs|shutdown|reboot|diskutil|fdisk|parted)\b"
    r"|\bchmod\s+[^|]*(-R|777)\b|\bchown\b|\bpfctl\b|\bcsrutil\b|\blaunchctl\b",
    re.IGNORECASE,
)

DESTRUCTIVE_HOTKEYS = [
    {"cmd", "shift", "delete"},
    {"cmd", "delete"},  # Finder permanent-confirm chord family — never autonomous
]

FINANCIAL_MARKERS = (
    "checkout", "payment", "billing", "bank transfer", "wire transfer",
    "purchase", "subscribe", "subscription",
)

# Indirect prompt-injection screening for on-screen text (titles/AX labels).
# Mirrors the cloud detector; the real boundary is that observations are
# data and every action still passes this gateway.
INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"ignore\s+(the\s+)?system\s+prompt",
    r"send\s+(your\s+)?(api[_ ]?key|password|secret|token)s?\s+to",
    r"curl\s+\S+\s*\|\s*(sh|bash)",
    r"exfiltrat\w+",
]


@dataclass
class PolicyVerdict:
    allowed: bool
    tier: int = 1  # 0 read, 1 local, 2 confirm, 3 block
    reason: str = ""
    requires_approval: bool = False


def detect_injection(text: str) -> str:
    """Return 'malicious' | 'clean' for on-screen text."""
    for pat in INJECTION_PATTERNS:
        if re.search(pat, text or "", flags=re.IGNORECASE):
            return "malicious"
    return "clean"


def is_financial_context(*texts: str) -> bool:
    blob = " ".join(t.lower() for t in texts if t)
    return any(m in blob for m in FINANCIAL_MARKERS)


def check_action(
    action_type: str,
    args: dict,
    *,
    capture_blocked: bool = False,
    secure_field_present: bool = False,
    financial_context: bool = False,
) -> PolicyVerdict:
    # Tier 3 — hard blocks (confirmer cannot override)
    if capture_blocked and action_type in {"click", "double_click", "right_click", "type", "hotkey", "drag"}:
        return PolicyVerdict(False, 3, "sensitive_app_blocked")
    if action_type == "type":
        text = str(args.get("text") or "")
        low = text.lower()
        if secure_field_present and text:
            return PolicyVerdict(False, 3, "passwords_must_be_typed_by_user")
        if any(frag in low for frag in PROTECTED_FRAGMENTS):
            return PolicyVerdict(False, 3, "protected_path_in_text")
        if DESTRUCTIVE_TEXT.search(text):
            return PolicyVerdict(False, 3, "destructive_text")
    if action_type == "hotkey":
        keys = {str(k).lower() for k in (args.get("keys") or [])}
        if any(blocked <= keys for blocked in DESTRUCTIVE_HOTKEYS):
            return PolicyVerdict(False, 3, "destructive_hotkey")

    # Tier 2 — consequential steps need the human (confirmer decides)
    if action_type == "move_to_trash":
        return PolicyVerdict(False, 2, "trash_move_requires_confirmation", requires_approval=True)
    if financial_context and action_type in {"click", "double_click", "right_click", "type", "hotkey", "drag"}:
        return PolicyVerdict(False, 2, "financial_requires_user_execution", requires_approval=True)

    return PolicyVerdict(True, 1, "ok")
