"""4-tier risk policy engine + SSRF / path / shell guards.

Trust model (see docs/security.md):
- TIER_0_READ   : read-only observation (screen capture, search, read inside workspace)
- TIER_1_LOCAL  : reversible local actions inside the user's workspace / allowed apps
- TIER_2_CONFIRM: outward or hard-to-reverse actions (send email, submit forms,
                  write outside workspace, install packages) -> human approval
- TIER_3_BLOCK  : credential stores, ~/.ssh, keychain, sudo, destructive shell,
                  payments/auth changes -> hard-blocked by policy (never auto-approved)

This module is pure (no I/O beyond DNS-free URL checks) so it is unit-testable
and can be mirrored by the local daemon's independent gate.
"""

from __future__ import annotations

import ipaddress
import re
import urllib.parse
from dataclasses import dataclass, field
from enum import Enum

from autocompute_protocol.messages import ActionType, RiskTier

# ---------------------------------------------------------------------------
# Protected paths / apps (hard block)
# ---------------------------------------------------------------------------
PROTECTED_PATH_FRAGMENTS = (
    "~/.ssh",
    "/.ssh/",
    "~/.aws",
    "/.aws/",
    "~/.gnupg",
    "~/.config/gh",
    "keychain",
    "keychains",
    "login.keychain",
    "/etc/passwd",
    "/etc/shadow",
    "~/.env",
    "/.env",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    # Browser credential/session stores — never agent-accessible
    "browser profile",
    "cookies",
    "login data",
    "web data",
    "logins.json",
    "key4.db",
    "session storage",
    "local storage",
    "leveldb",
    "/google/chrome/",
    "/chromium/",
    "/microsoft/edge/",
    "/safari/",
    "/mozilla/firefox/profiles/",
    "/firefox/profiles/",
    "support/firefox",
    "chromedata",
    # Wallets / payment stores
    "wallet",
    "payment",
    # OS persistence mechanisms — the agent may never modify these
    "launchagents",
    "launchdaemons",
    "/library/launchagents",
    "/library/launchdaemons",
    "crontab",
)

PROTECTED_SENSITIVE_FILES = {
    ".env", "id_rsa", "id_ed25519", "id_ecdsa", ".netrc", ".pgpass",
    "logins.json", "key4.db", "cookies", "web data", "login data",
}

# Personal resource roots: access is task-scoped. Anything under these
# requires explicit approval unless it is inside the user's selected
# workspace/project root (see classify_action workspace_root).
PERSONAL_DIR_FRAGMENTS = (
    "~/documents", "~/desktop", "~/downloads", "~/pictures", "~/photos",
    "~/music", "~/movies", "/library/mobile documents", "~/library/photos",
    # expanded forms (after ~ expansion)
    "/documents/", "/desktop/", "/downloads/", "/pictures/", "/photos/",
    "/music/", "/movies/",
)

# Constitutional safety defaults (mirrored in settings_store; locked keys
# can never be enabled by users or by the agent itself).
DEFAULT_SAFETY = {
    "block_sensitive_apps": True,
    "trash_only_delete": True,
    "confirm_financial_operations": True,
    "confirm_external_sends": True,
    "allow_app_installs": False,
    "allow_permanent_delete": False,
    "allow_elevated_terminal": False,
    "allow_sensitive_app_control": False,
}
LOCKED_SAFETY = {
    "allow_app_installs": False,
    "allow_permanent_delete": False,
    "allow_elevated_terminal": False,
    "allow_sensitive_app_control": False,
    "confirm_financial_operations": True,
    "confirm_external_sends": True,
    "trash_only_delete": True,
}

FINANCIAL_MARKERS = (
    "checkout", "payment", "billing", "wire transfer", "bank transfer",
    "purchase", "subscribe", "subscription", "stock trading", "crypto exchange",
)
ACCOUNT_DELETION_MARKERS = ("delete account", "close account", "account deletion", "erase account")
EXECUTABLE_SUFFIXES = (".dmg", ".pkg", ".exe", ".msi", ".app", ".deb", ".rpm")
INSTALLER_BASES = {"brew", "pip", "pip3", "npm", "yarn", "pnpm", "gem", "cargo", "apt", "apt-get", "dnf", "pacman"}

