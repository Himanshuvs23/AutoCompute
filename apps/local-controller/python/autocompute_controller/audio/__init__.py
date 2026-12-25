"""Audio package (copied from the legacy daemon during Phase-6 purge).

Hold-to-talk detection, Parakeet STT seam, recorder, TTS.
Kept identical in behaviour; imports now resolve inside the controller.
"""


import re as _re
from dataclasses import dataclass as _dataclass


@_dataclass
class VoiceEvent:
    transcript: str
    is_stop_fastpath: bool
    is_final: bool = True


STOP_PHRASES = {"stop", "pause", "take control", "takeover", "cancel", "halt"}
_STOP_REGEX = _re.compile(r"^(stop|pause|take control|takeover|cancel|halt)\b[.! ]*$", _re.IGNORECASE)


def _normalize_transcript(text: str) -> str:
    return _re.sub(r"\s+", " ", text or "").strip()


def is_voice_stop(text: str) -> bool:
    normalized = _normalize_transcript(text).lower().strip(".! ")
    return normalized in STOP_PHRASES or bool(_STOP_REGEX.match(normalized))


def classify_voice(text: str) -> VoiceEvent:
    normalized = _normalize_transcript(text)
    return VoiceEvent(transcript=normalized, is_stop_fastpath=is_voice_stop(normalized))
