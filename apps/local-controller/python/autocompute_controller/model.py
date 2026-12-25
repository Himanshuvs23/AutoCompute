"""Model deciders for the GUI loop.

`DirectModelDecider` calls the user's BYOK provider directly from the Mac
(OpenAI-compatible chat completions, screenshot as image content).
`HeuristicDecider` is the offline/demo decider used in tests.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass

import httpx

from autocompute_controller.protocol import GuiAction

log = logging.getLogger("autocompute.controller.model")


@dataclass
class ProviderConfig:
    base_url: str
    api_key: str
    model: str


def resolve_provider_config(helper_client=None) -> ProviderConfig | None:
    """Env first, then Swift Keychain (account `byok:<provider>`)."""
    base_url = os.environ.get("AUTOCOMPUTE_BYOK_BASE_URL", "https://openrouter.ai/api/v1")
    model = os.environ.get("AUTOCOMPUTE_BYOK_MODEL", "openai/gpt-4o-mini")
    api_key = os.environ.get("AUTOCOMPUTE_BYOK_API_KEY", "")
    if not api_key and helper_client is not None:
        try:
            provider = os.environ.get("AUTOCOMPUTE_BYOK_PROVIDER", "openrouter")
            result = helper_client.request("keychain_get", {"account": f"byok:{provider}"}, timeout=10)
            if result.get("found"):
                api_key = str(result.get("secret") or "")
        except Exception as exc:  # noqa: BLE001
            log.debug("keychain lookup failed: %s", exc)
    if not api_key:
        return None
    return ProviderConfig(base_url=base_url.rstrip("/"), api_key=api_key, model=model)


SYSTEM_PROMPT = """You are a GUI computer-use agent operating a macOS desktop.
You receive a screenshot + accessibility tree + the goal. Respond with exactly ONE JSON action:
{"type": "move|click|double_click|right_click|drag|type|hotkey|scroll|activate_app|wait|done|fail",
 "x": 0-1000, "y": 0-1000, "from_x": 0-1000, "from_y": 0-1000,
 "text": "...", "keys": ["cmd","s"], "app_name": "...", "bundle_id": "...",
 "dx": 0, "dy": 0, "seconds": 1.0, "label": "short human-readable intent", "reason": "..."}
Coordinates are normalised 0-1000 over the screenshot (0,0 top-left).
Never type passwords or secrets. Never invent coordinates — use the accessibility tree bounds when available.
Prefer one small verifiable step at a time. Output JSON only."""


def _extract_json(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("model did not return JSON")
    return json.loads(text[start:end + 1])


class DirectModelDecider:
    def __init__(self, config: ProviderConfig, *, timeout: float = 60.0) -> None:
        self.config = config
        self.timeout = timeout
        # One client for the whole run: connection reuse to the provider
        # (no TCP/TLS handshake per step).
        self._client = httpx.Client(timeout=timeout)

    def close(self) -> None:
        self._client.close()

    def decide(self, observation: dict, goal: str, history: list[dict]) -> GuiAction:
        ax_nodes = (observation.get("ax") or {}).get("nodes") or []
        ax_summary = [
            {"role": n.get("role"), "title": (n.get("title") or "")[:60], "bounds": n.get("bounds")}
            for n in ax_nodes[:40]
        ]
        screen_text = (
            f"Goal: {goal}\nActive app: {observation.get('active_app')}\n"
            f"Window: {observation.get('window_title')}\n"
            f"Accessibility tree (top nodes): {json.dumps(ax_summary)}\n"
            f"Previous steps: {[s.get('action', {}).get('type') for s in history]}"
        )
        content: list[dict] = [{"type": "text", "text": screen_text}]
        screenshot = observation.get("screenshot_b64")
        if screenshot:
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{screenshot}"},
            })
        payload = {
            "model": self.config.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": content},
            ],
        }
        resp = self._client.post(
            f"{self.config.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.config.api_key}",
                     "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"]
        return GuiAction.model_validate(_extract_json(text))


class HeuristicDecider:
    """Offline scripted decider for demos/tests (no model call)."""

    def __init__(self) -> None:
        self._step = 0

    def _text_area_point(self, observation: dict) -> tuple[float, float] | None:
        w = float(observation.get("display_w_pt") or 0)
        h = float(observation.get("display_h_pt") or 0)
        if w <= 0 or h <= 0:
            return None
        for node in (observation.get("ax") or {}).get("nodes", []):
            if node.get("role") in ("AXTextArea", "AXTextField") and node.get("bounds"):
                b = node["bounds"]
                cx = (b["x"] + min(b["width"] / 4, 80)) / w * 1000
                cy = (b["y"] + min(b["height"], 60) / 2) / h * 1000
                return cx, cy
        return None

    def decide(self, observation: dict, goal: str, history: list[dict]) -> GuiAction:
        self._step = len(history) + 1
        app_match = re.search(r"open\s+(?:the\s+)?([A-Z][A-Za-z ]+?)(?:\s+and|\s*$|\.)", goal or "")
        app_name = app_match.group(1).strip() if app_match else (
            "Calculator" if "calcul" in (goal or "").lower() else "Notes")
        _bundles = {"notes": "com.apple.Notes", "calculator": "com.apple.calculator",
                    "finder": "com.apple.finder", "chrome": "com.google.Chrome",
                    "safari": "com.apple.Safari", "terminal": "com.apple.Terminal"}
        text_match = re.search(r":\s*(.+)$", goal or "")
        text = text_match.group(1).strip() if text_match else "Hello from AutoCompute"
        done_types = [s.get("action", {}).get("type") for s in history]
        if "activate_app" not in done_types:
            return GuiAction(type="activate_app", app_name=app_name,
                             bundle_id=_bundles.get(app_name.lower()), label=f"Opening {app_name}")
        if "wait" not in done_types:
            return GuiAction(type="wait", seconds=1.0, label="Waiting for app")
        if (observation.get("active_app") or "").lower() != app_name.lower():
            return GuiAction(type="activate_app", app_name=app_name,
                             bundle_id=_bundles.get(app_name.lower()), label=f"Re-focusing {app_name}")
        point = self._text_area_point(observation)
        if point is not None and "click" not in done_types:
            return GuiAction(type="click", x=point[0], y=point[1],
                             label="Clicking into the text area")
        if "type" not in done_types:
            return GuiAction(type="type", text=text, label="Typing text")
        return GuiAction(type="done", reason="heuristic script complete")
