"""Misc daemon tests: cursor-event emission from the executor."""

from pathlib import Path

from autocompute_protocol.messages import ActionCommand, ActionType

from autocompute_daemon.config import DaemonConfig
from autocompute_daemon.executor import DaemonExecutor
from autocompute_daemon.os_adapter.base import Observation, OSAdapter
from autocompute_daemon.os_adapter.takeover import TakeoverMonitor


class FakeAdapter(OSAdapter):
    name = "fake"

    def __init__(self) -> None:
        self.moves: list[tuple[int, int]] = []
        self.clicks: list[tuple[int, int]] = []

    def capture_observation(self) -> Observation:
        return Observation(active_app="Fake", window_title="Test")

    def move_mouse(self, x: int, y: int) -> None:
        self.moves.append((x, y))

    def click(self, x: int, y: int, *, button: str = "left", double: bool = False) -> None:
        self.clicks.append((x, y))

    def type_text(self, text: str) -> None:
        pass

    def hotkey(self, keys: list[str]) -> None:
        pass

    def scroll(self, dx: int = 0, dy: int = 0) -> None:
        pass

    def open_application(self, app_name: str) -> None:
        pass

    def list_applications(self) -> list[str]:
        return ["Fake"]


def test_cursor_events_emitted_on_move_and_click(tmp_path: Path):
    events: list[tuple[int, int, str]] = []
    adapter = FakeAdapter()
    executor = DaemonExecutor(
        adapter,
        config=DaemonConfig(workspace_root=tmp_path),
        monitor=TakeoverMonitor(),
        on_cursor=lambda x, y, label: events.append((x, y, label)),
    )
    move = ActionCommand(task_id="t1", action=ActionType.HID_MOVE, args={"x": 10, "y": 20})
    assert executor.execute(move).success is True
    click = ActionCommand(task_id="t1", action=ActionType.HID_CLICK,
                          args={"x": 30, "y": 40, "label": "Clicking Apply"})
    assert executor.execute(click).success is True
    assert adapter.moves == [(10, 20), (30, 40)]
    assert adapter.clicks == [(30, 40)]
    assert (30, 40, "Clicking Apply") in events
