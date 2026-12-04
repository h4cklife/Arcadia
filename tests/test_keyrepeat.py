from arcadia.ui.keyrepeat import KeyRepeater


def test_no_repeat_before_delay():
    r = KeyRepeater(delay=0.35, interval=0.07)
    r.press(273, now=10.0, unicode="", scancode=82)
    assert r.due(10.2) == []


def test_repeats_after_delay_at_interval():
    r = KeyRepeater(delay=0.35, interval=0.07)
    r.press(274, now=0.0)
    first = r.due(0.35)
    assert len(first) == 1
    ev = first[0]
    assert ev["key"] == 274 and ev["arcadia_repeat"] is True
    assert r.due(0.40) == []            # next one is due at 0.42
    assert len(r.due(0.42)) == 1


def test_release_stops_and_other_key_release_does_not():
    r = KeyRepeater(delay=0.1, interval=0.05)
    r.press(274, now=0.0)
    r.release(273)                      # a different key: still held
    assert r.held == 274
    r.release(274)
    assert r.held is None
    assert r.due(5.0) == []


def test_new_press_replaces_held_key_and_restarts_delay():
    r = KeyRepeater(delay=0.3, interval=0.05)
    r.press(274, now=0.0)
    r.press(273, now=0.2)
    assert r.held == 273
    assert r.due(0.4) == []             # delay restarted at 0.2
    assert r.due(0.5)[0]["key"] == 273


def test_long_frame_does_not_burst():
    r = KeyRepeater(delay=0.1, interval=0.05)
    r.press(274, now=0.0)
    assert len(r.due(10.0, max_burst=3)) == 3   # capped, not ~200 rows at once
    assert r.due(10.01) == []                    # and the clock caught up
    assert len(r.due(10.06)) == 1


def test_reset():
    r = KeyRepeater()
    r.press(274, now=0.0)
    r.reset()
    assert r.due(9.0) == []
