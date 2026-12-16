from autocompute_daemon.audio import classify_voice, is_voice_stop


def test_stop_phrases():
    for phrase in ["stop", "Stop.", "pause", "take control", "TAKEOVER", "cancel!"]:
        assert is_voice_stop(phrase), phrase


def test_non_stop_commands():
    assert not is_voice_stop("open the career page and build a sheet")
    assert not is_voice_stop("stopwatch recommendations")  # note: startswith guard, exact-word only


def test_classify_voice_event():
    ev = classify_voice("  Stop  ")
    assert ev.is_stop_fastpath and ev.transcript == "Stop"
    ev2 = classify_voice("fill this table with demo data")
    assert not ev2.is_stop_fastpath