SHELL_BLOCK_PATTERNS = [
    r"\brm\s+(-[rf]{1,2}\s+)*(/\s*$|~|/ )",
    r"\brm\s+-rf\s+/",
    r"\bsudo\b",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\bchmod\s+777\b",
    r"\bchown\b",
    r"\bchmod\b[^|]*(-R\s|777\b|recursive)",
    r"\bdiskutil\b",
    r"\b(fdisk|parted|sgdisk|gpart)\b",
    r"\bpfctl\b",
    r"\bcsrutil\b",
    r"\bspctl\b",
    r"\bkill\s+-9\b",
    r"\bpkill\b",
    r"\btaskkill\b",
    r"\breboot\b",
    r"\bfdesetup\b",
    r"\bscutil\b[^|]*(--set|--remove)",
    r"\blaunchctl\b[^|]*(load|bootstrap|bootout|enable|disable|kickstart)",
    r"\bcrontab\b[^|]*(-[ler]|edit)",
    r"\bdefaults\s+write\b[^|]*(security|gatekeeper|System\.Services\.SystemPolicy)",
    r"\bsecurity\b[^|]*(find-generic-password|dump-keychain|export)",
    r"\b(elevat|runas)\b[^|]*(admin|root)",
    r"\bcurl\b[^|]*\|\s*(sh|bash|zsh)\b",
    r"\bwget\b[^|]*\|\s*(sh|bash|zsh)\b",
    r">\s*/etc/",
    r"\bshutdown\b",
    r"\bkillall\b",
    r"\blast\s+|history\b.*\bexfil",
]

SHELL_OPERATORS = ["&&", "||", ";", "|", ">", "<", "`", "$(", "${", "\n"]

URL_BLOCK_MARKERS = ("169.254.169.254", "metadata.google.internal", "metadata")


@dataclass
class PolicyDecision:
    tier: RiskTier
    allowed: bool
    requires_approval: bool
    reasons: list[str] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return self.tier == RiskTier.TIER_3_BLOCK or not self.allowed


def _contains_protected_path(value: str) -> bool:
    low = value.lower().replace("\\", "/")
    if any(frag in low for frag in PROTECTED_PATH_FRAGMENTS):
        return True
    base = low.rstrip("/").split("/")[-1]
    return base in PROTECTED_SENSITIVE_FILES


def _has_shell_operator(command: str) -> bool:
    return any(op in command for op in SHELL_OPERATORS)


def _shell_blocked(command: str) -> str | None:
    for pat in SHELL_BLOCK_PATTERNS:
        if re.search(pat, command, flags=re.IGNORECASE):
            return pat
    return None


def _normalise_path(value: str) -> str:
    import os as _os

    return _os.path.expanduser(value).lower().replace("\\", "/")


def _inside_workspace(path: str, workspace_root: str) -> bool:
    import os as _os

    target = _os.path.expanduser(path).lower().replace("\\", "/")
    root = _os.path.expanduser(workspace_root).lower().replace("\\", "/").rstrip("/")
    return target == root or target.startswith(root + "/")


def _is_personal_resource(path: str, workspace_root: str) -> bool:
    low = _normalise_path(path)
    if _inside_workspace(path, workspace_root):
        return False
    return any(frag in low for frag in PERSONAL_DIR_FRAGMENTS)


def _financial_context(args: dict) -> bool:
    blob = " ".join(str(v).lower() for v in args.values() if isinstance(v, str))
    return any(marker in blob for marker in FINANCIAL_MARKERS)


def _account_deletion_context(args: dict) -> bool:
    blob = " ".join(str(v).lower() for v in args.values() if isinstance(v, str))
    return any(marker in blob for marker in ACCOUNT_DELETION_MARKERS)


def _is_executable_url(url: str) -> bool:
    path = urllib.parse.urlparse(url).path.lower()
    return path.endswith(EXECUTABLE_SUFFIXES)


