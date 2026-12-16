"""OS adapter package: one implementation per platform behind a common ABC."""

from __future__ import annotations

import sys

from autocompute_daemon.os_adapter.base import OSAdapter


def get_adapter(platform: str | None = None) -> OSAdapter:
    """Return the adapter for `platform` (defaults to the host platform).

    macOS is the production target; Windows is a seam implementation;
    other platforms raise so misconfiguration fails loudly at startup.
    """
    plat = platform or sys.platform
    if plat == "darwin":
        from autocompute_daemon.os_adapter.macos import MacOSAdapter

        return MacOSAdapter()
    if plat == "win32":
        from autocompute_daemon.os_adapter.windows import WindowsAdapter

        return WindowsAdapter()
    raise RuntimeError(f"unsupported platform for AutoCompute daemon: {plat}")


__all__ = ["OSAdapter", "get_adapter"]
