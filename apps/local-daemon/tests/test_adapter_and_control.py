import asyncio
import json
from pathlib import Path

import pytest

from autocompute_daemon.config import DaemonConfig
from autocompute_daemon.main import Daemon
from autocompute_daemon.os_adapter import get_adapter
from autocompute_daemon.os_adapter.macos import MacOSAdapter
from autocompute_daemon.os_adapter.windows import WindowsAdapter


def test_adapter_factory_platforms():
    assert isinstance(get_adapter("darwin"), MacOSAdapter)
    assert isinstance(get_adapter("win32"), WindowsAdapter)
    with pytest.raises(RuntimeError):
        get_adapter("linux")


def test_windows_adapter_seam_is_safe_noop(tmp_path: Path):
    adapter = WindowsAdapter()
    obs = adapter.capture_observation()
    assert obs.active_app == ""
    adapter.move_mouse(10, 10)  # seam: must not raise off-Windows


def _daemon(tmp_path: Path) -> Daemon:
    d = Daemon(config=DaemonConfig(workspace_root=tmp_path), adapter=MacOSAdapter())
    d._send = asyncio.Queue()
    d.current_task_id = "task-1"
    d.monitor.active = True
    return d


def test_control_line_takeover_emits_event(tmp_path: Path):
    d = _daemon(tmp_path)
    assert d.handle_control_line('{"type":"takeover","reason":"hover"}') is True
    event = d._send.get_nowait()
    assert event["type"] == "takeover_event"
    assert event["task_id"] == "task-1"


def test_control_line_voice_stop_emits_takeover(tmp_path: Path):
    d = _daemon(tmp_path)
    line = json.dumps({"type": "voice_transcript", "transcript": "stop", "task_id": "task-1"})
    assert d.handle_control_line(line) is True
    event = d._send.get_nowait()
    assert event["type"] == "takeover_event"


def test_control_line_garbage_rejected(tmp_path: Path):
    d = _daemon(tmp_path)
    assert d.handle_control_line("not json") is False
    assert d.handle_control_line("") is False
    assert d.handle_control_line('{"type":"unknown"}') is False
