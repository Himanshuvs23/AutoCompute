"""Common OS adapter interface (macOS now, Windows later)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Observation:
    active_app: str = ""
    window_title: str = ""
    cursor_x: int = 0
    cursor_y: int = 0
    screen_width: int = 0
    screen_height: int = 0
    a11y_tree: list[dict[str, Any]] = field(default_factory=list)
    screenshot_b64: str | None = None

    def to_dict(self, task_id: str) -> dict[str, Any]:
        return {
            "type": "screen_observation",
            "task_id": task_id,
            "active_app": self.active_app,
            "window_title": self.window_title,
            "cursor_x": self.cursor_x,
            "cursor_y": self.cursor_y,
            "screen_width": self.screen_width,
            "screen_height": self.screen_height,
            "a11y_tree": self.a11y_tree,
            "screenshot_b64": self.screenshot_b64,
        }


class OSAdapter(ABC):
    """Everything the agent needs from the operating system."""

    name: str = "abstract"

    @abstractmethod
    def capture_observation(self) -> Observation:
        """Screenshot (compressed) + OS accessibility tree + cursor/window."""

    @abstractmethod
    def move_mouse(self, x: int, y: int) -> None:
        """Synthetic (tagged) mouse move."""

    @abstractmethod
    def click(self, x: int, y: int, *, button: str = "left", double: bool = False) -> None:
        ...

    @abstractmethod
    def type_text(self, text: str) -> None:
        ...

    @abstractmethod
    def hotkey(self, keys: list[str]) -> None:
        ...

    @abstractmethod
    def scroll(self, dx: int = 0, dy: int = 0) -> None:
        ...

    @abstractmethod
    def open_application(self, app_name: str) -> None:
        ...

    @abstractmethod
    def list_applications(self) -> list[str]:
        ...
