"""Deck "exit game" combo: hold P1 Start + P2 Start (configurable) to quit a game.

While a game runs, RetroArch has keyboard focus, so Arcadia's own window never
sees the deck's keys. This watcher reads the deck's input devices directly
(Linux evdev, ``/dev/input/event*``) — read-only, nothing is grabbed, the game
still receives every press — and reports when the combo has been **held** for
``hold`` seconds. A quick press-together (2-player starts) never fires.

Needs the ``evdev`` Python package and read access to the devices (the user in
the ``input`` group). Without either, :meth:`DeckExitWatcher.start` returns
False with a logged reason and everything else keeps working.

Callbacks run on the watcher thread:
  * ``on_arm()``    — all combo keys are down (show "Hold to exit…")
  * ``on_cancel()`` — released before the hold time
  * ``on_fire()``   — held long enough (quit the game); fires once per hold
"""

from __future__ import annotations

import logging
import select
import threading
import time

log = logging.getLogger("arcadia.exit")

# evdev KEY_* names whose pygame key name isn't simply the lower-cased suffix.
_SPECIAL = {
    "KEY_LEFTCTRL": "left ctrl", "KEY_RIGHTCTRL": "right ctrl",
    "KEY_LEFTALT": "left alt", "KEY_RIGHTALT": "right alt",
    "KEY_LEFTSHIFT": "left shift", "KEY_RIGHTSHIFT": "right shift",
    "KEY_LEFTMETA": "left meta", "KEY_RIGHTMETA": "right meta",
    "KEY_LEFTBRACE": "[", "KEY_RIGHTBRACE": "]", "KEY_ENTER": "return",
    "KEY_ESC": "escape", "KEY_SPACE": "space", "KEY_MINUS": "-", "KEY_EQUAL": "=",
    "KEY_SEMICOLON": ";", "KEY_APOSTROPHE": "'", "KEY_COMMA": ",", "KEY_DOT": ".",
    "KEY_SLASH": "/", "KEY_BACKSLASH": "\\", "KEY_GRAVE": "`", "KEY_TAB": "tab",
    "KEY_BACKSPACE": "backspace",
    "KEY_KP0": "[0]", "KEY_KP1": "[1]", "KEY_KP2": "[2]", "KEY_KP3": "[3]",
    "KEY_KP4": "[4]", "KEY_KP5": "[5]", "KEY_KP6": "[6]", "KEY_KP7": "[7]",
    "KEY_KP8": "[8]", "KEY_KP9": "[9]",
}


def evdev_key_name(code_name: str) -> str:
    """evdev ``KEY_*`` name -> the pygame key name the deck profile uses."""
    if code_name in _SPECIAL:
        return _SPECIAL[code_name]
    return code_name[4:].lower() if code_name.startswith("KEY_") else code_name.lower()


class ComboTracker:
    """Pure hold-timer state machine (no I/O, fully testable)."""

    def __init__(self, keys, hold: float):
        self.keys = {k.lower() for k in keys if k}
        self.hold = max(0.2, float(hold))
        self.down: set[str] = set()
        self.since: float | None = None
        self.fired = False

    def key(self, name: str, pressed: bool, now: float) -> str | None:
        """Feed a key change. Returns "arm" / "cancel" when that happens."""
        name = name.lower()
        if name not in self.keys:
            return None
        was_armed = self.since is not None
        if pressed:
            self.down.add(name)
        else:
            self.down.discard(name)
        all_down = bool(self.keys) and self.keys <= self.down
        if all_down and not was_armed:
            self.since = now
            self.fired = False
            return "arm"
        if not all_down and was_armed:
            self.since = None
            fired, self.fired = self.fired, False
            return None if fired else "cancel"
        return None

    def tick(self, now: float) -> str | None:
        """Call regularly. Returns "fire" once when the hold time is reached."""
        if self.since is not None and not self.fired and now - self.since >= self.hold:
            self.fired = True
            return "fire"
        return None


class AnyKeyTracker:
    """Fires once on the first key-down seen; pure (no I/O), fully testable.

    Used for an attract-mode game demo, where a single press should return to
    the menu — unlike :class:`ComboTracker`'s hold-to-exit combo for real play.
    """

    def __init__(self) -> None:
        self.fired = False

    def key(self, pressed: bool) -> str | None:
        if pressed and not self.fired:
            self.fired = True
            return "fire"
        return None


def _import_evdev():
    try:
        import evdev  # noqa: PLC0415
        return evdev
    except ImportError:
        return None


def availability(evdev_mod=None) -> tuple[bool, str]:
    """(usable, reason) — for a start-up log line."""
    ev = evdev_mod or _import_evdev()
    if ev is None:
        return False, "python 'evdev' package not installed"
    try:
        paths = ev.list_devices()
    except OSError as exc:
        return False, f"cannot list input devices: {exc}"
    if not paths:
        return False, ("no readable input devices — add the user to the 'input' "
                       "group and log in again")
    return True, f"{len(paths)} input device(s) readable"


