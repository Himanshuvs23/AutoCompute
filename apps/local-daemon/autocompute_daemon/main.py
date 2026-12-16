"""Local daemon main loop.

Connects to the FastAPI gateway over an authenticated WebSocket, executes
`ActionCommand`s through :class:`DaemonExecutor`, streams sanitized
observations back, and forwards hardware takeover + voice-stop events the
instant they happen (the executor/cloud checks the takeover lock before
every synthetic HID event, so a queued cloud command can never click after
the human has grabbed the mouse).

Usage:
    python -m autocompute_daemon.main [--demo]
    AUTOCOMPUTE_CLOUD_WS=ws://localhost:8000/ws/agent?token=... python -m autocompute_daemon.main
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from autocompute_protocol.messages import (
    AGENT_EVENT_TAG,
    ActionCommand,
    TakeoverEvent,
    TakeoverReason,
)

from autocompute_daemon.audio import classify_voice
from autocompute_daemon.config import DaemonConfig
from autocompute_daemon.executor import DaemonExecutor
from autocompute_daemon.os_adapter.macos import MacOSAdapter
from autocompute_daemon.os_adapter.takeover import TakeoverMonitor
from autocompute_daemon.perception import sanitize_observation

log = logging.getLogger("autocompute.daemon")


class Daemon:
    def __init__(self, *, config: DaemonConfig | None = None, token: str = "") -> None:
        self.config = config or DaemonConfig()
        self.token = token
        self.adapter = MacOSAdapter()
        self.monitor = TakeoverMonitor(
            fight_threshold_px=self.config.cursor_fight_threshold_px,
            plane_height_px=self.config.takeover_plane_height_px,
        )
        self.executor = DaemonExecutor(self.adapter, config=self.config, monitor=self.monitor)
        self.current_task_id: str | None = None
        self._send: asyncio.Queue[dict] | None = None

    # -- takeover plumbing ---------------------------------------------------
    def _handle_physical_event(self, kind: str, x: float, y: float) -> None:
        decision = self.monitor.on_mouse_event(user_data=None, x=x, y=y, kind=kind)
        if decision.takeover and self.current_task_id and self._send is not None:
            event = TakeoverEvent(
                task_id=self.current_task_id,
                reason=decision.reason or TakeoverReason.PHYSICAL_MOUSE,
                cursor_x=int(x), cursor_y=int(y),
            ).model_dump(mode="json")
            self._send.put_nowait(event)

    def handle_voice_transcript(self, transcript: str, task_id: str | None = None) -> dict:
        event = classify_voice(transcript)
        payload: dict = {
            "type": "voice_transcript",
            "task_id": task_id or self.current_task_id,
            "transcript": event.transcript,
            "is_final": event.is_final,
            "is_stop_fastpath": event.is_stop_fastpath,
        }
        if event.is_stop_fastpath and task_id:
            self.current_task_id = task_id
            self._handle_physical_event("voice_stop", 0, 0)
        return payload

    # -- websocket loop --------------------------------------------------------
    async def run(self) -> None:
        import websockets

        url = self.config.cloud_ws_url
        qs = f"token={self.token}&device_id={self.config.device_id}"
        full_url = f"{url}{'&' if '?' in url else '?'}{qs}"
        self._send = asyncio.Queue()
        self.adapter.install_hook(self._handle_physical_event)  # device-local, best-effort
        async with websockets.connect(full_url, max_size=8 * 1024 * 1024) as ws:
            log.info("connected to AutoCompute cloud (agent tag %#x)", AGENT_EVENT_TAG)

            async def sender() -> None:
                while True:
                    msg = await self._send.get()  # type: ignore[union-attr]
                    await ws.send(json.dumps(msg))

            async def receiver() -> None:
                async for raw in ws:
                    msg = json.loads(raw)
                    mtype = msg.get("type")
                    if mtype == "action_command":
                        command = ActionCommand(**msg)
                        self.current_task_id = command.task_id
                        self.monitor.active = True
                        result = await asyncio.to_thread(self.executor.execute, command)
                        await ws.send(result.model_dump_json())
                    elif mtype in ("approval_request", "stream_event"):
                        log.info("cloud event: %s", mtype)
                    elif mtype == "takeover_request":
                        self.monitor.active = False

            async def stdin_watcher() -> None:
                """Electron -> daemon control lines (takeover hover/panic).

                Lines are JSON: {"type":"takeover","reason":"hover"|"panic"}
                or {"type":"voice_transcript","transcript":"..."}.
                """
                while True:
                    line = await asyncio.to_thread(sys.stdin.readline)
                    if not line:
                        return
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if msg.get("type") == "takeover":
                        self._handle_physical_event("hover", 0, 0)
                    elif msg.get("type") == "voice_transcript":
                        self.handle_voice_transcript(str(msg.get("transcript", "")),
                                                     msg.get("task_id"))

            await asyncio.gather(sender(), receiver(), stdin_watcher())

    async def run_demo(self) -> None:
        """Headless smoke demo: capture + one simulated open-settings-free step."""
        obs = sanitize_observation(
            self.adapter.capture_observation().to_dict("demo-task")
        )
        print(json.dumps(obs, indent=2)[:2000])
        print(f"takeover-plane height: {self.config.takeover_plane_height_px}px; "
              f"agent tag: {AGENT_EVENT_TAG:#x}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autocompute-daemon")
    parser.add_argument("--demo", action="store_true", help="capture one sanitized observation and exit")
    parser.add_argument("--token", default="", help="cloud JWT (or AUTOCOMPUTE_TOKEN)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    import os

    daemon = Daemon(token=args.token or os.environ.get("AUTOCOMPUTE_TOKEN", ""))
    if args.demo:
        asyncio.run(daemon.run_demo())
    else:
        asyncio.run(daemon.run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
