"""Local safety gate — independent of the cloud policy engine.

Even if the cloud were compromised, the daemon refuses Tier-2 actions
without a physical approval token and hard-blocks Tier-3 / protected
targets locally (protected apps, ~/.ssh, .env, system paths).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from autocompute_protocol.messages import ActionType, RiskTier

from autocompute_daemon.perception import is_sensitive_window
from autocompute_daemon.terminal import resolve_workspace_path

PROTECTED_FRAGMENTS = ("/.ssh/", "~/.ssh", "/.aws/", "~/.aws", ".env", "id_rsa", "keychain")


@dataclass
class LocalDecision:
    allowed: bool
    tier: RiskTier
    reason: str = ""


def _tier_for(action: ActionType, args: dict) -> RiskTier:
    if action in (ActionType.SEND_EMAIL, ActionType.SEND_TELEGRAM):
        return RiskTier.TIER_2_CONFIRM
    if action == ActionType.TERMINAL_EXEC:
        cmd = str(args.get("command") or "")
        if re.search(r"\b(sudo|rm\s+-\w*[rf]|mkfs|dd\s+if=|curl\b[^|]*\|\s*(sh|bash))\b", cmd):
            return RiskTier.TIER_3_BLOCK
        if any(op in cmd for op in ("&&", "||", ";", "|", ">", "<", "`", "$(")):
            return RiskTier.TIER_2_CONFIRM
        return RiskTier.TIER_1_LOCAL
    if action in (ActionType.CAPTURE_SCREEN, ActionType.BROWSER_EXTRACT, ActionType.SEARCH_WEB,
                  ActionType.BROWSER_NAVIGATE):
        return RiskTier.TIER_0_READ
    return RiskTier.TIER_1_LOCAL


def check_locally(action: ActionType, args: dict, *, active_app: str = "",
                  window_title: str = "", workspace_root=None) -> LocalDecision:
    tier = _tier_for(action, args)
    if tier == RiskTier.TIER_3_BLOCK:
        return LocalDecision(False, tier, "tier3_hard_block_local")

    # Protected paths in any argument.
    for key in ("path", "command", "attachment", "text", "url"):
        val = args.get(key)
        if isinstance(val, str) and any(f in val.lower().replace("\\", "/") for f in PROTECTED_FRAGMENTS):
            return LocalDecision(False, RiskTier.TIER_3_BLOCK, f"protected_path:{key}")

    # HID into a sensitive frontmost app is blocked locally.
    if action in (ActionType.HID_CLICK, ActionType.HID_TYPE, ActionType.HID_HOTKEY) \
            and is_sensitive_window(active_app, window_title):
        return LocalDecision(False, RiskTier.TIER_3_BLOCK, "sensitive_frontmost_app")

    # File writes must stay inside the workspace jail (daemon-side copy).
    if action == ActionType.CREATE_FILE and workspace_root is not None:
        try:
            resolve_workspace_path(str(args.get("path") or ""), workspace_root)
        except ValueError:
            return LocalDecision(False, RiskTier.TIER_3_BLOCK, "path_escapes_workspace")

    if tier == RiskTier.TIER_2_CONFIRM and not args.get("approval_token"):
        return LocalDecision(False, tier, "tier2_requires_physical_approval")
    return LocalDecision(True, tier, "ok")
