"""macOS OS adapter (Quartz / ScreenCaptureKit / AXUIElement).

PyObjC imports are lazy: on machines without the `macos` extra (CI, Linux)
this module still imports and the adapter degrades to a headless stub whose
HID methods are no-ops returning an empty observation. The takeover hook is
installed via `CGEventTap` when Quartz is available (see `install_hook`).
"""

from __future__ import annotations

import base64
import logging
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from autocompute_protocol.messages import AGENT_EVENT_TAG

from autocompute_daemon.os_adapter.base import Observation, OSAdapter

log = logging.getLogger("autocompute.daemon.macos")


def _quartz():
    try:
        import Quartz  # type: ignore

        return Quartz
    except Exception:  # noqa: BLE001
        return None


class MacOSAdapter(OSAdapter):
    name = "macos"

    def __init__(self) -> None:
        self._on_takeover: Callable[[str, float, float], None] | None = None
        self._tap_ref = None
        self._on_talk_key: Callable[[bool, bool], None] | None = None

    def set_talk_callbacks(self, on_key: Callable[[bool, bool], None]) -> None:
        """Register a Ctrl+Space hold detector feed: on_key(ctrl_down, space_down)."""
        self._on_talk_key = on_key

    # -- observation -------------------------------------------------------
    def capture_observation(self) -> Observation:
        Quartz = _quartz()
        if Quartz is None or sys.platform != "darwin":
            return Observation()
        try:
            return self._capture_with_quartz(Quartz)
        except Exception as exc:  # noqa: BLE001
            log.warning("screen capture failed: %s", exc)
            return Observation()

    def _capture_with_quartz(self, Quartz) -> Observation:
        # Frontmost app + window title via NSWorkspace (best-effort).
        active_app, window_title = "", ""
        try:
            from AppKit import NSWorkspace  # type: ignore

            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            if app is not None:
                active_app = str(app.localizedName() or "")
        except Exception as exc:  # noqa: BLE001
            log.debug("frontmost app lookup failed: %s", exc)

        # Full-display image -> JPEG (keeps VLM payloads small).
        screenshot_b64: str | None = None
        try:
            displays = Quartz.CGGetActiveDisplayList(5, None, None)
            if displays and displays[1] > 0:
                image = Quartz.CGDisplayCreateImage(displays[0])
                if image is not None:
                    rep = Quartz.NSBitmapImageRep.alloc().initWithCGImage_(image)
                    data = rep.representationUsingType_properties_(
                        Quartz.NSBitmapImageFileTypeJPEG, {Quartz.NSImageCompressionFactor: 0.7}
                    )
                    if data is not None:
                        screenshot_b64 = base64.b64encode(bytes(data)).decode()
        except Exception as exc:  # noqa: BLE001
            log.debug("screenshot encode failed: %s", exc)

        a11y = self._a11y_tree()
        return Observation(
            active_app=active_app,
            window_title=window_title,
            a11y_tree=a11y,
            screenshot_b64=screenshot_b64,
        )

    def _a11y_tree(self) -> list[dict[str, Any]]:
        """Best-effort AXUIElement walk of the frontmost app (depth-limited)."""
        try:
            from AppKit import NSWorkspace  # type: ignore
            from ApplicationServices import (  # type: ignore
                AXUIElementCopyAttributeValue,
                AXUIElementCreateApplication,
            )
        except Exception:  # noqa: BLE001
            return []
        try:
            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            if app is None:
                return []
            ax_app = AXUIElementCreateApplication(int(app.processIdentifier()))
            out: list[dict[str, Any]] = []

            def attr(el, name):
                err, val = AXUIElementCopyAttributeValue(el, name, None)
                return val if err == 0 else None

            def walk(el, depth: int = 0) -> None:
                if depth > 4 or len(out) >= 120:
                    return
                role = attr(el, "AXRole")
                title = attr(el, "AXTitle") or attr(el, "AXDescription") or ""
                value = attr(el, "AXValue")
                out.append({
                    "role": str(role or ""),
                    "title": str(title)[:120],
                    "value": str(value)[:200] if value is not None else "",
                    "depth": depth,
                })
                for child in attr(el, "AXChildren") or []:
                    walk(child, depth + 1)

            walk(ax_app)
            return out
        except Exception as exc:  # noqa: BLE001
            log.debug("a11y walk failed: %s", exc)
            return []

    # -- synthetic HID (tagged) -------------------------------------------
    def _post(self, event) -> None:
        Quartz = _quartz()
        if Quartz is None:
            return
        src = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateCombinedSessionState)
        Quartz.CGEventSetSourceIdentifier(event, src, AGENT_EVENT_TAG) if hasattr(
            Quartz, "CGEventSetSourceIdentifier") else None
        # Tag via user-data field (read back by our own CGEventTap).
        try:
            Quartz.CGEventSetIntegerValueField(event, Quartz.kCGEventSourceUserData, AGENT_EVENT_TAG)
        except Exception as exc:  # noqa: BLE001
            log.debug("event tagging unavailable: %s", exc)
        Quartz.CGEventPost(Quartz.kCGEventSourceStateCombinedSessionState, event)

    def move_mouse(self, x: int, y: int) -> None:
        Quartz = _quartz()
        if Quartz is None:
            return
        point = Quartz.CGPointMake(float(x), float(y))
        event = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, point, 0)
        if event:
            self._post(event)

    def click(self, x: int, y: int, *, button: str = "left", double: bool = False) -> None:
        Quartz = _quartz()
        if Quartz is None:
            return
        point = Quartz.CGPointMake(float(x), float(y))
        btn = Quartz.kCGMouseButtonLeft if button == "left" else Quartz.kCGMouseButtonRight
        for etype in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
            if button == "right":
                etype = (Quartz.kCGEventRightMouseDown if etype == Quartz.kCGEventLeftMouseDown
                         else Quartz.kCGEventRightMouseUp)
            event = Quartz.CGEventCreateMouseEvent(None, etype, point, btn)
            if event:
                self._post(event)

    def type_text(self, text: str) -> None:
        Quartz = _quartz()
        if Quartz is None:
            return
        for ch in text:
            event = Quartz.CGEventCreateKeyboardEvent(None, ord(ch), True)
            if event:
                self._post(event)
            event_up = Quartz.CGEventCreateKeyboardEvent(None, ord(ch), False)
            if event_up:
                self._post(event_up)

    def hotkey(self, keys: list[str]) -> None:
        Quartz = _quartz()
        if Quartz is None:
            return
        keymap = {
            "cmd": 55, "command": 55, "shift": 56, "option": 58, "alt": 58,
            "control": 59, "ctrl": 59, "escape": 53, "esc": 53, "space": 49,
            "enter": 36, "return": 36, "tab": 48,
        }
        flags = 0
        events = []
        for k in keys:
            code = keymap.get(k.lower())
            if code is None and len(k) == 1:
                code = ord(k.lower())
            if code is None:
                continue
            if k.lower() in {"cmd", "command"}:
                flags |= Quartz.kCGEventFlagMaskCommand
            elif k.lower() == "shift":
                flags |= Quartz.kCGEventFlagMaskShift
            elif k.lower() in {"option", "alt"}:
                flags |= Quartz.kCGEventFlagMaskAlternate
            elif k.lower() in {"control", "ctrl"}:
                flags |= Quartz.kCGEventFlagMaskControl
            events.append(code)
        for code in events:
            for down in (True, False):
                event = Quartz.CGEventCreateKeyboardEvent(None, code, down)
                if event:
                    Quartz.CGEventSetFlags(event, flags)
                    self._post(event)

    def scroll(self, dx: int = 0, dy: int = 0) -> None:
        Quartz = _quartz()
        if Quartz is None:
            return
        for wheel, delta in ((1, -dy), (0, -dx)):
            if delta:
                event = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 1, int(delta))
                if event:
                    self._post(event)

    # -- apps ---------------------------------------------------------------
    def open_application(self, app_name: str) -> None:
        if any(c in app_name for c in "/\\;&|><`$"):
            raise ValueError("unsafe_app_name")
        subprocess.run(["open", "-a", app_name], check=True, capture_output=True, timeout=20)

    def list_applications(self) -> list[str]:
        if sys.platform != "darwin":
            return []
        try:
            out = subprocess.run(
                ["ls", "/Applications"], capture_output=True, text=True, timeout=10, check=False,
            )
            return [line.removesuffix(".app") for line in out.stdout.splitlines() if line.strip()]
        except Exception:  # noqa: BLE001
            return []

    # -- hardware takeover hook ---------------------------------------------
    def install_hook(self, on_takeover: Callable[[str, float, float], None]) -> bool:
        """Install a CGEventTap that reports untagged (physical) events.

        Returns False when Quartz/permissions are unavailable (dev/CI); the
        pure TakeoverMonitor logic is still exercised by unit tests and the
        Electron overlay plane still provides hover detection.
        """
        Quartz = _quartz()
        if Quartz is None:
            return False
        self._on_takeover = on_takeover

        def callback(_proxy, etype, event, _refcon):
            try:
                tag = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUserData)
                loc = Quartz.CGEventGetLocation(event)
                if int(tag) != AGENT_EVENT_TAG:
                    kind = {Quartz.kCGEventMouseMoved: "moved",
                            Quartz.kCGEventLeftMouseDown: "down",
                            Quartz.kCGEventRightMouseDown: "down"}.get(etype, "key")
                    if self._on_takeover:
                        self._on_takeover(kind, float(loc.x), float(loc.y))
            except Exception as exc:  # noqa: BLE001
                log.debug("takeover tap callback error: %s", exc)
            return event

        mask = (
            Quartz.CGEventMaskBit(Quartz.kCGEventMouseMoved)
            | Quartz.CGEventMaskBit(Quartz.kCGEventLeftMouseDown)
            | Quartz.CGEventMaskBit(Quartz.kCGEventRightMouseDown)
            | Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown)
            | Quartz.CGEventMaskBit(Quartz.kCGEventKeyUp)
            | Quartz.CGEventMaskBit(Quartz.kCGEventScrollWheel)
        )
        tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap, 0, mask, callback, None,
        )
        if tap is None:
            log.warning("CGEventTapCreate failed — check Accessibility permission")
            return False
        self._tap_ref = tap
        source = Quartz.CFMachPortCreateRunLoopSource(Quartz.kCFAllocatorDefault, tap, 0)
        Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), source, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(tap, True)
        return True
