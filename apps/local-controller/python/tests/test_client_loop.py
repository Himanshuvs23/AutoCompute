"""SwiftHelperClient tests against a fake helper subprocess + GuiLoop test."""

from __future__ import annotations

import queue
import sys
import textwrap
from pathlib import Path

from autocompute_controller.client import SwiftHelperClient
from autocompute_controller.loop import GuiLoop
from autocompute_controller.protocol import GuiAction

FAKE_HELPER = textwrap.dedent('''
    import sys, json
    counter = {"n": 0}
    for line in sys.stdin:
        req = json.loads(line)
        cmd, rid = req["cmd"], req["id"]
        if cmd == "ping":
            result = {"pong": True, "version": "fake"}
        elif cmd == "capture":
            counter["n"] += 1
            result = {"screenshot_b64": f"Zm9vL{counter['n']}", "display_width_pt": 1000,
                      "display_height_pt": 800, "active_app": "Fake", "window_title": f"W{counter['n']}",
                      "blocked_sensitive_app": False}
        elif cmd == "ax_tree":
            result = {"nodes": [], "name": "Fake"}
        elif cmd == "mouse_click":
            print(json.dumps({"type": "cursor", "x": req["args"]["x"], "y": req["args"]["y"], "label": "Clicking"}), flush=True)
            result = {"clicked": True}
        else:
            result = {"ok_cmd": cmd}
        print(json.dumps({"id": rid, "ok": True, "result": result}), flush=True)
''')


def _write_fake_helper(tmp_path: Path) -> str:
    script = tmp_path / "fake_helper.py"
    script.write_text(FAKE_HELPER)
    return f"{sys.executable} {script}"  # helper path with arg is not supported; use shim below


def _make_helper(tmp_path: Path) -> str:
    script = tmp_path / "fake_helper.py"
    script.write_text(FAKE_HELPER)
    shim = tmp_path / "fake_helper.sh"
    shim.write_text(f"#!/bin/sh\nexec {sys.executable} {script}\n")
    shim.chmod(0o755)
    return str(shim)


def test_client_ping_capture_and_events(tmp_path: Path):
    with SwiftHelperClient(_make_helper(tmp_path)) as client:
        assert client.ping()["pong"] is True
        capture = client.capture()
        assert capture["display_width_pt"] == 1000
        client.request("mouse_click", {"x": 500, "y": 400})
        event = client.events.get(timeout=5)
        assert event["type"] == "cursor" and event["x"] == 500


class FakeDecider:
    def __init__(self) -> None:
        self._actions = [
            GuiAction(type="click", x=500, y=500, label="Clicking OK"),
            GuiAction(type="done", reason="clicked and verified"),
        ]
        self._i = 0

    def decide(self, observation, goal, history):
        action = self._actions[min(self._i, len(self._actions) - 1)]
        self._i += 1
        return action


def test_loop_annotates_before_click_and_completes(tmp_path: Path):
    calls: list[str] = []

    class FakeClient:
        def __init__(self) -> None:
            self.events: queue.Queue = queue.Queue()
            self.n = 0

        def request(self, cmd, args=None, timeout=30):
            calls.append(cmd)
            if cmd == "capture":
                self.n += 1
                return {"screenshot_b64": f"Zm9v{self.n}", "display_width_pt": 1000,
                        "display_height_pt": 800, "active_app": "Fake",
                        "window_title": f"W{self.n}", "blocked_sensitive_app": False}
            if cmd == "ax_tree":
                return {"nodes": [], "name": "Fake"}
            return {"ok": True}

    loop = GuiLoop(FakeClient(), FakeDecider(), max_steps=5)
    outcome = loop.run("click the ok button")
    assert outcome["status"] == "completed"
    assert outcome["steps"][0]["verified"] is True
    # annotation must be requested before the click executes
    assert calls.index("annotate") < calls.index("mouse_click")
