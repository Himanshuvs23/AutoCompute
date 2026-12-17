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
from autocompute_daemon.audio.hold import HoldToTalkDetector
from autocompute_daemon.audio.parakeet import ParakeetTranscriber
from autocompute_daemon.audio.recorder import AudioRecorder
from autocompute_daemon.audio.tts import speak as tts_speak
from autocompute_daemon.config import DaemonConfig
from autocompute_daemon.executor import DaemonExecutor
from autocompute_daemon.os_adapter import get_adapter
from autocompute_daemon.os_adapter.takeover import TakeoverMonitor
from autocompute_daemon.perception import sanitize_observation

log = logging.getLogger("autocompute.daemon")


class Daemon:
    def __init__(self, *, config: DaemonConfig | None = None, token: str = "", adapter=None) -> None:
        self.config = config or DaemonConfig()
        self.token = token
        self.adapter = adapter if adapter is not None else get_adapter()
        self.monitor = TakeoverMonitor(
            fight_threshold_px=self.config.cursor_fight_threshold_px,
            plane_height_px=self.config.takeover_plane_height_px,
        )
        self.hold_detector = HoldToTalkDetector(min_hold_ms=self.config.voice_min_hold_ms)
        self._loop = None
        self._confirm_task = None
        self._partial_task = None
        self._partials_failed = False
        self.recorder = AudioRecorder(ParakeetTranscriber())
        self.executor = DaemonExecutor(self.adapter, config=self.config, monitor=self.monitor,
                                       on_cursor=self._emit_cursor_event)
        set_talk = getattr(self.adapter, "set_talk_callbacks", None)
        if set_talk is not None:
            set_talk(self._on_talk_key)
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

    def _emit_stdout_event(self, event: dict) -> None:
        """JSON lines on stdout are the Electron channel (cursor/voice)."""
        try:
            print(json.dumps(event), flush=True)
        except Exception as exc:  # noqa: BLE001
            log.debug("stdout event emit failed: %s", exc)

    def _emit_cursor_event(self, x: int, y: int, label: str) -> None:
        self._emit_stdout_event({
            "type": "cursor_event", "x": x, "y": y, "label": label,
            "state": "human_takeover" if not self.monitor.active else "acting",
        })

    def _on_talk_key(self, ctrl: bool, space_down: bool) -> None:
        # Called from the CGEventTap thread: hop onto the asyncio loop.
        if self._loop is not None:
            asyncio.run_coroutine_threadsafe(
                self._talk_transition(ctrl, space_down), self._loop)
        else:
            asyncio.create_task(self._talk_transition(ctrl, space_down))

    async def _talk_transition(self, ctrl: bool, space_down: bool) -> None:
        transition = self.hold_detector.feed(ctrl=ctrl, space_down=space_down)
        if transition == "candidate":
            # Buffer audio from the press so the 300 ms confirm costs nothing.
            self.recorder.start()
            self._partials_failed = False
            self._emit_stdout_event({"type": "voice_state", "recording": False, "pending": True})
            if self._confirm_task is not None:
                self._confirm_task.cancel()
            self._confirm_task = asyncio.create_task(self._confirm_after_delay())
        elif transition == "start":
            self._begin_active_dictation()
        elif transition == "stop":
            await self._stop_dictation()
        elif transition == "ignore":
            if self._confirm_task is not None:
                self._confirm_task.cancel()
                self._confirm_task = None
            self.recorder.discard()
            self._emit_stdout_event({"type": "voice_state", "recording": False, "pending": False})

    async def _confirm_after_delay(self) -> None:
        await asyncio.sleep(self.config.voice_min_hold_ms / 1000.0)
        if self.hold_detector.confirm() == "start":
            self._begin_active_dictation()

    def _begin_active_dictation(self) -> None:
        self._emit_stdout_event({"type": "voice_state", "recording": True, "pending": False})
        if self._partial_task is None or self._partial_task.done():
            self._partial_task = asyncio.create_task(self._partial_loop())

    async def _partial_loop(self) -> None:
        """Stream partial transcripts (~every 1.5 s) for live UI paste."""
        while self.recorder.recording and self.hold_detector.active:
            await asyncio.sleep(1.5)
            if self._partials_failed:
                return
            try:
                text = self.recorder.transcribe_snapshot()
            except Exception as exc:  # noqa: BLE001
                log.debug("partial transcription unavailable: %s", exc)
                self._partials_failed = True
                return
            if text:
                self._emit_stdout_event({"type": "voice_partial", "transcript": text})

    async def _stop_dictation(self) -> None:
        if self._partial_task is not None:
            self._partial_task.cancel()
            self._partial_task = None
        self._finish_dictation()

    def _finish_dictation(self) -> None:
        self._emit_stdout_event({"type": "voice_state", "recording": False})
        try:
            transcript = self.recorder.stop()
        except Exception as exc:  # noqa: BLE001
            log.warning("dictation failed: %s", exc)
            return
        if not transcript:
            return
        payload = self.handle_voice_transcript(transcript)
        self._emit_stdout_event({"type": "voice_final", "transcript": transcript})
        if self._send is not None:
            self._send.put_nowait(payload)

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

    def handle_control_line(self, line: str) -> bool:
        """Handle one Electron control line. Returns True if understood.

        Lines are JSON: {"type":"takeover","reason":"hover"|"panic"} or
        {"type":"voice_transcript","transcript":"...","task_id":"..."}.
        """
        text = (line or "").strip()
        if not text:
            return False
        try:
            msg = json.loads(text)
        except json.JSONDecodeError:
            return False
        if msg.get("type") == "takeover":
            self._handle_physical_event("hover", 0, 0)
            return True
        if msg.get("type") == "voice_transcript":
            self.handle_voice_transcript(str(msg.get("transcript", "")), msg.get("task_id"))
            return True
        return False

    # -- websocket loop --------------------------------------------------------
    async def run(self) -> None:
        import websockets

        url = self.config.cloud_ws_url
        qs = f"token={self.token}&device_id={self.config.device_id}"
        full_url = f"{url}{'&' if '?' in url else '?'}{qs}"
        self._loop = asyncio.get_running_loop()
        self._send = asyncio.Queue()
        install_hook = getattr(self.adapter, "install_hook", None)
        if install_hook is not None:
            install_hook(self._handle_physical_event)  # device-local, best-effort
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
                    elif mtype == "approval_request":
                        log.info("cloud event: approval_request")
                        prompt = (f"Approval needed: {msg.get('action')} "
                                  f"— {msg.get('reason') or 'review in the app'}")
                        asyncio.create_task(asyncio.to_thread(tts_speak, prompt))
                    elif mtype == "stream_event":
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
                    self.handle_control_line(line)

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
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    import os

    daemon = Daemon(token=args.token or os.environ.get("AUTOCOMPUTE_TOKEN", ""))
    if args.demo:
        asyncio.run(daemon.run_demo())
    else:
        asyncio.run(daemon.run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
