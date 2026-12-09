"""Identify physical joystick/gamepad HID devices for a "joystick" deck.

Two identical arcade-encoder boards (same USB vendor/product id and product
string — the normal case for a cabinet with one board per player) cannot be
told apart by name, VID/PID, or pygame's joystick API. The one thing that
*does* distinguish them is each device's physical USB topology (``.phys``,
e.g. ``"usb-0000:00:14.0-1/input0"``), which is stable across reboots as long
as the board stays wired to the same physical port — the normal case for a
built cabinet. Everything here keys P1/P2 identity on that string.

Needs the ``evdev`` Python package and read access to the devices, same as
``hw/exit_combo.py``; degrades the same way (returns empty/None) without
either.
"""

from __future__ import annotations

import logging
import re
import select
import threading

log = logging.getLogger("arcadia.joystick")

# A device counts as joystick-capable if it reports a hat axis (the common
# digital d-pad on an arcade-encoder board) or a real joystick/gamepad button
# (BTN_JOYSTICK=0x120 and up). Neither half of that check is sufficient alone
# — confirmed against the real hardware on this machine:
#  - A plain numeric threshold ("code >= 0x120") alone is too loose: ordinary
#    keyboards' vendor/multimedia-hotkey KEY_* codes are often numbered well
#    above 0x120 too (an HP WMI hotkey device did exactly this).
#  - Checking membership in evdev's ``ecodes.BTN`` dict alone is also too
#    loose: a keyboard+touchpad combo (a Logitech K400) legitimately reports
#    real BTN_LEFT/BTN_RIGHT/BTN_MIDDLE (0x110-0x117) for its touchpad — named
#    BTN_*, but mouse buttons, not joystick ones.
# Requiring *both* (>= 0x120 AND named BTN_*) excludes both false positives
# while still matching a real joystick/gamepad's BTN_TRIGGER/BTN_SOUTH/etc.
_BTN_JOYSTICK_START = 0x120


def _import_evdev():
    try:
        import evdev  # noqa: PLC0415
        return evdev
    except ImportError:
        return None


def _is_joystick_capable(dev, ev) -> bool:
    caps = dev.capabilities()
    abs_codes = {c[0] if isinstance(c, tuple) else c for c in caps.get(ev.ecodes.EV_ABS, [])}
    if ev.ecodes.ABS_HAT0X in abs_codes or ev.ecodes.ABS_HAT0Y in abs_codes:
        return True
    key_codes = caps.get(ev.ecodes.EV_KEY, [])
    btn_codes = getattr(ev.ecodes, "BTN", {})
    return any(c >= _BTN_JOYSTICK_START and c in btn_codes for c in key_codes)


def list_joystick_devices(evdev_mod=None) -> list[dict]:
    """Readable joystick-capable devices: ``[{"path", "phys", "name"}, ...]``."""
    ev = evdev_mod or _import_evdev()
    if ev is None:
        return []
    out: list[dict] = []
    for path in ev.list_devices():
        try:
            dev = ev.InputDevice(path)
        except OSError:
            continue
        try:
            if _is_joystick_capable(dev, ev):
                out.append({"path": path, "phys": dev.phys, "name": dev.name})
        finally:
            dev.close()
    return out


def resolve_device(phys: str, evdev_mod=None):
    """The live device whose ``.phys`` matches ``phys``, or None if unplugged."""
    ev = evdev_mod or _import_evdev()
    if ev is None or not phys:
        return None
    for path in ev.list_devices():
        try:
            dev = ev.InputDevice(path)
        except OSError:
            continue
        if dev.phys == phys:
            return dev
        dev.close()
    return None


def _node_num(path: str) -> int:
    m = re.search(r"(\d+)$", path)
    return int(m.group(1)) if m else 0


def joypad_index_for_pins(pins: dict[str, str], evdev_mod=None) -> dict[str, int]:
    """Best-effort ``{"p1": sdl_index, "p2": sdl_index}`` for RetroArch's
    ``input_playerN_joypad_index``.

    Heuristic, not a documented guarantee: correlates each pinned ``phys`` to
    a joypad index by ascending evdev enumeration order, since neither pygame
    nor RetroArch expose a direct "phys -> joypad index" lookup. If this
    heuristic ever disagrees with RetroArch's own assignment, the symptom is
    P1/P2 controls swapped in-game — annoying, not dangerous. Re-check
    against RetroArch's own startup log if that happens.
    """
    ev = evdev_mod or _import_evdev()
    if ev is None:
        return {}
    devices = sorted(list_joystick_devices(ev), key=lambda d: _node_num(d["path"]))
    phys_to_index = {d["phys"]: i for i, d in enumerate(devices)}
    return {slot: phys_to_index[phys] for slot, phys in pins.items() if phys in phys_to_index}


class DeviceIdentifyWatcher:
    """One-shot background watcher: fires once, naming the first
    joystick-capable device to send a button/hat press — used by the F3
    screen's "assign this physical board to P1/P2" step, where the device
    isn't pinned yet so there's nothing to read it by other than scanning
    every currently-connected candidate. Mirrors
    ``exit_combo.AnyKeyWatcher``'s one-shot start()/stop() shape.

    ``on_fire(phys, name)`` runs on the watcher thread.
    """

    def __init__(self, on_fire=None, evdev_mod=None):
        self.on_fire = on_fire or (lambda phys, name: None)
        self._ev = evdev_mod
        self._devices: list = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._fired = False

    def start(self) -> bool:
        if self._ev is None:
            self._ev = _import_evdev()
        if self._ev is None:
            log.warning("device-identify off: python 'evdev' package not installed")
            return False
        candidates = list_joystick_devices(self._ev)
        devices = []
        for c in candidates:
            try:
                devices.append((c, self._ev.InputDevice(c["path"])))
            except OSError:
                continue
        if not devices:
            log.warning("device-identify off: no readable joystick device")
            return False
        self._devices = devices
        self._stop.clear()
        self._fired = False
        self._thread = threading.Thread(target=self._run, name="joy-identify", daemon=True)
        self._thread.start()
        return True

    def _run(self) -> None:
        ev = self._ev
        fds = {dev.fd: (meta, dev) for meta, dev in self._devices}
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select(list(fds), [], [], 0.05)
            except (OSError, ValueError):
                break
            for fd in ready:
                meta, dev = fds[fd]
                try:
                    for event in dev.read():
                        if self._fired:
                            continue
                        is_press = ((event.type == ev.ecodes.EV_KEY and event.value == 1)
                                   or (event.type == ev.ecodes.EV_ABS
                                       and event.code in (ev.ecodes.ABS_HAT0X,
                                                          ev.ecodes.ABS_HAT0Y)
                                       and event.value != 0))
                        if is_press:
                            self._fired = True
                            try:
                                self.on_fire(meta["phys"], meta["name"])
                            except Exception:  # noqa: BLE001
                                log.exception("device-identify callback failed")
                            return
                except (BlockingIOError, OSError):
                    continue

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        for _, dev in self._devices:
            try:
                dev.close()
            except OSError:
                pass
        self._devices = []
