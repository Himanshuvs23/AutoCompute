"""Push-to-talk recorder (seam over sounddevice).

`push_chunk` is the testable core: the live callback and unit tests both
feed float32 PCM chunks here; `stop()` transcribes via the injected
transcriber. Without `sounddevice`, `start()` enters a manual/demo mode
where chunks can still be pushed programmatically.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger("autocompute.daemon.recorder")


class AudioRecorder:
    def __init__(self, transcriber) -> None:
        self.transcriber = transcriber
        self._chunks: list = []
        self._stream = None
        self._lock = threading.Lock()
        self.recording = False
        self.demo_mode = False

    def push_chunk(self, pcm_f32) -> None:
        if not self.recording:
            return
        with self._lock:
            self._chunks.append(pcm_f32)

    def start(self) -> bool:
        with self._lock:
            self._chunks = []
        self.recording = True
        try:
            import sounddevice as sd  # type: ignore

            self._stream = sd.InputStream(
                samplerate=16_000, channels=1, dtype="float32",
                callback=lambda indata, _frames, _time_info, _status:
                self.push_chunk(indata[:, 0].copy()),
            )
            self._stream.start()
            self.demo_mode = False
        except Exception as exc:  # noqa: BLE001
            log.warning("sounddevice unavailable (%s); recorder in demo/manual mode", exc)
            self.demo_mode = True
        return True

    def discard(self) -> None:
        """Abandon the buffered audio (tap shorter than min-hold)."""
        self.recording = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception as exc:  # noqa: BLE001
                log.debug("stream close on discard failed: %s", exc)
            self._stream = None
        with self._lock:
            self._chunks = []

    def transcribe_snapshot(self) -> str:
        """Transcribe what has been recorded so far (for live partials)."""
        with self._lock:
            chunks = list(self._chunks)
        if not chunks:
            return ""
        return self.transcriber.transcribe_pcm(self._concat(chunks), 16_000)

    @staticmethod
    def _concat(chunks):
        try:
            import numpy as np  # type: ignore

            return np.concatenate([np.asarray(c) for c in chunks])
        except Exception:  # noqa: BLE001 - numpy is an optional extra
            return [float(sample) for chunk in chunks for sample in chunk]

    def stop(self) -> str:
        if not self.recording:
            return ""
        self.recording = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception as exc:  # noqa: BLE001
                log.debug("stream close failed: %s", exc)
            self._stream = None
        with self._lock:
            chunks = list(self._chunks)
        if not chunks:
            return ""
        return self.transcriber.transcribe_pcm(self._concat(chunks), 16_000)