class DeckExitWatcher:
    """Background thread watching the deck for the exit combo."""

    def __init__(self, keys, hold: float, on_arm=None, on_cancel=None, on_fire=None,
                 evdev_mod=None, clock=time.monotonic):
        self.tracker = ComboTracker(keys, hold)
        self.on_arm = on_arm or (lambda: None)
        self.on_cancel = on_cancel or (lambda: None)
        self.on_fire = on_fire or (lambda: None)
        self._ev = evdev_mod
        self._clock = clock
        self._devices: list = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- event handling (also used directly by tests) ----------------------------
    def handle_key(self, code_name: str, value: int) -> None:
        """value: 1 = down, 0 = up, 2 = autorepeat (ignored)."""
        if value == 2:
            return
        result = self.tracker.key(evdev_key_name(code_name), value == 1, self._clock())
        self._dispatch(result)

    def poll(self) -> None:
        self._dispatch(self.tracker.tick(self._clock()))

    def _dispatch(self, result: str | None) -> None:
        try:
            if result == "arm":
                self.on_arm()
            elif result == "cancel":
                self.on_cancel()
            elif result == "fire":
                log.info("exit combo held — quitting the game")
                self.on_fire()
        except Exception:  # noqa: BLE001 - a callback must never kill the watcher
            log.exception("exit-combo callback failed")

    # -- devices ------------------------------------------------------------------
    def _open_devices(self) -> list:
        ev = self._ev
        wanted = set()
        for code, name in ev.ecodes.KEY.items() if hasattr(ev.ecodes, "KEY") else []:
            for n in (name if isinstance(name, (list, tuple)) else [name]):
                if evdev_key_name(n) in self.tracker.keys:
                    wanted.add(code)
        devices = []
        for path in ev.list_devices():
            try:
                dev = ev.InputDevice(path)
                keys = set(dev.capabilities().get(ev.ecodes.EV_KEY, []))
                if wanted & keys:
                    devices.append(dev)
                else:
                    dev.close()
            except OSError:
                continue
        return devices

    def start(self) -> bool:
        if self._ev is None:
            self._ev = _import_evdev()
        if self._ev is None:
            log.warning("exit combo off: python 'evdev' package not installed")
            return False
        try:
            self._devices = self._open_devices()
        except OSError as exc:
            log.warning("exit combo off: %s", exc)
            return False
        if not self._devices:
            log.warning("exit combo off: no readable deck/keyboard device (is the user "
                        "in the 'input' group?)")
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="exit-combo", daemon=True)
        self._thread.start()
        return True

    def _run(self) -> None:
        ev = self._ev
        fds = {dev.fd: dev for dev in self._devices}
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select(list(fds), [], [], 0.05)
            except (OSError, ValueError):
                break
            for fd in ready:
                dev = fds.get(fd)
                try:
                    for event in dev.read():
                        if event.type == ev.ecodes.EV_KEY:
                            name = ev.ecodes.KEY.get(event.code, "")
                            if isinstance(name, (list, tuple)):
                                name = name[0]
                            self.handle_key(str(name), event.value)
                except (BlockingIOError, OSError):
                    continue
            self.poll()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        for dev in self._devices:
            try:
                dev.close()
            except OSError:
                pass
        self._devices = []


class AnyKeyWatcher:
    """Background thread: fires ``on_fire()`` once on the first key press from
    any readable input device (deck or keyboard) — a single-press exit for an
    attract-mode game demo, unlike :class:`DeckExitWatcher`'s hold combo.

    Same evdev/read-only approach as :class:`DeckExitWatcher`; degrades the
    same way (logged once) without the ``evdev`` package or device access.
    """

    def __init__(self, on_fire=None, evdev_mod=None):
        self.tracker = AnyKeyTracker()
        self.on_fire = on_fire or (lambda: None)
        self._ev = evdev_mod
        self._devices: list = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _open_devices(self) -> list:
        ev = self._ev
        devices = []
        for path in ev.list_devices():
            try:
                dev = ev.InputDevice(path)
                if ev.ecodes.EV_KEY in dev.capabilities():
                    devices.append(dev)
                else:
                    dev.close()
            except OSError:
                continue
        return devices

    def start(self) -> bool:
        if self._ev is None:
            self._ev = _import_evdev()
        if self._ev is None:
            log.warning("demo any-key exit off: python 'evdev' package not installed")
            return False
        try:
            self._devices = self._open_devices()
        except OSError as exc:
            log.warning("demo any-key exit off: %s", exc)
            return False
        if not self._devices:
            log.warning("demo any-key exit off: no readable input device (is the user "
                        "in the 'input' group?)")
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="demo-anykey", daemon=True)
        self._thread.start()
        return True

    def _run(self) -> None:
        ev = self._ev
        fds = {dev.fd: dev for dev in self._devices}
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select(list(fds), [], [], 0.05)
            except (OSError, ValueError):
                break
            for fd in ready:
                dev = fds.get(fd)
                try:
                    for event in dev.read():
                        if (event.type == ev.ecodes.EV_KEY
                                and self.tracker.key(event.value == 1)):
                            try:
                                self.on_fire()
                            except Exception:  # noqa: BLE001
                                log.exception("demo any-key callback failed")
                            return
                except (BlockingIOError, OSError):
                    continue

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        for dev in self._devices:
            try:
                dev.close()
            except OSError:
                pass
        self._devices = []
