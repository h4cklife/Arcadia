"""Virtual-keyboard (uinput) bridge: fake-evdev tests, mirrors test_exit_combo.py's style."""

from __future__ import annotations

import types

from arcadia.hw.key_bridge import KeyBridge

EV_KEY = 1
CODES = {"KEY_F13": 183, "KEY_F14": 184}


def _fake_ev(fail: bool = False):
    events: list = []

    class FakeUInput:
        def __init__(self, caps, name=""):
            if fail:
                raise OSError("no permission")
            self.caps = caps
            self.name = name
            self.closed = False

        def write(self, etype, code, value):
            events.append((etype, code, value))

        def syn(self):
            events.append("SYN")

        def close(self):
            self.closed = True
            events.append("CLOSE")

    ev = types.SimpleNamespace(
        ecodes=types.SimpleNamespace(EV_KEY=EV_KEY, ecodes=dict(CODES)),
        UInput=FakeUInput,
    )
    return ev, events


def test_unavailable_without_evdev_package(monkeypatch):
    import arcadia.hw.key_bridge as kb
    monkeypatch.setattr(kb, "_import_evdev", lambda: None)
    bridge = KeyBridge(["f13"])
    assert bridge.available is False
    bridge.press("f13", True)   # no-op, must not raise


def test_unavailable_when_uinput_open_fails():
    ev, events = _fake_ev(fail=True)
    bridge = KeyBridge(["f13", "f14"], evdev_mod=ev)
    assert bridge.available is False
    bridge.press("f13", True)
    assert events == []


def test_unavailable_when_uinput_raises_a_plain_exception():
    # evdev.uinput.UInputError (the real "cannot open /dev/uinput for writing"
    # error) is NOT an OSError subclass — this must still degrade, not crash.
    class NotAnOSError(Exception):
        pass

    def raiser(*a, **k):
        raise NotAnOSError("cannot be opened for writing")

    ev, events = _fake_ev()
    ev.UInput = raiser
    bridge = KeyBridge(["f13"], evdev_mod=ev)
    assert bridge.available is False
    bridge.press("f13", True)
    assert events == []


def test_available_and_press_writes_code_and_syn():
    ev, events = _fake_ev()
    bridge = KeyBridge(["f13", "f14"], evdev_mod=ev)
    assert bridge.available is True
    bridge.press("f13", True)
    bridge.press("f13", False)
    assert events == [(EV_KEY, CODES["KEY_F13"], 1), "SYN",
                      (EV_KEY, CODES["KEY_F13"], 0), "SYN"]


def test_press_unknown_key_is_a_noop():
    ev, events = _fake_ev()
    bridge = KeyBridge(["f13"], evdev_mod=ev)
    bridge.press("f99", True)
    assert events == []


def test_close_releases_device():
    ev, events = _fake_ev()
    bridge = KeyBridge(["f13"], evdev_mod=ev)
    bridge.close()
    assert events == ["CLOSE"]
    assert bridge.available is False
