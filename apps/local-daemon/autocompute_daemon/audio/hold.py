"""Hold-to-talk detector (Ctrl+Space) — pure logic, unit-tested.

The macOS `CGEventTap` reports keydown/keyup with modifier flags; this
detector turns that stream into `start`/`stop` dictation transitions.
Press Ctrl+Space and hold → start. Release Space (or Ctrl) → stop.
"""

from __future__ import annotations


class HoldToTalkDetector:
    def __init__(self) -> None:
        self._ctrl = False
        self._space = False
        self.active = False

    def feed(self, *, ctrl: bool, space_down: bool) -> str | None:
        """Feed one key event. Returns "start", "stop", or None."""
        self._ctrl = ctrl
        if space_down and ctrl and not self._space:
            self._space = True
            if not self.active:
                self.active = True
                return "start"
            return None
        if not space_down:
            self._space = False
        if self.active and (not ctrl or not self._space):
            self.active = False
            return "stop"
        return None

    def feed_key(self, key: str, down: bool) -> str | None:
        """Convenience for name-based events (tests, non-mac seams)."""
        changed = False
        if key == "ctrl":
            self._ctrl = down
            changed = True
        elif key == "space":
            self._space = down
            changed = True
        if not changed:
            return None
        if self._ctrl and self._space and not self.active:
            self.active = True
            return "start"
        if self.active and not (self._ctrl and self._space):
            self.active = False
            return "stop"
        return None
