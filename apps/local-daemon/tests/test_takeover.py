from autocompute_protocol.messages import AGENT_EVENT_TAG, TakeoverReason

from autocompute_daemon.os_adapter.takeover import TakeoverMonitor, is_synthetic


def _monitor() -> TakeoverMonitor:
    m = TakeoverMonitor(fight_threshold_px=25.0, plane_height_px=8)
    m.active = True
    return m


def test_tag_is_0xa1a9e47():
    assert AGENT_EVENT_TAG == 0xA1A9E47
    assert is_synthetic(AGENT_EVENT_TAG)
    assert not is_synthetic(0)
    assert not is_synthetic(None)


def test_synthetic_move_never_triggers_takeover():
    m = _monitor()
    d = m.on_mouse_event(user_data=AGENT_EVENT_TAG, x=500, y=400)
    assert not d.takeover


def test_physical_click_takes_over():
    m = _monitor()
    m.note_synthetic_move(100, 100)
    d = m.on_mouse_event(user_data=0, x=110, y=105, kind="down")
    assert d.takeover and d.reason == TakeoverReason.PHYSICAL_MOUSE


def test_hover_plane_takes_over():
    m = _monitor()
    d = m.on_mouse_event(user_data=0, x=640, y=2, kind="moved")
    assert d.takeover and d.reason == TakeoverReason.HOVER_PLANE


def test_cursor_fight_beyond_threshold_takes_over():
    m = _monitor()
    m.note_synthetic_move(200, 200)
    d = m.on_mouse_event(user_data=0, x=260, y=200, kind="moved")
    assert d.takeover and d.reason == TakeoverReason.PHYSICAL_MOUSE


def test_small_physical_jitter_does_not_trigger():
    m = _monitor()
    m.note_synthetic_move(200, 200)
    d = m.on_mouse_event(user_data=0, x=205, y=203, kind="moved")
    assert not d.takeover


def test_physical_keyboard_takes_over():
    m = _monitor()
    d = m.on_key_event(user_data=0, keysym="a")
    assert d.takeover and d.reason == TakeoverReason.PHYSICAL_KEYBOARD


def test_inactive_monitor_never_fires():
    m = TakeoverMonitor()
    assert not m.on_mouse_event(user_data=0, x=0, y=0, kind="down").takeover
