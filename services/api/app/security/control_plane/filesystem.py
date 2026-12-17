"""Filesystem security manager: scoped roots, traversal/symlink defence.

Enforcement is by *resolved* path (symlinks resolved via Path.resolve),
never by raw string prefix alone. Delete is separate from write and
permanent delete is always denied (Trash-only constitution).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from app.security.policy import _contains_protected_path

ALLOWED_EXTENSIONS = {
    ".txt", ".md", ".csv", ".json", ".xlsx", ".pdf", ".png", ".jpg",
    ".jpeg", ".html", ".py", ".js", ".ts", ".tsx", ".yaml", ".yml",
}
MAX_FILE_BYTES = 25 * 1024 * 1024


def resolve_scoped(path: str, allowed_roots: list[str]) -> Path | None:
    """Resolve `path` and require it inside one of the allowed roots."""
    candidate = Path(os.path.expanduser(path))
    try:
        resolved = candidate.resolve()
    except Exception:  # noqa: BLE001
        return None
    for root in allowed_roots:
        root_resolved = Path(os.path.expanduser(root)).resolve()
        if resolved == root_resolved or root_resolved in resolved.parents:
            return resolved
    return None


def check_file_operation(
    operation: str,  # read|write|delete|execute
    path: str,
    allowed_roots: list[str],
    *,
    size_bytes: int | None = None,
) -> tuple[bool, str]:
    if _contains_protected_path(path):
        return False, "protected_path"
    if operation == "delete":
        return False, "permanent_delete_blocked_trash_only"
    resolved = resolve_scoped(path, allowed_roots)
    if resolved is None:
        return False, "outside_allowed_roots"
    if operation == "execute":
        return False, "execute_not_permitted"
    if size_bytes is not None and size_bytes > MAX_FILE_BYTES:
        return False, "file_too_large"
    if operation == "write":
        suffix = resolved.suffix.lower()
        if suffix and suffix not in ALLOWED_EXTENSIONS:
            return False, f"extension_not_allowed:{suffix}"
    return True, "ok"


_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str) -> str:
    base = Path(name).name
    cleaned = _SAFE_NAME.sub("_", base).strip("._") or "file"
    return cleaned[:128]


def atomic_write(path: Path, content: bytes) -> Path:
    """Write via a temp sibling + os.replace (no partial files)."""
    tmp = path.with_suffix(path.suffix + ".tmp-autocompute")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(content)
    os.replace(tmp, path)
    return path
