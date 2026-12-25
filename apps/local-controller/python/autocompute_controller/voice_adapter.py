"""Live voice adapter: hold-to-talk dictation → loop steering.

Bridges the daemon voice pieces (hold detector, recorder, Parakeet
transcriber) into the GUI loop's steering queue in real time:
- Ctrl+Space held ≥ min-hold (300 ms) starts dictation; shorter taps are
  discarded by the recorder.
- Partials (~1.5 s) and the final transcript are pushed via
  `threading.Timer`-free polling on the caller's thread (the helper tap
  thread must never block). "stop" transcripts pause the loop instantly.
"""

from __future__ import annotations

import logging
import threading
import time

from autocompute_controller.audio.hold import HoldToTalkDetector
from autocompute_controller.audio.parakeet import ParakeetTranscriber
from autocompute_controller.audio.recorder import AudioRecorder

log = logging.getLogger("autocompute.controller.voice_adapter")


class VoiceSteeringAdapter:
    def __init__(self, loop, *, min_hold_ms: float = 300.0, partial_interval: float = 1.5) -> None:
        self.loop = loop
        self.detector = HoldToTalkDetector(min_hold_ms=min_hold_ms)
        self.recorder = AudioRecorder(ParakeetTranscriber())
        self.partial_interval = partial_interval
        self._partial_stop = threading.Event()
        self._partial_thread: threading.Thread | None = None
        self._partials_failed = False

    # -- tap-thread entry (Ctrl+Space down/up from the helper) -------------
    def on_talk_key(self, ctrl: bool, space_down: bool) -> None:
        transition = self.detector.feed(ctrl=ctrl, space_down=space_down)
        if transition == "candidate":
            self.recorder.start()
            self._partials_failed = False
            self._partial_stop.set()
            self._start_confirm_timer()
        elif transition == "start":
            self._start_partials()
        elif transition == "stop":
            self._finalize()
        elif transition == "ignore":
            self.recorder.discard()

    def _start_confirm_timer(self) -> None:
        def _confirm() -> None:
            time.sleep(self.detector.min_hold_ms / 1000.0)
            if self.detector.confirm() == "start":
                self._start_partials()

        threading.Thread(target=_confirm, daemon=True, name="voice-confirm").start()

    def _start_partials(self) -> None:
        if self._partial_thread is not None and self._partial_thread.is_alive():
            return
        self._partial_stop.clear()

        def _run() -> None:
            while not self._partial_stop.wait(self.partial_interval):
                if not self.recorder.recording or not self.detector.active:
                    return
                if self._partials_failed:
                    return
                try:
                    text = self.recorder.transcribe_snapshot()
                except Exception as exc:  # noqa: BLE001 - STT may be uninstalled
                    log.debug("partial transcription unavailable: %s", exc)
                    self._partials_failed = True
                    return
                if text:
                    self.loop.push_steering(text)

        self._partial_thread = threading.Thread(target=_run, daemon=True, name="voice-partials")
        self._partial_thread.start()

    def _finalize(self) -> None:
        self._partial_stop.set()
        try:
            transcript = self.recorder.stop()
        except Exception as exc:  # noqa: BLE001
            log.warning("dictation finalize failed: %s", exc)
            return
        if transcript:
            self.loop.push_steering(transcript)
