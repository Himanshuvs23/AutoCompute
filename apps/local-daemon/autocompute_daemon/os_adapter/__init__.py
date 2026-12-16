"""OS adapter package: one implementation per platform behind a common ABC.

macOS first (ScreenCaptureKit/Quartz + AXUIElement); Windows follows behind
the same interface (Win32 SendInput + UI Automation + DXGI duplication).
"""

from autocompute_daemon.os_adapter.base import OSAdapter

__all__ = ["OSAdapter"]