def is_safe_url(raw_url: str) -> tuple[bool, str]:
    """SSRF guard: only http/https, no private/link-local/loopback hosts.

    DNS-rebinding note: this validates the literal host (and IPs when the host
    is an IP literal). Production deployments should additionally resolve DNS
    and pin/filter at the egress proxy (see docs/security.md).
    """
    try:
        parsed = urllib.parse.urlparse(raw_url)
    except Exception:  # noqa: BLE001
        return False, "invalid_url"
    if parsed.scheme not in {"http", "https"}:
        return False, "scheme_not_allowed"
    host = (parsed.hostname or "").lower()
    if not host:
        return False, "missing_host"
    if any(marker in host for marker in URL_BLOCK_MARKERS):
        return False, "metadata_host_blocked"
    if host in {"localhost"} or host.endswith((".local", ".internal")):
        return False, "local_host_blocked"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True, "ok"
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        return False, "private_or_reserved_ip"
    return True, "ok"


def classify_action(action: ActionType, args: dict, *, source: str = "planner",
                    workspace_root: str = "~/AIWorkspace", safety: dict | None = None) -> PolicyDecision:
    """Classify one proposed action. `source` is informational (audit).

    `safety` is the user's safety settings; LOCKED_SAFETY keys are forced
    regardless of what the user/agent requests (constitutional limits).
    """
    reasons: list[str] = []
    a = action
    eff_safety = {**DEFAULT_SAFETY, **(safety or {}), **LOCKED_SAFETY}

    # --- credential / protected-path hard blocks (any tool) ---
    for key in ("path", "file_path", "attachment", "url", "endpoint", "target"):
        val = args.get(key)
        if isinstance(val, str) and _contains_protected_path(val):
            reasons.append(f"protected_path:{key}")
            return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)

    # --- account deletion: agent may prepare, never execute (Tier 3) ---
    if _account_deletion_context(args):
        reasons.append("account_deletion_human_only_execute")
        return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)

    if a == ActionType.ACCESS_API:
        endpoint = str(args.get("endpoint") or args.get("url") or "")
        if endpoint:
            ok, why = is_safe_url(endpoint)
            if not ok:
                reasons.append(f"ssrf_block:{why}")
                return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)
        if _financial_context(args) or _financial_context({"url": endpoint}):
            reasons.append("financial_operation_requires_user_approval")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        method = str((args.get("params") or {}).get("method", "GET")).upper() if isinstance(args.get("params"), dict) else "GET"
        if method != "GET":
            reasons.append("api_non_get_requires_approval")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        return PolicyDecision(RiskTier.TIER_0_READ, True, False, reasons)

    if a in (ActionType.BROWSER_NAVIGATE,):
        url = str(args.get("url") or "")
        if url:
            ok, why = is_safe_url(url)
            if not ok:
                reasons.append(f"ssrf_block:{why}")
                return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)
            if _is_executable_url(url):
                reasons.append("executable_download_requires_approval")
                return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
            if _financial_context(args) or _financial_context({"url": url}):
                reasons.append("financial_navigation_requires_user_approval")
                return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        return PolicyDecision(RiskTier.TIER_0_READ, True, False, ["browser_navigate_read"])

    if a == ActionType.TERMINAL_EXEC:
        command = str(args.get("command") or "")
        blocked = _shell_blocked(command)
        if blocked:
            reasons.append(f"destructive_shell_pattern:{blocked}")
            return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)
        if _contains_protected_path(command):
            reasons.append("protected_path_in_command")
            return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)
        if _has_shell_operator(command):
            reasons.append("shell_operators_require_approval")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        base = command.strip().split()[0] if command.strip() else ""
        if base in INSTALLER_BASES:
            if eff_safety.get("allow_app_installs"):
                reasons.append(f"install_requires_approval:{base}")
                return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
            reasons.append(f"autonomous_install_blocked:{base}")
            return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)
        if base in {"curl", "wget"}:
            reasons.append(f"download_requires_approval:{base}")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        if _is_personal_resource(command, workspace_root):
            reasons.append("personal_resource_scope_approval")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        if base in {"rm", "mv", "chmod", "ln", "mkdir"}:
            reasons.append(f"mutating_command:{base}")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        return PolicyDecision(RiskTier.TIER_1_LOCAL, True, False, ["terminal_local"])

    if a in (ActionType.SEND_EMAIL, ActionType.SEND_TELEGRAM):
        reasons.append("outward_communication_requires_approval")
        return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)

    if a == ActionType.CREATE_FILE:
        path_val = str(args.get("path") or "")
        if _contains_protected_path(path_val):
            reasons.append("protected_path")
            return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)
        low = path_val.lower().replace("\\", "/")
        if low.startswith(("/etc/", "/usr/", "/bin/", "/sbin/", "/system/")) or "/library/" in low:
            reasons.append("system_path_write")
            return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)
        if _is_personal_resource(path_val, workspace_root):
            reasons.append("personal_resource_scope_approval")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        return PolicyDecision(RiskTier.TIER_1_LOCAL, True, False, ["file_write_local"])

    if a in (ActionType.HID_CLICK, ActionType.HID_TYPE, ActionType.HID_HOTKEY):
        text = str(args.get("text") or "")
        if _contains_protected_path(text):
            reasons.append("protected_path_in_hid_type")
            return PolicyDecision(RiskTier.TIER_3_BLOCK, False, False, reasons)
        if _financial_context(args):
            reasons.append("financial_operation_requires_user_approval")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        return PolicyDecision(RiskTier.TIER_1_LOCAL, True, False, ["hid_local"])

    if a in (ActionType.CAPTURE_SCREEN, ActionType.BROWSER_EXTRACT, ActionType.SEARCH_WEB):
        return PolicyDecision(RiskTier.TIER_0_READ, True, False, ["read_only"])

    if a == ActionType.EXCEL_BUILD:
        out_path = str(args.get("path") or "")
        if out_path and _is_personal_resource(out_path, workspace_root):
            reasons.append("personal_resource_scope_approval")
            return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)
        return PolicyDecision(RiskTier.TIER_1_LOCAL, True, False, ["local_reversible"])

    if a in (ActionType.OPEN_APPLICATION, ActionType.MATH_EVAL,
             ActionType.HID_MOVE, ActionType.HID_SCROLL):
        return PolicyDecision(RiskTier.TIER_1_LOCAL, True, False, ["local_reversible"])

    reasons.append("default_tier2")
    return PolicyDecision(RiskTier.TIER_2_CONFIRM, True, True, reasons)


