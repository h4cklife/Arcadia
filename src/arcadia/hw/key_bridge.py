"""Virtual keyboard (uinput) bridge: lets a raw button on ANY pinned joystick
board inject a real OS keystroke, so RetroArch's additive keyboard-bind layer
can OR two *independent* physical controllers into one player's action —
something RetroArch's native joypad binding has no syntax for (exactly one
physical pad per player slot). Degrades gracefully (like
``joystick_device._import_evdev``) when the ``evdev`` package or
``/dev/uinput`` access isn't available — the feature is then simply off,
nothing else in Arcadia is affected.
"""

from __future__ import annotations

import logging

log = logging.getLogger("arcadia.keybridge")


# pygame-style key names whose evdev name isn't just the upper-cased name.
_EVDEV_NAMES = {"return": "KEY_ENTER", "escape": "KEY_ESC", "page up": "KEY_PAGEUP",
                "page down": "KEY_PAGEDOWN", "left ctrl": "KEY_LEFTCTRL",
                "right ctrl": "KEY_RIGHTCTRL", "[": "KEY_LEFTBRACE", "]": "KEY_RIGHTBRACE",
                "/": "KEY_SLASH", "-": "KEY_MINUS", "=": "KEY_EQUAL", ".": "KEY_DOT",
                ",": "KEY_COMMA", ";": "KEY_SEMICOLON", "'": "KEY_APOSTROPHE"}


def evdev_key_name(name: str) -> str:
    """pygame-style key name -> evdev code name: "left shift" -> "KEY_LEFTSHIFT",
    "return" -> "KEY_ENTER", "1" -> "KEY_1", "insert" -> "KEY_INSERT"."""
    n = name.lower().strip()
    return _EVDEV_NAMES.get(n, "KEY_" + n.upper().replace(" ", ""))


def _import_evdev():
    try:
        import evdev
        return evdev
    except ImportError:
        return None


class KeyBridge:
    """Owns one virtual keyboard device exposing a fixed set of keys (uinput
    capabilities can't grow after creation, so the key set is decided once,
    up front, by whatever calls the constructor)."""

    def __init__(self, key_names: list[str], evdev_mod=None):
        self._ev = evdev_mod or _import_evdev()
        self._ui = None
        self._codes: dict[str, int] = {}
        if self._ev is None:
            log.warning("key bridge off: python 'evdev' package not installed")
            return
        self._codes = {}
        for name in key_names:
            code = self._ev.ecodes.ecodes.get(evdev_key_name(name))
            if code is None:
                log.warning("key bridge: unknown key %r — skipped", name)
                continue
            self._codes[name] = code
        try:
            self._ui = self._ev.UInput({self._ev.ecodes.EV_KEY: list(self._codes.values())},
                                       name="arcadia-key-bridge")
        except Exception as exc:  # noqa: BLE001 - evdev.uinput.UInputError isn't an OSError
            log.warning("key bridge off: could not open /dev/uinput (%s) — "
                       "needs the uinput udev rule from install.sh", exc)

    @property
    def available(self) -> bool:
        return self._ui is not None

    def press(self, key_name: str, down: bool) -> None:
        if self._ui is None:
            return
        code = self._codes.get(key_name)
        if code is None:
            return
        self._ui.write(self._ev.ecodes.EV_KEY, code, 1 if down else 0)
        self._ui.syn()

    def close(self) -> None:
        if self._ui is not None:
            self._ui.close()
            self._ui = None
