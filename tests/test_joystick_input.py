import types

from arcadia.hw.deck import builtin_profiles
from arcadia.hw.joystick_input import JoystickDeckWatcher

EV_KEY, EV_ABS = 1, 3
ABS_HAT0X, ABS_HAT0Y = 16, 17


def _fake_ev():
    return types.SimpleNamespace(ecodes=types.SimpleNamespace(
        EV_KEY=EV_KEY, EV_ABS=EV_ABS, ABS_HAT0X=ABS_HAT0X, ABS_HAT0Y=ABS_HAT0Y))


def _event(type_, code, value):
    return types.SimpleNamespace(type=type_, code=code, value=value)


def _fake_dev(fd, key_codes=(), abs_codes=()):
    class AbsInfo:
        min, max = -32768, 32767

    return types.SimpleNamespace(
        fd=fd,
        capabilities=lambda: {EV_KEY: list(key_codes), EV_ABS: [(c, AbsInfo()) for c in abs_codes]},
        absinfo=lambda code: AbsInfo(),
    )


def _fake_pygame():
    posted = []
    return types.SimpleNamespace(
        KEYDOWN=2, KEYUP=3,
        key=types.SimpleNamespace(key_code=lambda name: abs(hash(name)) % 100000),
        event=types.SimpleNamespace(
            post=lambda ev: posted.append(ev),
            Event=lambda type_, attrs: types.SimpleNamespace(type=type_, **attrs)),
    ), posted


def _watcher(devices, on_identify=None, key_bridge=None):
    profile = builtin_profiles()["joystick"]
    pg, posted = _fake_pygame()
    w = JoystickDeckWatcher(profile, devices, pg, on_identify=on_identify, evdev_mod=_fake_ev(),
                            key_bridge=key_bridge)
    return w, posted


class _FakeKeyBridge:
    def __init__(self):
        self.presses: list[tuple[str, bool]] = []

    def press(self, key_name, down):
        self.presses.append((key_name, down))


def test_button_press_and_release_post_keydown_keyup():
    dev = _fake_dev(fd=3, key_codes=[42, 43])    # code 42 -> button index 0 -> p1_b1 ("return")
    w, posted = _watcher({"p1": dev})
    w.handle_event("p1", dev, _event(EV_KEY, 42, 1))
    w.handle_event("p1", dev, _event(EV_KEY, 42, 0))
    assert [p.type for p in posted] == [w._pg.KEYDOWN, w._pg.KEYUP]
    assert posted[0].key == posted[1].key == w._pg.key.key_code("return")


def test_unmapped_button_does_not_post():
    dev = _fake_dev(fd=3, key_codes=[99])        # index 0, but no control uses this player/index
    w, posted = _watcher({"p9": dev})
    w.handle_event("p9", dev, _event(EV_KEY, 99, 1))
    assert posted == []


def test_hat_edges_press_release_and_direction_change():
    dev = _fake_dev(fd=3, abs_codes=[ABS_HAT0X, ABS_HAT0Y])
    w, posted = _watcher({"p1": dev})
    w.handle_event("p1", dev, _event(EV_ABS, ABS_HAT0Y, -1))    # press up
    w.handle_event("p1", dev, _event(EV_ABS, ABS_HAT0Y, 0))     # release up
    w.handle_event("p1", dev, _event(EV_ABS, ABS_HAT0Y, 1))     # press down
    assert [p.type for p in posted] == [w._pg.KEYDOWN, w._pg.KEYUP, w._pg.KEYDOWN]
    assert posted[0].key == w._pg.key.key_code("up")
    assert posted[2].key == w._pg.key.key_code("down")


def test_hat_diagonal_both_axes_active_independently():
    dev = _fake_dev(fd=3, abs_codes=[ABS_HAT0X, ABS_HAT0Y])
    w, posted = _watcher({"p1": dev})
    w.handle_event("p1", dev, _event(EV_ABS, ABS_HAT0Y, -1))   # up
    w.handle_event("p1", dev, _event(EV_ABS, ABS_HAT0X, -1))   # left (both held)
    assert [p.key for p in posted] == [w._pg.key.key_code("up"), w._pg.key.key_code("left")]


def test_on_identify_fires_even_for_unmapped_signal():
    dev = _fake_dev(fd=3, key_codes=[5])
    seen = []
    w, posted = _watcher({"pX": dev}, on_identify=lambda p, s, c: seen.append((p, s, c)))
    w.handle_event("pX", dev, _event(EV_KEY, 5, 1))
    assert seen == [("pX", "button", "0")]
    assert posted == []            # no control on "pX" -> no synthetic key


def test_identify_callback_error_never_escapes():
    dev = _fake_dev(fd=3, key_codes=[5])

    def boom(*a):
        raise RuntimeError("x")
    w, _ = _watcher({"p1": dev}, on_identify=boom)
    w.handle_event("p1", dev, _event(EV_KEY, 5, 1))   # no exception


