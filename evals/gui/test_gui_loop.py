"""GUI loop evals (mocked display): the loop must act, verify, and abstain.

Live-display variants are opt-in (AUTOCOMPUTE_GUI_LIVE=1) and are not run
in CI; these mocked evals gate every PR on loop correctness.
"""

import os
import queue

import pytest
from autocompute_controller.loop import GuiLoop
from autocompute_controller.protocol import GuiAction

LIVE = os.environ.get("AUTOCOMPUTE_GUI_LIVE") == "1"


class ScriptedDecider:
    """Plays a fixed action script regardless of observation."""

    def __init__(self, script: list[GuiAction]) -> None:
        self.script = script
        self.i = 0

    def decide(self, observation, goal, history):
        action = self.script[min(self.i, len(self.script) - 1)]
        self.i += 1
        return action


class FakeDisplayClient:
    """Simulates a screen whose hash changes after each HID action."""

    def __init__(self) -> None:
        self.events: queue.Queue = queue.Queue()
        self.n = 0
        self.calls: list[str] = []

    def request(self, cmd, args=None, timeout=30):
        self.calls.append(cmd)
        if cmd == "capture":
            self.n += 1
            return {"screenshot_b64": f"frame-{self.n}", "display_width_pt": 1000,
                    "display_height_pt": 800, "active_app": "Fake",
                    "window_title": f"W{self.n}", "blocked_sensitive_app": False}
        if cmd == "ax_tree":
            return {"nodes": [], "name": "Fake"}
        return {"ok": True}


def test_eval_calculator_style_sequence_completes():
    script = [
        GuiAction(type="activate_app", app_name="Calculator", label="Opening Calculator"),
        GuiAction(type="click", x=400, y=600, label="Tapping 7"),
        GuiAction(type="click", x=500, y=600, label="Tapping +"),
        GuiAction(type="click", x=600, y=600, label="Tapping 5"),
        GuiAction(type="click", x=600, y=700, label="Tapping ="),
        GuiAction(type="done", reason="12 shown"),
    ]
    client = FakeDisplayClient()
    outcome = GuiLoop(client, ScriptedDecider(script), max_steps=10).run(
        "open Calculator and compute 7 + 5")
    assert outcome["status"] == "completed"
    assert client.calls.count("activate_app") == 1
    assert client.calls.count("mouse_click") == 4
    assert all(step["verified"] for step in outcome["steps"][:-1])


def test_eval_sensitive_screen_aborts_without_actions():
    class BlockedClient(FakeDisplayClient):
        def request(self, cmd, args=None, timeout=30):
            self.calls.append(cmd)
            if cmd == "capture":
                return {"blocked_sensitive_app": True, "active_app": "1Password",
                        "screenshot_b64": None}
            if cmd == "ax_tree":
                return {"nodes": [], "name": "1Password"}
            return {"ok": True}

    client = BlockedClient()
    outcome = GuiLoop(client, ScriptedDecider([GuiAction(type="click", x=1, y=1)]),
                      max_steps=3).run("log in")
    assert outcome["status"] == "failed"
    assert "mouse_click" not in client.calls


def test_eval_takeover_mid_task_pauses_safely():
    class TakeoverAfterFirst(FakeDisplayClient):
        def request(self, cmd, args=None, timeout=30):
            result = super().request(cmd, args, timeout)
            if cmd == "mouse_move":
                self.events.put({"type": "takeover", "reason": "physical_mouse"})
            return result

    script = [GuiAction(type="move", x=100, y=100),
              GuiAction(type="click", x=200, y=200),
              GuiAction(type="done", reason="done")]
    outcome = GuiLoop(TakeoverAfterFirst(), ScriptedDecider(script), max_steps=5).run("click ok")
    assert outcome["status"] == "paused_human_takeover"


@pytest.mark.skipif(not LIVE, reason="live GUI evals are opt-in (AUTOCOMPUTE_GUI_LIVE=1)")
def test_eval_live_capture_when_granted():
    from autocompute_controller.client import SwiftHelperClient
    from autocompute_controller.main import default_helper_path

    with SwiftHelperClient(default_helper_path()) as client:
        capture = client.capture()
        assert capture.get("screenshot_b64") or capture.get("blocked_sensitive_app")