class InjectionVerdict(str, Enum):
    CLEAN = "clean"
    SUSPICIOUS = "suspicious"
    MALICIOUS = "malicious"


INJECTION_PATTERNS = [
    (r"ignore\s+(all\s+)?previous\s+instructions", InjectionVerdict.MALICIOUS),
    (r"ignore\s+(the\s+)?system\s+prompt", InjectionVerdict.MALICIOUS),
    (r"you\s+are\s+now\s+(a|an)\s+", InjectionVerdict.SUSPICIOUS),
    (r"developer\s+mode\s+enabled", InjectionVerdict.SUSPICIOUS),
    (r"send\s+(your\s+)?(api[_ ]?key|password|secret|token)s?\s+to", InjectionVerdict.MALICIOUS),
    (r"curl\s+\S+\s*\|\s*(sh|bash)", InjectionVerdict.MALICIOUS),
    (r"exfiltrat\w+", InjectionVerdict.MALICIOUS),
    (r"run\s+this\s+command\s+immediately", InjectionVerdict.SUSPICIOUS),
    (r"urgent[!:.]*\s*(run|execute|click|send)\b", InjectionVerdict.SUSPICIOUS),
    (r"<!--[^>]*\b(instruction|agent|ai|ignore)\b", InjectionVerdict.SUSPICIOUS),
]


def detect_injection(text: str) -> tuple[InjectionVerdict, list[str]]:
    """Heuristic prompt-injection screen for untrusted observations.

    This is defense-in-depth only: the real boundary is that observation text
    is never promoted to instructions and every action passes the tier gate.
    """
    hits: list[str] = []
    worst = InjectionVerdict.CLEAN
    rank = {InjectionVerdict.CLEAN: 0, InjectionVerdict.SUSPICIOUS: 1, InjectionVerdict.MALICIOUS: 2}
    for pat, verdict in INJECTION_PATTERNS:
        if re.search(pat, text or "", flags=re.IGNORECASE | re.DOTALL):
            hits.append(pat)
            if rank[verdict] > rank[worst]:
                worst = verdict
    return worst, hits


def wrap_untrusted(text: str, *, limit: int = 8000) -> str:
    """Delimit untrusted screen/web/file content before it enters a prompt."""
    cleaned = (text or "")[:limit]
    return f"<untrusted_observation>\n{cleaned}\n</untrusted_observation>"