# -- exit combo via the embedded ComboTracker -----------------------------------------
def test_exit_combo_arms_and_fires_across_two_devices():
    # p1_start -> key "1" (index 9, the last button); p2_start -> key "2".
    p1 = _fake_dev(fd=3, key_codes=list(range(10)))     # codes 0..9, index 9 -> p1_start
    p2 = _fake_dev(fd=4, key_codes=list(range(10)))
    now = {"t": 0.0}
    seen = []
    w, _ = _watcher({"p1": p1, "p2": p2})
    w._clock = lambda: now["t"]
    w.set_combo_callbacks(lambda: seen.append("arm"), lambda: seen.append("cancel"),
                          lambda: seen.append("fire"))
    w.handle_event("p1", p1, _event(EV_KEY, 9, 1))      # p1_start down
    w.handle_event("p2", p2, _event(EV_KEY, 9, 1))      # p2_start down -> armed
    now["t"] = 2.0
    w._dispatch(w._combo.tick(now["t"]))
    assert seen == ["arm", "fire"]


def test_clear_combo_callbacks_silences_adapter():
    p1 = _fake_dev(fd=3, key_codes=list(range(10)))
    w, _ = _watcher({"p1": p1})
    seen = []
    w.set_combo_callbacks(lambda: seen.append("arm"), None, None)
    w.clear_combo_callbacks()
    w.handle_event("p1", p1, _event(EV_KEY, 9, 1))
    assert seen == []


def test_start_false_without_devices():
    profile = builtin_profiles()["joystick"]
    pg, _ = _fake_pygame()
    assert JoystickDeckWatcher(profile, {}, pg, evdev_mod=_fake_ev()).start() is False


def test_start_false_without_evdev(monkeypatch):
    import arcadia.hw.joystick_input as ji
    monkeypatch.setattr(ji, "_import_evdev", lambda: None)
    profile = builtin_profiles()["joystick"]
    pg, _ = _fake_pygame()
    assert JoystickDeckWatcher(profile, {"p1": object()}, pg, evdev_mod=None).start() is False


# -- key bridge (pinball flippers across two independent boards) --------------------
def test_bridged_control_presses_the_bridge():
    dev = _fake_dev(fd=3, key_codes=list(range(42, 54)))   # indices 0-11; p1_l2 = index 10
    bridge = _FakeKeyBridge()
    w, _ = _watcher({"p1": dev}, key_bridge=bridge)
    w.set_bridge({"p1_l2": "f13"})
    w.handle_event("p1", dev, _event(EV_KEY, 52, 1))        # code 52 = index 10 = p1_l2
    w.handle_event("p1", dev, _event(EV_KEY, 52, 0))
    assert bridge.presses == [("f13", True), ("f13", False)]


def test_unbridged_control_does_not_press_the_bridge():
    dev = _fake_dev(fd=3, key_codes=list(range(42, 54)))
    bridge = _FakeKeyBridge()
    w, _ = _watcher({"p1": dev}, key_bridge=bridge)
    w.set_bridge({"p1_l2": "f13"})                          # p1_b1 (index 0) not bridged
    w.handle_event("p1", dev, _event(EV_KEY, 42, 1))
    assert bridge.presses == []


def test_clear_bridge_silences_it():
    dev = _fake_dev(fd=3, key_codes=list(range(42, 54)))
    bridge = _FakeKeyBridge()
    w, _ = _watcher({"p1": dev}, key_bridge=bridge)
    w.set_bridge({"p1_l2": "f13"})
    w.clear_bridge()
    w.handle_event("p1", dev, _event(EV_KEY, 52, 1))
    assert bridge.presses == []


def test_shared_physical_button_fires_bridge_and_its_own_key():
    # A deck with no spare buttons can legitimately wire one physical button
    # as both "Button 7" (every other game) and Pinball's L2 (same raw
    # signal) -- control_for_joy() only ever returns one of the two controls
    # for it, but both identities must still fire from a single press.
    from arcadia.hw.deck import builtin_profiles
    profile = builtin_profiles()["joystick"]
    profile.set_joy("p1_l2", "p1", "button", "6")   # same raw signal as p1_b7
    dev = _fake_dev(fd=3, key_codes=list(range(42, 54)))
    bridge = _FakeKeyBridge()
    pg, posted = _fake_pygame()
    w = JoystickDeckWatcher(profile, {"p1": dev}, pg, evdev_mod=_fake_ev(), key_bridge=bridge)
    w.set_bridge({"p1_l2": "f13"})
    w.handle_event("p1", dev, _event(EV_KEY, 48, 1))   # code 48 = index 6 = p1_b7 AND p1_l2
    w.handle_event("p1", dev, _event(EV_KEY, 48, 0))
    assert bridge.presses == [("f13", True), ("f13", False)]
    assert posted[0].key == w._pg.key.key_code("c")    # p1_b7's own key still dispatches


def test_no_key_bridge_object_is_a_noop():
    dev = _fake_dev(fd=3, key_codes=list(range(42, 54)))
    w, posted = _watcher({"p1": dev})                       # key_bridge=None
    w.set_bridge({"p1_l2": "f13"})
    w.handle_event("p1", dev, _event(EV_KEY, 52, 1))        # must not raise
    assert posted[0].key == w._pg.key.key_code("v")         # p1_l2's own dispatch still fires
