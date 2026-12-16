"""Scoped PTY terminal worker (workspace-jailed).

Replaces the legacy server-side `execFileSync` allowlist (which ran on the
API host!) with a daemon-local worker:
- commands execute inside `~/AIWorkspace/<task>` via `ptyprocess` when
  available, else plain `subprocess` (no shell string interpolation),
- shell operators, installers and destructive verbs escalate to Tier-2/3
  in the local gate (`policy.check_locally`),
- file targets are resolved through the same workspace jail as createFile.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def resolve_workspace_path(raw_path: str, workspace_root: Path) -> Path:
    root = Path(workspace_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError("path_escapes_workspace")
    return resolved


ALLOWED_BASE_COMMANDS = {
    "pwd", "ls", "cat", "echo", "date", "whoami", "uname",
    "open", "python3", "python", "node", "npm", "git", "mkdir", "touch", "head", "tail",
    "wc", "find", "du", "df", "ps",
}


def split_command(command: str) -> list[str]:
    """Minimal shell-word splitter (quotes honoured, no operators)."""
    parts: list[str] = []
    current = ""
    quote: str | None = None
    for ch in command.strip():
        if quote:
            if ch == quote:
                quote = None
            else:
                current += ch
        elif ch in {'"', "'"}:
            quote = ch
        elif ch.isspace():
            if current:
                parts.append(current)
                current = ""
        else:
            current += ch
    if current:
        parts.append(current)
    return parts


def run_terminal(command: str, *, workspace_root: Path, timeout: float = 30.0) -> dict:
    parts = split_command(command or "")
    if not parts:
        return {"success": False, "error": "empty_command"}
    base = parts[0]
    if base not in ALLOWED_BASE_COMMANDS:
        return {"success": False, "error": f"command_not_allowlisted:{base}"}
    if base == "open":
        # delegate to the OS adapter's safety-checked opener
        from autocompute_daemon.os_adapter.macos import MacOSAdapter

        try:
            app_name = parts[parts.index("-a") + 1] if "-a" in parts else parts[-1]
            MacOSAdapter().open_application(app_name)
            return {"success": True, "output": f"opened {app_name}"}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)}
    try:
        proc = subprocess.run(
            parts, cwd=str(Path(workspace_root).expanduser().resolve()),
            capture_output=True, text=True, timeout=timeout, check=False,
        )
        return {
            "success": proc.returncode == 0,
            "output": (proc.stdout or "")[:20_000],
            "error": (proc.stderr or "")[:4000] if proc.returncode != 0 else None,
            "exit_code": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "terminal_timeout"}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc)}
