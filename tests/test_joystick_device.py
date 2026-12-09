import types

from arcadia.hw import joystick_device as jd


def _fake_evdev(devices):
    """devices: {path: {"phys": ..., "name": ..., "keys": [...], "abs": [...]}}"""
    class AbsInfo:
        def __init__(self, lo, hi):
            self.min, self.max = lo, hi

    class Dev:
        def __init__(self, path):
            self.path = path
            self.fd = hash(path) % 1000
            self.phys = devices[path]["phys"]
            self.name = devices[path]["name"]
            self.closed = False

        def capabilities(self):
            d = devices[self.path]
            caps = {}
            if d.get("keys"):
                caps[1] = d["keys"]
            if d.get("abs"):
                caps[3] = [(code, AbsInfo(-32768, 32767)) for code in d["abs"]]
            return caps

        def absinfo(self, code):
            return AbsInfo(-32768, 32767)

        def close(self):
            self.closed = True

    # Real evdev.ecodes.BTN is populated only from the kernel's BTN_* macros —
    # a KEY_* code numerically in the same range (e.g. a keyboard's vendor
    # hotkey) is deliberately absent here, mirroring that distinction.
    ecodes = types.SimpleNamespace(
        EV_KEY=1, EV_ABS=3, ABS_HAT0X=16, ABS_HAT0Y=17, KEY={},
        BTN={0x110: "BTN_LEFT", 0x111: "BTN_RIGHT", 0x112: "BTN_MIDDLE",   # mouse, not joystick
            0x120: "BTN_TRIGGER", 0x130: "BTN_SOUTH", 0x131: "BTN_EAST"})
    return types.SimpleNamespace(list_devices=lambda: list(devices), InputDevice=Dev,
                                 ecodes=ecodes)


def test_list_joystick_devices_filters_by_hat_or_high_btn_codes():
    ev = _fake_evdev({
        "/dev/input/event3": {"phys": "usb-...-1/input0", "name": "Stick A",
                              "abs": [16, 17]},                 # hat -> joystick
        "/dev/input/event5": {"phys": "usb-...-2/input0", "name": "Pad B",
                              "keys": [0x130, 0x131]},           # BTN_SOUTH range
        "/dev/input/event7": {"phys": "usb-...-3/input0", "name": "Keyboard",
                              "keys": [30, 31]},                 # KEY_A, KEY_S: not a joystick
    })
    found = {d["name"] for d in jd.list_joystick_devices(ev)}
    assert found == {"Stick A", "Pad B"}


def test_list_joystick_devices_excludes_keyboard_vendor_hotkeys_in_same_code_range():
    # Regression: a numeric-only "code >= 0x120" threshold misclassified a real
    # multimedia keyboard's vendor hotkeys (KEY_* codes, not BTN_*, but numbered
    # in the same range) as a joystick on this machine.
    ev = _fake_evdev({
        "/dev/input/event7": {"phys": "wmi/input0", "name": "HP WMI hotkeys",
                              "keys": [358, 465, 531, 532]},
        "/dev/input/event4": {"phys": "usb-...-2/input2:1", "name": "Logitech K400 Plus",
                              "keys": [353, 354, 358, 362]},
    })
    assert jd.list_joystick_devices(ev) == []


def test_list_joystick_devices_excludes_touchpad_mouse_buttons():
    # Regression: a keyboard+touchpad combo (e.g. a Logitech K400) legitimately
    # reports real BTN_LEFT/RIGHT/MIDDLE (named BTN_*, but mouse buttons, not
    # joystick ones) — membership in ecodes.BTN alone isn't enough either.
    ev = _fake_evdev({
        "/dev/input/event4": {"phys": "usb-...-2/input2:1", "name": "K400 Plus",
                              "keys": [0x110, 0x111, 0x112]},
    })
    assert jd.list_joystick_devices(ev) == []


def test_resolve_device_matches_phys_or_returns_none():
    ev = _fake_evdev({
        "/dev/input/event3": {"phys": "usb-...-1/input0", "name": "Stick A", "abs": [16, 17]},
    })
    dev = jd.resolve_device("usb-...-1/input0", ev)
    assert dev is not None and dev.name == "Stick A"
    assert jd.resolve_device("usb-...-9/input0", ev) is None   # not connected
    assert jd.resolve_device("", ev) is None


def test_joypad_index_for_pins_orders_by_event_node_number():
    ev = _fake_evdev({
        "/dev/input/event15": {"phys": "usb-...-5/input0", "name": "P2", "abs": [16, 17]},
        "/dev/input/event3": {"phys": "usb-...-1/input0", "name": "P1", "abs": [16, 17]},
    })
    idx = jd.joypad_index_for_pins({"p1": "usb-...-1/input0", "p2": "usb-...-5/input0"}, ev)
    assert idx == {"p1": 0, "p2": 1}


def test_joypad_index_for_pins_skips_unresolved():
    ev = _fake_evdev({"/dev/input/event3": {"phys": "usb-...-1/input0", "name": "P1",
                                            "abs": [16, 17]}})
    idx = jd.joypad_index_for_pins({"p1": "usb-...-1/input0", "p2": "usb-...-9/input0"}, ev)
    assert idx == {"p1": 0}   # p2 not currently connected -> simply absent


def test_no_evdev_degrades_to_empty(monkeypatch):
    monkeypatch.setattr(jd, "_import_evdev", lambda: None)
    assert jd.list_joystick_devices() == []
    assert jd.resolve_device("usb-...-1/input0") is None
    assert jd.joypad_index_for_pins({"p1": "x"}) == {}


# -- DeviceIdentifyWatcher ------------------------------------------------------------
def _fake_evdev_select(devices, press_on):
    """Like _fake_evdev, but InputDevice.read() yields one event (EV_KEY press)
    for `press_on` path, nothing for the rest; also monkeypatches select.select."""
    ev = _fake_evdev(devices)

    class Event:
        def __init__(self, type_, code, value):
            self.type, self.code, self.value = type_, code, value

    orig_dev = ev.InputDevice

    class Dev(orig_dev):
        def read(self):
            if self.path == press_on:
                return [Event(1, 1, 1)]   # EV_KEY, code 1, pressed
            return []

    ev.InputDevice = Dev
    return ev


def test_device_identify_watcher_fires_with_phys_and_name(monkeypatch):
    import select as select_mod
    devices = {
        "/dev/input/event3": {"phys": "usb-...-1/input0", "name": "Stick A", "keys": [0x120]},
    }
    ev = _fake_evdev_select(devices, press_on="/dev/input/event3")
    seen = []
    w = jd.DeviceIdentifyWatcher(on_fire=lambda phys, name: seen.append((phys, name)),
                                 evdev_mod=ev)

    def fake_select(rlist, wlist, xlist, timeout):
        return (rlist, [], []) if rlist else ([], [], [])
    monkeypatch.setattr(select_mod, "select", fake_select)

    assert w.start() is True
    w._thread.join(timeout=1)
    assert seen == [("usb-...-1/input0", "Stick A")]
    w.stop()


def test_device_identify_watcher_off_without_devices():
    ev = _fake_evdev({})
    assert jd.DeviceIdentifyWatcher(evdev_mod=ev).start() is False
