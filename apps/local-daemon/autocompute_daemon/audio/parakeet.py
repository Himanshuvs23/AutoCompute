"""Parakeet speech-to-text seam (local dictation).

Primary: Parakeet-TDT-0.6B via `parakeet-mlx` on Apple Silicon
(fully local, streaming-friendly). Fallback: faster-whisper.
Both are lazy imports (optional `voice`/`voice-mlx` extras) so the
daemon runs without audio deps; transcription raises a clear error
when no backend is installed instead of failing obscurely.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger("autocompute.daemon.stt")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


class ParakeetTranscriber:
    """0.6B Parakeet dictation with faster-whisper fallback."""

    def __init__(self, model: str = "mlx-community/parakeet-tdt-0.6b-v3") -> None:
        self.model_name = model
        self._backend = None  # ("mlx", model_obj) | ("whisper", model_obj)

    def _load(self):
        if self._backend is not None:
            return self._backend
        try:
            import parakeet_mlx  # type: ignore

            model = parakeet_mlx.load_model(self.model_name)
            self._backend = ("mlx", model)
            log.info("Parakeet MLX loaded: %s", self.model_name)
            return self._backend
        except Exception as mlx_exc:  # noqa: BLE001
            log.debug("parakeet-mlx unavailable (%s), trying faster-whisper", mlx_exc)
        try:
            from faster_whisper import WhisperModel  # type: ignore

            model = WhisperModel("base.en", device="auto", compute_type="auto")
            self._backend = ("whisper", model)
            log.info("faster-whisper fallback loaded")
            return self._backend
        except Exception as exc:
            raise RuntimeError(
                "no STT backend installed: pip install -e './apps/local-daemon[voice-mlx]' "
                f"or [voice] ({exc})"
            ) from exc

    def transcribe_pcm(self, pcm_f32, sample_rate: int = 16_000) -> str:
        kind, model = self._load()
        if kind == "mlx":
            result = model.generate(pcm_f32, sample_rate)  # parakeet-mlx API
            text = getattr(result, "text", None) or str(result)
            return _normalize(text)
        segments, _info = model.transcribe(pcm_f32, language="en", vad_filter=True)
        return _normalize(" ".join(seg.text for seg in segments))
