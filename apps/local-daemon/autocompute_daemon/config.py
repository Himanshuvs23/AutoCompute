"""Daemon configuration (all paths: workspace-jailed by default)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class DaemonConfig:
    cloud_ws_url: str = field(default_factory=lambda: os.environ.get("AUTOCOMPUTE_CLOUD_WS", "ws://localhost:8000/ws/agent"))
    device_id: str = field(default_factory=lambda: os.environ.get("AUTOCOMPUTE_DEVICE_ID", "macbook-dev"))
    workspace_root: Path = field(default_factory=lambda: Path(os.environ.get("AUTOCOMPUTE_WORKSPACE", "~/AIWorkspace")).expanduser())
    # Cursor distance (px) from the last synthetic position that counts as a
    # physical grab ("cursor fight" detection).
    cursor_fight_threshold_px: float = 25.0
    # Takeover Plane: top strip of the screen reserved for hover-takeover.
    takeover_plane_height_px: int = 8
    # Ignore Ctrl+Space taps shorter than this (ms) — accidental presses
    # never start dictation; audio buffered meanwhile is discarded.
    voice_min_hold_ms: float = field(
        default_factory=lambda: float(os.environ.get("AUTOCOMPUTE_VOICE_MIN_HOLD_MS", "300"))
    )

    def workspace(self) -> Path:
        root = self.workspace_root.resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root
