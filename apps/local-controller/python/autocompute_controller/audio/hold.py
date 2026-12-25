"""Hold-to-talk detector (Ctrl+Space) with a 300 ms confirmation window.

Semantics (all timestamps are monotonic milliseconds):
- press Ctrl+Space → `candidate` (recorder starts buffering immediately,
  so no audio is lost, but nothing is pasted/dispatched yet)
- still held after `min_hold_ms` (default 300) → `start` (confirmed)
- released before confirmation → `ignore` (accidental tap: discard)
- released while active → `stop` (finalize dictation)

The daemon schedules `confirm()` with a timer because key events alone
may not arrive while the keys are simply held.
"""

from __future__ import annotations

import time


def _now_ms() -> float:
    return time.monotonic() * 1000.0


class HoldToTalkDetector:
    def __init__(self, min_hold_ms: float = 300.0) -> None:
        self.min_hold_ms = float(min_hold_ms)
        self._ctrl = False
        self._space = False
        self.state = "idle"  # idle | candidate | active
        self._candidate_since_ms: float | None = None

    @property
    def active(self) -> bool:
        return self.state == "active"

    @property
    def candidate(self) -> bool:
        return self.state == "candidate"

    def _confirm_if_ready(self, now_ms: float) -> str | None:
        if (self.state == "candidate" and self._candidate_since_ms is not None
                and now_ms - self._candidate_since_ms >= self.min_hold_ms):
            self.state = "active"
            return "start"
        return None

    def confirm(self, now_ms: float | None = None) -> str | None:
        """Timer tick: promote candidate → active once min_hold elapsed."""
        return self._confirm_if_ready(_now_ms() if now_ms is None else now_ms)

    def feed(self, *, ctrl: bool, space_down: bool, now_ms: float | None = None) -> str | None:
        now = _now_ms() if now_ms is None else now_ms
        self._ctrl = ctrl
        self._space = space_down
        pressed = self._ctrl and self._space
        if pressed:
            if self.state == "idle":
                self.state = "candidate"
                self._candidate_since_ms = now
                return "candidate"
            return self._confirm_if_ready(now)
        # released (space up or ctrl up)
        if self.state == "active":
            self.state = "idle"
            self._candidate_since_ms = None
            return "stop"
        if self.state == "candidate":
            self.state = "idle"
            self._candidate_since_ms = None
            return "ignore"
        return None

    def feed_key(self, key: str, down: bool, now_ms: float | None = None) -> str | None:
        """Convenience for name-based events (tests, non-mac seams)."""
        if key == "ctrl":
            self._ctrl = down
        elif key == "space":
            self._space = down
        else:
            return None
        return self.feed(ctrl=self._ctrl, space_down=self._space, now_ms=now_ms)
