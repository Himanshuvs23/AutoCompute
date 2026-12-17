"""Local safety policy for GUI actions (mirror of the cloud tiers).

Runs in the controller before any HID event reaches the Swift helper:
sensitive captures, protected paths in typed text, and destructive
hotkeys are blocked here even if a model proposes them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PROTECTED_FRAGMENTS = ("/.ssh/", "~/.ssh", "/.aws/", "id_rsa", ".env", "keychain")

DESTRUCTIVE_HOTKEYS = [
    {"cmd", "shift", "delete"},
    {"cmd", "delete"},
]


@dataclass
class PolicyVerdict:
    allowed: bool
    reason: str = ""


def check_action(action_type: str, args: dict, *, capture_blocked: bool = False) -> PolicyVerdict:
    if capture_blocked and action_type in {"click", "double_click", "right_click", "type", "hotkey", "drag"}:
        return PolicyVerdict(False, "sensitive_app_blocked")
    if action_type == "type":
        text = str(args.get("text") or "")
        low = text.lower()
        if any(frag in low for frag in PROTECTED_FRAGMENTS):
            return PolicyVerdict(False, "protected_path_in_text")
        if re.search(r"\b(sudo|rm\s+-rf|mkfs|shutdown)\b", low):
            return PolicyVerdict(False, "destructive_text")
    if action_type == "hotkey":
        keys = {str(k).lower() for k in (args.get("keys") or [])}
        if any(blocked <= keys for blocked in DESTRUCTIVE_HOTKEYS):
            return PolicyVerdict(False, "destructive_hotkey")
    return PolicyVerdict(True, "ok")
