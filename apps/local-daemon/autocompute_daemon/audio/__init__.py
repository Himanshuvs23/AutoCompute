"""Voice input: local stop fast-path + STT seam.

Pipeline (see docs/architecture.md):
mic -> Silero VAD (local, silence never uploaded) -> STT
(`faster-whisper` on Apple silicon, or cloud streaming as fallback)
-> transcript + {cursor, active_app} snapshot -> LangGraph.

The *stop fast-path* is pure text matching and runs locally in <100ms:
"stop" / "pause" / "take control" trips the same atomic takeover lock as
the mouse plane, without any cloud round-trip. Tier-2/3 actions are never
auto-approved from ambient voice (cloud + local gates enforce this).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

STOP_PHRASES = {"stop", "pause", "take control", "takeover", "cancel", "halt"}
STOP_REGEX = re.compile(r"^(stop|pause|take control|takeover|cancel|halt)\b[.! ]*$", re.IGNORECASE)


@dataclass
class VoiceEvent:
    transcript: str
    is_stop_fastpath: bool
    is_final: bool = True


def normalize_transcript(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def is_voice_stop(text: str) -> bool:
    normalized = normalize_transcript(text).lower().strip(".! ")
    return normalized in STOP_PHRASES or bool(STOP_REGEX.match(normalized))


def classify_voice(text: str) -> VoiceEvent:
    normalized = normalize_transcript(text)
    return VoiceEvent(transcript=normalized, is_stop_fastpath=is_voice_stop(normalized))


class LocalTranscriber:
    """faster-whisper wrapper, lazily imported (optional `voice` extra).

    Falls back to a no-op that raises a clear error so the daemon can be
    tested end-to-end without audio hardware or model downloads.
    """

    def __init__(self, model_size: str = "base.en") -> None:
        self.model_size = model_size
        self._model = None

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel  # type: ignore

            self._model = WhisperModel(self.model_size, device="auto", compute_type="auto")
        return self._model

    def transcribe_pcm(self, pcm_f32, sample_rate: int = 16_000) -> str:
        model = self._load()
        segments, _info = model.transcribe(pcm_f32, language="en", vad_filter=True)
        return normalize_transcript(" ".join(seg.text for seg in segments))
