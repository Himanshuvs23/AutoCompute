"""Local text-to-speech for short status/approval prompts.

macOS: `say` subprocess (zero-install, always available). The seam where
Kokoro-82M plugs in later is `speak()` — swap the backend there.
Safety: text is redacted first and capped; secrets are never spoken.
A mute env (`AUTOCOMPUTE_TTS_MUTE=1`) disables speech entirely.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys

from autocompute_controller.redaction import redact_text

log = logging.getLogger("autocompute.daemon.tts")

MAX_SPOKEN_CHARS = 240


def prepare_text(text: str) -> str:
    cleaned = redact_text(text or "").text.strip()
    return cleaned[:MAX_SPOKEN_CHARS]


def speak(text: str) -> bool:
    if os.environ.get("AUTOCOMPUTE_TTS_MUTE") == "1":
        return False
    cleaned = prepare_text(text)
    if not cleaned:
        return False
    if sys.platform == "darwin":
        try:
            subprocess.run(["say", cleaned], timeout=30, check=False, capture_output=True)
            return True
        except Exception as exc:  # noqa: BLE001
            log.debug("TTS say failed: %s", exc)
            return False
    log.debug("TTS seam (no backend on this platform): %s", cleaned[:80])
    return False
