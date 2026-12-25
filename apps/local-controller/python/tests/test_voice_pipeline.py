"""Voice pipeline tests: 300 ms hold-confirm, recorder seam, TTS safety."""

import pytest

from autocompute_controller.audio.hold import HoldToTalkDetector
from autocompute_controller.audio.parakeet import ParakeetTranscriber
from autocompute_controller.audio.recorder import AudioRecorder
from autocompute_controller.audio.tts import prepare_text, speak


def test_candidate_then_confirm_after_300ms():
    d = HoldToTalkDetector(min_hold_ms=300)
    assert d.feed(ctrl=True, space_down=True, now_ms=1000.0) == "candidate"
    assert d.confirm(now_ms=1200.0) is None  # too early
    assert d.confirm(now_ms=1350.0) == "start"
    assert d.active
    assert d.feed(ctrl=True, space_down=False, now_ms=2000.0) == "stop"
    assert d.state == "idle"


def test_short_tap_is_ignored():
    d = HoldToTalkDetector(min_hold_ms=300)
    assert d.feed_key("ctrl", True, now_ms=0.0) is None
    assert d.feed_key("space", True, now_ms=10.0) == "candidate"
    assert d.feed_key("space", False, now_ms=150.0) == "ignore"  # <300 ms tap
    assert not d.active


def test_long_hold_via_confirm_and_release():
    d = HoldToTalkDetector(min_hold_ms=300)
    assert d.feed_key("ctrl", True, now_ms=0.0) is None
    assert d.feed_key("space", True, now_ms=0.0) == "candidate"
    assert d.feed_key("space", True, now_ms=400.0) == "start"  # repeat event confirms
    assert d.feed_key("ctrl", False, now_ms=900.0) == "stop"


class _FakeTranscriber:
    def __init__(self) -> None:
        self.calls = 0

    def transcribe_pcm(self, pcm, sample_rate=16_000):
        self.calls += 1
        return f"heard:{len(pcm)} samples"


def test_recorder_push_snapshot_and_stop():
    fake = _FakeTranscriber()
    rec = AudioRecorder(fake)
    rec.start()
    rec.push_chunk([0.0] * 800)
    assert rec.transcribe_snapshot() == "heard:800 samples"  # partial
    rec.push_chunk([0.0] * 800)
    assert rec.stop() == "heard:1600 samples"  # final


def test_recorder_discard_clears_buffer():
    rec = AudioRecorder(_FakeTranscriber())
    rec.start()
    rec.push_chunk([0.0] * 1600)
    rec.discard()
    assert rec.stop() == ""
    assert rec.transcribe_snapshot() == ""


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
