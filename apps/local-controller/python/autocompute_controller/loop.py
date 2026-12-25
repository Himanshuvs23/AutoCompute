"""GUI control loop: observe → decide → annotate → policy → act → verify.

Deliberately a plain synchronous orchestrator in this slice; each phase is
a single function so it lifts directly into a LangGraph StateGraph
(inspect → decide → guard → execute → verify) next slice without changing
the Swift IPC contract.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue as queue_module
import time

from autocompute_controller.policy import check_action, detect_injection, is_financial_context
from autocompute_controller.protocol import GuiAction, normalised_to_points

log = logging.getLogger("autocompute.controller.loop")


def _hash(value: str | None) -> str:
    return hashlib.sha256((value or "").encode()).hexdigest()[:12]


class GuiLoop:
    def __init__(self, client, decider, *, max_steps: int = 25, annotate: bool = True,
                 execute: bool = True, confirmer=None, max_seconds: float = 300.0) -> None:
        self.client = client
        self.decider = decider
        self.max_steps = max_steps
        self.annotate_enabled = annotate
        self.execute_enabled = execute
        # Optional callable(action, verdict) -> bool for Tier-2 steps.
        # None means deny-by-default: consequential steps never auto-run.
        self.confirmer = confirmer
        self.max_seconds = max_seconds
        # Voice steering: transcripts pushed here (adapter threads feed
        # these) are consumed at the top of each step as guidance.
        self.steering: queue_module.Queue[str] = queue_module.Queue()
        self.voice_stop_requested = False

    # -- observation ---------------------------------------------------------
    def observe(self) -> dict:
        capture = self.client.request("capture", {"max_width": 1280}, timeout=30)
        try:
            ax = self.client.request("ax_tree", {"max_nodes": 150, "max_depth": 5}, timeout=20)
        except Exception:  # noqa: BLE001 - AX is best-effort enrichment
            ax = {"nodes": []}
        return {
            "screenshot_b64": capture.get("screenshot_b64") if not capture.get("blocked_sensitive_app") else None,
            "blocked_sensitive_app": bool(capture.get("blocked_sensitive_app")),
            "active_app": capture.get("active_app") or ax.get("name") or "",
            "window_title": capture.get("window_title") or ax.get("window_title") or "",
            "display_w_pt": float(capture.get("display_width_pt") or 0),
            "display_h_pt": float(capture.get("display_height_pt") or 0),
            "ax": ax,
            "capture_hash": _hash(capture.get("screenshot_b64") if isinstance(capture.get("screenshot_b64"), str) else None),
            "secure_field_present": any(
                bool(node.get("secure")) for node in (ax.get("nodes") or [])
            ),
        }

    def push_steering(self, transcript: str) -> None:
        """Feed a (partial or final) dictation transcript from any thread."""
        text = (transcript or "").strip()
        if not text:
            return
        if text.lower().rstrip(".! ") in {"stop", "pause", "take control", "takeover"}:
            self.voice_stop_requested = True
            return
        self.steering.put(text)

    def _drain_steering(self) -> str:
        items: list[str] = []
        while True:
            try:
                items.append(self.steering.get_nowait())
            except queue_module.Empty:
                break
        return " ".join(items[-3:])[-500:] if items else ""

    def _takeover_pending(self) -> bool:
        events = getattr(self.client, "events", None)
        if events is None:
            return False
        found = False
        while True:
            try:
                event = events.get_nowait()
            except Exception:  # noqa: BLE001 - queue.Empty
                break
            if isinstance(event, dict) and event.get("type") == "takeover":
                found = True
        return found

    # -- execution mapping -----------------------------------------------------
    def _points(self, action: GuiAction, obs: dict) -> tuple[float, float]:
        return normalised_to_points(action.x or 0, action.y or 0, obs["display_w_pt"], obs["display_h_pt"])

    def _annotate(self, action: GuiAction, obs: dict) -> None:
        if not self.annotate_enabled or action.x is None or action.y is None:
            return
        if action.type not in {"click", "double_click", "right_click", "drag"}:
            return  # typing/hotkeys/scroll get no screen marker
        if obs["display_w_pt"] <= 0:
            return
        x, y = self._points(action, obs)
        self.client.request("annotate", {
            "x": max(0.0, x - 80), "y": max(0.0, y - 40),
            "width": 160, "height": 80,
            "label": action.label or action.reason or action.type,
            "color": "green", "duration_ms": 300,  # static one-shot marker; cursor never follows it
        }, timeout=10)

    def _execute(self, action: GuiAction, obs: dict) -> None:
        t = action.type
        if t == "move":
            x, y = self._points(action, obs)
            self.client.request("mouse_move", {"x": x, "y": y, "label": action.label}, timeout=10)
        elif t in {"click", "double_click", "right_click"}:
            x, y = self._points(action, obs)
            self.client.request("mouse_click", {
                "x": x, "y": y,
                "button": "right" if t == "right_click" else "left",
                "double": t == "double_click",
                "label": action.label or "Clicking",
            }, timeout=15)
        elif t == "drag":
            fx, fy = normalised_to_points(action.from_x or 0, action.from_y or 0,
                                          obs["display_w_pt"], obs["display_h_pt"])
            tx, ty = self._points(action, obs)
            self.client.request("mouse_drag", {"from_x": fx, "from_y": fy, "to_x": tx, "to_y": ty}, timeout=20)
        elif t == "type":
            # Synthetic key events are unreliable in rich-text editors
            # (focus stealing + event filtering), so: try atomic
            # click+type, then verify via AX read-back; fall back to a
            # programmatic AX value set on the focused editable element.
            typed_ok = False
            try:
                self.client.request("click_and_type", {"text": action.text or ""}, timeout=30)
                _probe = self.client.request("ax_tree", {"max_nodes": 150, "max_depth": 5}, timeout=20)
                _blob = " ".join(
                    f"{n.get('title', '')} {n.get('value', '')}"
                    for n in (_probe.get("nodes") or [])
                )
                typed_ok = (action.text or "")[:24] in _blob
            except Exception:  # noqa: BLE001 - older helpers
                typed_ok = False
            if not typed_ok:
                try:
                    self.client.request("set_text_value", {"text": action.text or ""}, timeout=15)
                except Exception:  # noqa: BLE001
                    self.client.request("type_text", {"text": action.text or ""}, timeout=30)
        elif t == "hotkey":
            self.client.request("hotkey", {"keys": action.keys}, timeout=10)
        elif t == "scroll":
            self.client.request("scroll", {"dx": action.dx, "dy": action.dy}, timeout=10)
        elif t == "move_to_trash":
            self.client.request("trash", {"path": action.path or ""}, timeout=20)
        elif t == "activate_app":
            self.client.request("activate_app", {"name": action.app_name, "bundle_id": action.bundle_id}, timeout=15)
        elif t == "wait":
            time.sleep(min(max(action.seconds, 0.0), 5.0))

    # -- main loop ---------------------------------------------------------------
    def run(self, goal: str) -> dict:
        steps: list[dict] = []
        started_at = time.monotonic()
        seen_actions: dict[str, int] = {}
        for _ in range(self.max_steps):
            if time.monotonic() - started_at > self.max_seconds:
                return {"status": "failed", "steps": steps,
                        "summary": f"Execution budget exceeded ({self.max_seconds:.0f}s)."}
            if self.voice_stop_requested or self._takeover_pending():
                return {"status": "paused_human_takeover", "steps": steps,
                        "summary": "Human took control (voice or physical input); loop paused before acting."}
            _guidance = self._drain_steering()
            # Clear events that arrived while we were idle/observing so a
            # stale tap-side event cannot abort a fresh action.
            self._takeover_pending()
            obs = self.observe()
            _screen_text = " ".join([
                obs.get("window_title", ""), obs.get("active_app", ""),
                " ".join(str(n.get("title", "")) for n in (obs.get("ax") or {}).get("nodes", [])[:30]),
            ])
            if detect_injection(_screen_text) == "malicious":
                return {"status": "failed", "steps": steps,
                        "summary": "Prompt injection detected in on-screen content; "
                                   "treating it as untrusted data and stopping."}
            if obs["blocked_sensitive_app"]:
                return {"status": "failed", "steps": steps,
                        "summary": "Sensitive app on screen — refusing to observe or act."}
            _effective_goal = f"{goal}\n[voice steering] User just said: {_guidance}" if _guidance else goal
            action = self.decider.decide(obs, _effective_goal, steps)
            _action_key = hashlib.sha256(
                json.dumps(action.model_dump(), sort_keys=True, default=str).encode()
            ).hexdigest()[:12]
            seen_actions[_action_key] = seen_actions.get(_action_key, 0) + 1
            if seen_actions[_action_key] >= 3 and action.type not in {"done", "fail", "wait"}:
                return {"status": "failed", "steps": steps,
                        "summary": "Repeated-action circuit breaker: agent is stuck in a loop."}
            # EPHEMERAL FRAMES: screenshots live only in memory for this
            # step's decision. Drop the bytes now — nothing at any layer
            # (loop records, disk, DB, sync) may retain screenshot data.
            obs["screenshot_b64"] = None
            verdict = check_action(
                action.type, action.model_dump(),
                capture_blocked=obs["blocked_sensitive_app"],
                secure_field_present=obs.get("secure_field_present", False),
                financial_context=is_financial_context(
                    obs.get("window_title", ""), obs.get("active_app", ""),
                    action.label or "", action.text or ""),
            )
            if not verdict.allowed and not verdict.requires_approval:
                steps.append({"action": action.model_dump(), "verified": False,
                              "note": f"policy_blocked:{verdict.reason}"})
                return {"status": "failed", "steps": steps,
                        "summary": f"Blocked by safety policy: {verdict.reason}"}
            if verdict.requires_approval:
                approved = bool(self.confirmer(action, verdict)) if self.confirmer else False
                if not approved:
                    steps.append({"action": action.model_dump(), "verified": False,
                                  "note": f"approval_required:{verdict.reason}"})
                    return {"status": "blocked_approval_required", "steps": steps,
                            "summary": f"Consequential step needs you: {verdict.reason}. "
                                       "The agent prepared it but will not execute it alone."}
                steps.append({"action": action.model_dump(), "verified": True,
                              "note": f"user_approved:{verdict.reason}"})
                # fall through to annotate+execute for approved Tier-2 actions
                self._annotate(action, obs)
                if self.execute_enabled:
                    self._execute(action, obs)
                after = self.observe() if self.execute_enabled else obs
                after["screenshot_b64"] = None
                steps[-1]["verified"] = bool(
                    after["capture_hash"] != obs["capture_hash"]
                    or after["active_app"] != obs["active_app"])
                continue
            if action.type == "done":
                steps.append({"action": action.model_dump(), "verified": True, "note": action.reason})
                return {"status": "completed", "steps": steps,
                        "summary": action.reason or "Task completed."}
            if action.type == "fail":
                steps.append({"action": action.model_dump(), "verified": False, "note": action.reason})
                return {"status": "failed", "steps": steps,
                        "summary": action.reason or "Agent reported failure."}

            self._annotate(action, obs)
            # Events drained already at step start; a genuine grab during
            # annotation/execution is caught on the next step's check.
            if self.voice_stop_requested:
                return {"status": "paused_human_takeover", "steps": steps,
                        "summary": "Human took control during annotation; no action executed."}
            if self.execute_enabled:
                self._execute(action, obs)
            after = self.observe() if self.execute_enabled else obs
            after["screenshot_b64"] = None  # ephemeral: hash kept, pixels dropped
            if action.type == "type" and (action.text or ""):
                # Honest verification: typed text must be visible in the AX tree.
                needle = (action.text or "")[:24]
                blob = " ".join(
                    f"{node.get('title', '')} {node.get('value', '')}"
                    for node in (after.get("ax") or {}).get("nodes", [])
                )
                # AX values may be truncated/reordered; also accept the
                # tail fragment when the note is long.
                tail = (action.text or "")[-16:]
                verified = (needle in blob) or (len(tail) >= 8 and tail in blob)
            else:
                verified = (
                    after["capture_hash"] != obs["capture_hash"]
                    or after["active_app"] != obs["active_app"]
                    or after["window_title"] != obs["window_title"]
                )
            steps.append({
                "action": action.model_dump(),
                "verified": bool(verified),
                "failed_verify": not bool(verified),
                "note": f"{obs['active_app']} → {after['active_app']}",
            })
            log.info("step %s verified=%s (%s)", action.type, verified, action.label)
        _last = steps[-1] if steps else {}
        if _last.get("failed_verify"):
            return {"status": "failed", "steps": steps,
                    "summary": "Last action could not be verified on screen; stopping honestly."}
        return {"status": "failed", "steps": steps,
                "summary": f"Exceeded max_steps={self.max_steps} without completing."}
