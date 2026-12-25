"""GUI action schema + coordinate mapping (protocol v2).

Models return normalised coordinates (0–1000 over the screenshot); the
controller converts to CG points (top-left origin) using the display
size reported by the Swift helper, so Retina scaling is handled once,
here, and tested.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ActionType = Literal[
    "move", "click", "double_click", "right_click", "drag", "type",
    "hotkey", "scroll", "activate_app", "move_to_trash", "wait", "done", "fail",
]


class GuiAction(BaseModel):
    type: ActionType
    x: float | None = Field(default=None, description="Normalised 0-1000 coordinate")
    y: float | None = Field(default=None, description="Normalised 0-1000 coordinate")
    from_x: float | None = None
    from_y: float | None = None
    text: str | None = None
    keys: list[str] = Field(default_factory=list)
    app_name: str | None = None
    path: str | None = None
    bundle_id: str | None = None
    dx: int = 0
    dy: int = 0
    seconds: float = 1.0
    label: str = ""
    reason: str = ""


def normalised_to_points(nx: float, ny: float, display_w_pt: float, display_h_pt: float) -> tuple[float, float]:
    """Map model coordinates (0-1000 over the full-display image) to points."""
    cx = max(0.0, min(1000.0, nx))
    cy = max(0.0, min(1000.0, ny))
    return (cx / 1000.0) * display_w_pt, (cy / 1000.0) * display_h_pt


def points_to_normalised(x: float, y: float, display_w_pt: float, display_h_pt: float) -> tuple[float, float]:
    if display_w_pt <= 0 or display_h_pt <= 0:
        return 0.0, 0.0
    return (x / display_w_pt) * 1000.0, (y / display_h_pt) * 1000.0
