"""Windows OS adapter — seam implementation.

The macOS adapter is the primary target. This adapter keeps the
`OSAdapter` contract honest on Windows: observation/HID are no-ops with
clear logging until the native pieces land:

- synthetic input: Win32 `SendInput` with `dwExtraInfo = AGENT_EVENT_TAG`
- hardware hook: `WH_MOUSE_LL` / `WH_KEYBOARD_LL` low-level hooks
  (same tag-discrimination logic as `TakeoverMonitor`)
- capture: DXGI Desktop Duplication; accessibility: UI Automation

`open_application` already works via `start` on an allowlisted name.
"""

from __future__ import annotations

import logging
import subprocess
import sys

from autocompute_daemon.os_adapter.base import Observation, OSAdapter

log = logging.getLogger("autocompute.daemon.windows")


class WindowsAdapter(OSAdapter):
    name = "windows"

    def capture_observation(self) -> Observation:
        log.debug("windows capture not implemented yet (DXGI seam)")
        return Observation()

    def move_mouse(self, x: int, y: int) -> None:
        log.debug("windows HID seam: move_mouse(%s, %s)", x, y)

    def click(self, x: int, y: int, *, button: str = "left", double: bool = False) -> None:
        log.debug("windows HID seam: click(%s, %s, %s)", x, y, button)

    def type_text(self, text: str) -> None:
        log.debug("windows HID seam: type_text(len=%s)", len(text))

    def hotkey(self, keys: list[str]) -> None:
        log.debug("windows HID seam: hotkey(%s)", keys)

    def scroll(self, dx: int = 0, dy: int = 0) -> None:
        log.debug("windows HID seam: scroll(%s, %s)", dx, dy)

    def open_application(self, app_name: str) -> None:
        if sys.platform != "win32":
            raise RuntimeError("windows adapter used off-platform")
        if any(c in app_name for c in "/\\;&|><`$"):
            raise ValueError("unsafe_app_name")
        subprocess.run(["cmd", "/c", "start", "", app_name], check=True,
                       capture_output=True, timeout=20)

    def list_applications(self) -> list[str]:
        return []
