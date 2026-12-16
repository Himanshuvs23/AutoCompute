"""Hardware takeover decision logic — pure, platform-independent, unit-tested.

Every synthetic HID event AutoCompute injects is tagged with
`kCGEventSourceUserData = 0xA1A9E47` (macOS) / `dwExtraInfo` (Windows).
Anything arriving *without* that tag is a physical human event. The instant
the human touches the mouse/keyboard, hovers the Takeover Plane, or presses
the panic hotkey, synthetic control must yield — locally, in milliseconds,
before any cloud round-trip could deliver another click.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from autocompute_protocol.messages import AGENT_EVENT_TAG, TakeoverReason


def is_synthetic(event_user_data: int | None) -> bool:
    return event_user_data == AGENT_EVENT_TAG


@dataclass(frozen=True)
class TakeoverDecision:
    takeover: bool
    reason: TakeoverReason | None = None

    @classmethod
    def none(cls) -> TakeoverDecision:
        return cls(takeover=False)

    @classmethod
    def yes(cls, reason: TakeoverReason) -> TakeoverDecision:
        return cls(takeover=True, reason=reason)


class TakeoverMonitor:
    """Stateful cursor-fight + plane-hover detector for one task."""

    def __init__(self, *, fight_threshold_px: float = 25.0, plane_height_px: int = 8) -> None:
        self.fight_threshold_px = fight_threshold_px
        self.plane_height_px = plane_height_px
        self.last_synthetic_pos: tuple[float, float] | None = None
        self.active = False

    def note_synthetic_move(self, x: float, y: float) -> None:
        self.last_synthetic_pos = (x, y)

    def in_takeover_plane(self, y: float) -> bool:
        return y < self.plane_height_px

    def on_mouse_event(
        self,
        *,
        user_data: int | None,
        x: float,
        y: float,
        kind: str = "moved",
    ) -> TakeoverDecision:
        if not self.active:
            return TakeoverDecision.none()
        if is_synthetic(user_data):
            if kind == "moved":
                self.note_synthetic_move(x, y)
            return TakeoverDecision.none()
        # Physical event from here on.
        if self.in_takeover_plane(y):
            return TakeoverDecision.yes(TakeoverReason.HOVER_PLANE)
        if self.last_synthetic_pos is not None:
            dx = x - self.last_synthetic_pos[0]
            dy = y - self.last_synthetic_pos[1]
            if math.hypot(dx, dy) > self.fight_threshold_px:
                return TakeoverDecision.yes(TakeoverReason.PHYSICAL_MOUSE)
        if kind in {"down", "click", "scroll"}:
            return TakeoverDecision.yes(TakeoverReason.PHYSICAL_MOUSE)
        return TakeoverDecision.none()

    def on_key_event(self, *, user_data: int | None, keysym: str = "") -> TakeoverDecision:
        if not self.active:
            return TakeoverDecision.none()
        if is_synthetic(user_data):
            return TakeoverDecision.none()
        return TakeoverDecision.yes(TakeoverReason.PHYSICAL_KEYBOARD)

    def on_panic_hotkey(self) -> TakeoverDecision:
        return TakeoverDecision.yes(TakeoverReason.PANIC_HOTKEY)

    def on_voice_stop(self) -> TakeoverDecision:
        return TakeoverDecision.yes(TakeoverReason.VOICE_STOP)
