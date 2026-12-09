"""Steady-state reader for a "joystick"-kind deck: menu navigation + the
exit-combo, for a true HID joystick/gamepad (unlike X-Arcade's keyboard HID,
which just types into whichever window has focus on its own).

:class:`JoystickDeckWatcher` reads the pinned P1/P2 evdev devices directly
(read-only, nothing grabbed) and, for each button/hat/axis transition that
matches a configured :class:`~arcadia.hw.deck.DeckControl`, posts a real
synthetic ``pygame.KEYDOWN``/``KEYUP`` event for that control's assigned
(virtual) key name — the exact precedent already used by ``ui/app.py``'s
``KeyRepeater`` for hold-to-scroll. This lets the rest of Arcadia's dispatch
code treat a joystick deck exactly like a keyboard deck, unchanged.

Runs for the whole process while a joystick deck is active (unlike
``exit_combo.DeckExitWatcher``, which is started per game launch), since menu
navigation needs it whenever Arcadia's own window has focus.
"""

from __future__ import annotations

import logging
import select
import threading
import time

from . import exit_combo as ec
from .joystick_device import _import_evdev

log = logging.getLogger("arcadia.joystick")

# Fraction of an analog axis's half-range from center counted as "pressed".
_DEADZONE = 0.5


class JoystickDeckWatcher:
    def __init__(self, profile, devices: dict, pygame_mod, on_identify=None,
                evdev_mod=None, clock=time.monotonic, key_bridge=None):
        self.profile = profile
        self.devices = {player: dev for player, dev in devices.items() if dev is not None}
        self._pg = pygame_mod
        self.on_identify = on_identify or (lambda player, source, code: None)
        self._ev = evdev_mod or _import_evdev()
        self._clock = clock
        self._combo = ec.ComboTracker(profile.exit_keys(), profile.exit_hold)
        self._on_arm = self._on_cancel = self._on_fire = lambda: None
        self._hat_state: dict[str, dict[str, int]] = {}
        self._axis_state: dict[str, dict[int, int]] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # Per-launch control-id -> key-name bridge (e.g. pinball flippers that
        # need a second board's button to also act on player 1's RetroArch
        # input) — see set_bridge()/clear_bridge().
        self._key_bridge = key_bridge
        self._bridge: dict[str, str] = {}

    # -- exit combo: callbacks are per-launch, the device reader is not ------
    def set_combo_callbacks(self, on_arm, on_cancel, on_fire) -> None:
        self._on_arm = on_arm or (lambda: None)
        self._on_cancel = on_cancel or (lambda: None)
        self._on_fire = on_fire or (lambda: None)

    def clear_combo_callbacks(self) -> None:
        self._on_arm = self._on_cancel = self._on_fire = lambda: None

    # -- key bridge: per-launch, like the combo callbacks above --------------
    def set_bridge(self, mapping: dict[str, str]) -> None:
        self._bridge = dict(mapping)

    def clear_bridge(self) -> None:
        self._bridge = {}

    # -- lifecycle ------------------------------------------------------------
    def start(self) -> bool:
        if self._ev is None or not self.devices:
            log.warning("joystick deck off: %s",
                       "python 'evdev' package not installed" if self._ev is None
                       else "no connected/pinned device")
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="joystick-deck", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        for dev in self.devices.values():
            try:
                dev.close()
            except OSError:
                pass

    def update_devices(self, devices: dict) -> bool:
        """Re-point the watcher at newly resolved P1/P2 devices — e.g. after
        the F3 screen assigns a device live, which this watcher has no other
        way to notice since it only reads the devices it was given at
        construction. Combo callbacks set via :meth:`set_combo_callbacks`
        survive (``stop()`` doesn't touch them); in-progress hat/axis state
        does not, since it refers to the old devices.
        """
        self.stop()
        self.devices = {player: dev for player, dev in devices.items() if dev is not None}
        self._hat_state.clear()
        self._axis_state.clear()
        return self.start()

    def _run(self) -> None:
        fds = {dev.fd: (player, dev) for player, dev in self.devices.items()}
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select(list(fds), [], [], 0.05)
            except (OSError, ValueError):
                break
            for fd in ready:
                player, dev = fds[fd]
                try:
                    for event in dev.read():
                        self.handle_event(player, dev, event)
                except (BlockingIOError, OSError):
                    continue
            self._dispatch(self._combo.tick(self._clock()))

    # -- event handling (also used directly by tests) ------------------------
    def handle_event(self, player: str, dev, event) -> None:
        ev = self._ev
        if event.type == ev.ecodes.EV_KEY:
            idx = self._button_index(dev, event.code)
            self._transition(player, "button", str(idx), event.value == 1)
        elif event.type == ev.ecodes.EV_ABS:
            if event.code == ev.ecodes.ABS_HAT0X:
                self._hat_axis(player, "x", event.value)
            elif event.code == ev.ecodes.ABS_HAT0Y:
                self._hat_axis(player, "y", event.value)
            else:
                self._analog_axis(player, dev, event.code, event.value)

    def _button_index(self, dev, code) -> int:
        codes = sorted(dev.capabilities().get(self._ev.ecodes.EV_KEY, []))
        return codes.index(code) if code in codes else code

    def _hat_axis(self, player: str, axis: str, value: int) -> None:
        state = self._hat_state.setdefault(player, {"x": 0, "y": 0})
        prev = state[axis]
        if prev == value:
            return
        state[axis] = value
        lo, hi = {"x": ("left", "right"), "y": ("up", "down")}[axis]
        if prev == -1:
            self._transition(player, "hat", f"0:{lo}", False)
        elif prev == 1:
            self._transition(player, "hat", f"0:{hi}", False)
        if value == -1:
            self._transition(player, "hat", f"0:{lo}", True)
        elif value == 1:
            self._transition(player, "hat", f"0:{hi}", True)

    def _analog_axis(self, player: str, dev, code: int, value: int) -> None:
        ev = self._ev
        caps = dev.capabilities().get(ev.ecodes.EV_ABS, [])
        hats = (ev.ecodes.ABS_HAT0X, ev.ecodes.ABS_HAT0Y)
        codes = sorted({c[0] if isinstance(c, tuple) else c for c in caps} - set(hats))
        idx = codes.index(code) if code in codes else code
        info = dev.absinfo(code) if hasattr(dev, "absinfo") else None
        lo, hi = (info.min, info.max) if info else (-32768, 32767)
        mid, span = (lo + hi) / 2, ((hi - lo) / 2) or 1
        norm = (value - mid) / span
        new_sign = 1 if norm >= _DEADZONE else -1 if norm <= -_DEADZONE else 0
        state = self._axis_state.setdefault(player, {})
        prev_sign = state.get(code, 0)
        if new_sign == prev_sign:
            return
        state[code] = new_sign
        if prev_sign != 0:
            self._transition(player, "axis", f"{idx}:{'+' if prev_sign > 0 else '-'}", False)
        if new_sign != 0:
            self._transition(player, "axis", f"{idx}:{'+' if new_sign > 0 else '-'}", True)

    def _transition(self, player: str, source: str, code: str, pressed: bool) -> None:
        if pressed:
            try:
                self.on_identify(player, source, code)
            except Exception:  # noqa: BLE001 - a callback must never kill the watcher
                log.exception("joystick identify callback failed")
        if self._key_bridge is not None:
            # A single physical button can legitimately be more than one
            # control at once (e.g. a cabinet's own "Button 7" also wired as
            # Pinball's L2, on a deck with no buttons to spare for a dedicated
            # flipper) — check every bridged control id directly against this
            # raw signal, rather than relying on control_for_joy(), which
            # only ever returns one (first-match) control for it.
            for cid, key in self._bridge.items():
                c = self.profile.control(cid)
                if (c is not None and c.source == source and c.joy_player == player
                        and c.joy_code == code):
                    self._key_bridge.press(key, pressed)
        ctrl = self.profile.control_for_joy(player, source, code)
        if ctrl is None or not ctrl.key:
            return
        self._dispatch(self._combo.key(ctrl.key, pressed, self._clock()))
        self._post_key(ctrl.key, pressed)

    def _post_key(self, key: str, pressed: bool) -> None:
        pg = self._pg
        try:
            code = pg.key.key_code(key)
            attrs = {"key": code, "unicode": "", "mod": 0, "scancode": 0,
                    "arcadia_repeat": False}
            pg.event.post(pg.event.Event(pg.KEYDOWN if pressed else pg.KEYUP, attrs))
        except Exception:  # noqa: BLE001 - e.g. a full event queue
            log.exception("could not post synthetic key event for %r", key)

    def _dispatch(self, result) -> None:
        try:
            if result == "arm":
                self._on_arm()
            elif result == "cancel":
                self._on_cancel()
            elif result == "fire":
                log.info("exit combo held — quitting the game")
                self._on_fire()
        except Exception:  # noqa: BLE001
            log.exception("exit-combo callback failed")
