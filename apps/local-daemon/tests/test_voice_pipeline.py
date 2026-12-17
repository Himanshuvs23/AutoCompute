"""Voice pipeline tests: hold-to-talk, recorder seam, TTS safety, Parakeet seam."""

import pytest

from autocompute_daemon.audio.hold import HoldToTalkDetector
from autocompute_daemon.audio.parakeet import ParakeetTranscriber
from autocompute_daemon.audio.recorder import AudioRecorder
from autocompute_daemon.audio.tts import prepare_text, speak


def test_hold_detector_start_stop_cycle():
    d = HoldToTalkDetector()
    assert d.feed(ctrl=True, space_down=False) is None
    assert d.feed(ctrl=True, space_down=True) == "start"
    assert d.feed(ctrl=True, space_down=True) is None  # held, no repeat
    assert d.feed(ctrl=True, space_down=False) == "stop"
    assert d.feed(ctrl=True, space_down=False) is None


def test_hold_detector_ctrl_release_stops():
    d = HoldToTalkDetector()
    assert d.feed_key("ctrl", True) is None
    assert d.feed_key("space", True) == "start"
    assert d.feed_key("ctrl", False) == "stop"


def test_hold_detector_space_without_ctrl_ignored():
    d = HoldToTalkDetector()
    assert d.feed_key("space", True) is None
    assert d.active is False


class _FakeTranscriber:
    def transcribe_pcm(self, pcm, sample_rate=16_000):
        return f"heard:{len(pcm)} samples"


def test_recorder_push_and_stop_transcribes():
    rec = AudioRecorder(_FakeTranscriber())
    rec.start()
    rec.push_chunk([0.0] * 1600)
    rec.push_chunk([0.0] * 1600)
    text = rec.stop()
    assert text.startswith("heard:")
    assert "3200" in text


def test_recorder_stop_without_start_is_empty():
    rec = AudioRecorder(_FakeTranscriber())
    assert rec.stop() == ""


def test_parakeet_without_backend_raises_clear_error():
    parakeet = ParakeetTranscriber()
    with pytest.raises(RuntimeError, match="no STT backend"):
        parakeet.transcribe_pcm([0.0] * 100)


def test_tts_prepare_redacts_and_caps():
    out = prepare_text("call me at a@b.com " + "x" * 500)
    assert "a@b.com" not in out
    assert len(out) <= 240


def test_tts_mute_env(monkeypatch):
    monkeypatch.setenv("AUTOCOMPUTE_TTS_MUTE", "1")
    assert speak("hello") is False
