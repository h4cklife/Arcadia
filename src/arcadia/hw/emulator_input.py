"""Emulator (RetroArch) input: defaults, an overlay we can write, and a reader
for the user's real ``retroarch.cfg``.

Arcadia never edits ``retroarch.cfg``. To remap the emulator it writes a small
*overlay* cfg and launches RetroArch with ``--appendconfig <overlay>``, which
RetroArch layers on top of the user's config non-destructively.

All pure functions / dataclasses — no pygame, fully unit-testable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# RetroArch player-1 buttons we expose, in display order, with friendly labels.
RETRO_BUTTONS: tuple[str, ...] = (
    "up", "down", "left", "right",
    "a", "b", "x", "y", "l", "r", "l2", "r2", "start", "select",
)

BUTTON_LABELS: dict[str, str] = {
    "up": "D-pad Up", "down": "D-pad Down", "left": "D-pad Left",
    "right": "D-pad Right", "a": "A button", "b": "B button",
    "x": "X button", "y": "Y button", "l": "L shoulder", "r": "R shoulder",
    "l2": "L2 trigger", "r2": "R2 trigger",
    "start": "Start", "select": "Select",
}

# RetroArch's built-in default keyboard binds for player 1 (the "cheat sheet").
RETROARCH_DEFAULTS: dict[str, str] = {
    "up": "up", "down": "down", "left": "left", "right": "right",
    "a": "x", "b": "z", "x": "s", "y": "a",
    "l": "q", "r": "w", "start": "enter", "select": "rshift",
}

# RetroArch *global hotkeys* that default to a letter/space key an arcade deck
# might also emit (setting -> default key, in RetroArch key naming). When a deck
# button sends one of these keys we neutralize just the hotkey (`= "nul"`), so the
# button keeps its player binding but no longer triggers the global shortcut.
# Function keys / Esc / keypad defaults are omitted: a deck never sends them.
RETROARCH_HOTKEY_DEFAULTS: dict[str, str] = {
    "input_toggle_fullscreen": "f",
    "input_rewind": "r",
    "input_hold_fast_forward": "space",
    "input_toggle_fast_forward": "space",
    "input_hold_slowmotion": "e",
    "input_toggle_slowmotion": "e",
    "input_frame_advance": "k",
    "input_reset": "h",
    "input_pause_toggle": "p",
    "input_shader_next": "m",
    "input_shader_prev": "n",
    "input_movie_record_toggle": "o",
    "input_netplay_game_watch": "i",
}

# Fullscreen is always neutralized: Arcadia forces borderless fullscreen, so the
# toggle is pointless and is the one that bit the user (P2 Down == "f").
_ALWAYS_DISABLE_HOTKEYS = ("input_toggle_fullscreen",)

# A RetroArch keyboard hotkey line: input_<name> = "<key>". We skip player binds
# (input_playerN_*) and the joypad/axis/mouse variants (_btn/_axis/_mbtn), which
# are never keyboard keys.
_HOTKEY_CFG_LINE = re.compile(r'^\s*(input_[a-z0-9_]+)\s*=\s*"([^"]*)"\s*$')
_NON_KEYBOARD_SUFFIXES = ("_axis", "_btn", "_mbtn")


def _scan_bound_hotkeys(cfg_path, used_keys: set[str]) -> list[str]:
    """Hotkey settings in the real retroarch.cfg bound to a key the deck emits.

    Only real input-bind *families* qualify: a keyboard hotkey like
    ``input_hold_slowmotion`` always ships joypad siblings
    (``..._btn``/``..._axis``/``..._mbtn``). Settings without those siblings are
    not key binds and must never be touched — e.g. ``input_driver = "x"`` (the
    X11 driver), whose value coincidentally equals a deck key.
    """
    settings: dict[str, str] = {}
    try:
        with open(cfg_path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                m = _HOTKEY_CFG_LINE.match(line)
                if m:
                    settings[m.group(1)] = m.group(2).lower()
    except OSError:
        return []
    names = set(settings)
    out: list[str] = []
    for setting, value in settings.items():
        if setting.startswith("input_player"):
            continue
        if setting.endswith(_NON_KEYBOARD_SUFFIXES):
            continue
        if value not in used_keys:
            continue
        if not any(f"{setting}{suf}" in names for suf in _NON_KEYBOARD_SUFFIXES):
            continue  # not a key-bind family (e.g. input_driver) -> leave alone
        if setting not in out:
            out.append(setting)
    return out


def hotkeys_to_disable(keys_in_use, retroarch_cfg_path=None) -> list[str]:
    """RetroArch hotkey settings to switch off because a deck key collides.

    ``keys_in_use`` are RetroArch-named keys the deck emits (translate pygame
    names with :func:`pygame_to_retroarch` first). Combines a stock-default table
    (so a fresh RetroArch is covered before it writes a cfg) with a scan of the
    user's real ``retroarch.cfg`` (so whatever that version actually binds — e.g.
    ``input_hold_slowmotion`` on ``e`` — is caught). Fullscreen is always included.
    """
    used = {k.lower() for k in keys_in_use if k}
    out: list[str] = []
    for setting, default_key in RETROARCH_HOTKEY_DEFAULTS.items():
        if default_key in used and setting not in out:
            out.append(setting)
    if retroarch_cfg_path:
        for setting in _scan_bound_hotkeys(retroarch_cfg_path, used):
            if setting not in out:
                out.append(setting)
    for setting in _ALWAYS_DISABLE_HOTKEYS:
        if setting not in out:
            out.append(setting)
    return out


_CFG_LINE = re.compile(r'^\s*input_player1_(\w+)\s*=\s*"?([^"\n]*)"?\s*$')

# pygame key *names* -> RetroArch key names (they differ for specials/digits).
_PYGAME_TO_RETROARCH = {
    "return": "enter", "escape": "escape", "space": "space", "tab": "tab",
    "backspace": "backspace", "left shift": "shift", "right shift": "rshift",
    "left ctrl": "ctrl", "right ctrl": "ctrl", "left alt": "alt",
    "right alt": "alt", "up": "up", "down": "down", "left": "left",
    "right": "right",
}


def pygame_to_retroarch(key_name: str) -> str:
    """Translate a pygame key name to the RetroArch key name for a cfg binding.

    Letters pass through; top-row digits become ``num<d>``; common specials are
    translated; anything else is lower-cased as-is.
    """
    name = key_name.lower().strip()
    if name in _PYGAME_TO_RETROARCH:
        return _PYGAME_TO_RETROARCH[name]
    if len(name) == 1 and name.isdigit():
        return f"num{name}"
    return name


@dataclass
class EmulatorInputMap:
    """RetroArch button -> key name, for player 1 (and optionally player 2).

    RetroArch ships keyboard defaults for player 1 only, so the player-2 map is
    empty unless something (e.g. an arcade-deck profile) fills it in.
    """

    player1: dict[str, str] = field(default_factory=lambda: dict(RETROARCH_DEFAULTS))
    player2: dict[str, str] = field(default_factory=dict)
    trackball: bool = False   # emit a mouse index so trackball games see the mouse

    def key_for(self, button: str) -> str:
        return self.player1.get(button, "")

    def rebind(self, button: str, key_name: str) -> None:
        if button in RETRO_BUTTONS:
            self.player1[button] = key_name.lower().strip()


def default_retroarch_cfg_path() -> Path:
    """Where RetroArch keeps its main config on Linux."""
    return Path("~/.config/retroarch/retroarch.cfg").expanduser()


def parse_retroarch_cfg(path: str | Path) -> dict[str, str]:
    """Read actual ``input_player1_*`` bindings from a retroarch.cfg. {} if none."""
    p = Path(path)
    if not p.is_file():
        return {}
    out: dict[str, str] = {}
    try:
        for line in p.read_text(errors="ignore").splitlines():
            m = _CFG_LINE.match(line)
            if m:
                out[m.group(1)] = m.group(2).strip()
    except OSError:
        return {}
    return out


def load_emulator_input(path: str | Path | None) -> EmulatorInputMap:
    """Load Arcadia's emulator-input overlay source (TOML). Defaults if missing."""
    import tomllib

    if not path or not Path(path).is_file():
        return EmulatorInputMap()
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return EmulatorInputMap()
    p1 = dict(RETROARCH_DEFAULTS)
    for btn, key in raw.get("player1", {}).items():
        if btn in RETRO_BUTTONS and isinstance(key, str) and key.strip():
            p1[btn] = key.strip().lower()
    p2: dict[str, str] = {}
    for btn, key in raw.get("player2", {}).items():
        if btn in RETRO_BUTTONS and isinstance(key, str) and key.strip():
            p2[btn] = key.strip().lower()
    return EmulatorInputMap(player1=p1, player2=p2,
                            trackball=bool(raw.get("trackball", False)))


def to_retroarch_cfg(imap: EmulatorInputMap) -> str:
    """Render the overlay RetroArch reads via --appendconfig.

    Only buttons that *differ* from RetroArch's defaults are written, so the
    overlay overrides exactly what the user changed and leaves everything else
    (including their own retroarch.cfg customizations) untouched.
    """
    lines = ["# Arcadia emulator-input overlay (applied with --appendconfig).",
             "# Only buttons you changed are listed; others keep your retroarch.cfg.",
             "# Generated — edit config/emulator_input.toml and regenerate."]
    for btn in RETRO_BUTTONS:
        key = imap.player1.get(btn)
        if key and key != RETROARCH_DEFAULTS.get(btn):
            lines.append(f'input_player1_{btn} = "{key}"')
    # Player 2 has no RetroArch keyboard default, so emit whatever is set.
    for btn in RETRO_BUTTONS:
        key = imap.player2.get(btn)
        if key:
            lines.append(f'input_player2_{btn} = "{key}"')
    if imap.trackball:
        # Point both players' mouse at device 0 so trackball cores see it.
        lines.append('input_player1_mouse_index = "0"')
        lines.append('input_player2_mouse_index = "0"')
    return "\n".join(lines) + "\n"


def to_toml(imap: EmulatorInputMap) -> str:
    """Render Arcadia's own source-of-truth file (config/emulator_input.toml)."""
    lines = ["# Arcadia emulator (RetroArch) input map.",
             "# button = RetroArch key name. Regenerate the overlay after editing.",
             "",
             f"trackball = {str(imap.trackball).lower()}",
             "", "[player1]"]
    for btn in RETRO_BUTTONS:
        lines.append(f'{btn} = "{imap.player1.get(btn, "")}"')
    if imap.player2:
        lines.append("")
        lines.append("[player2]")
        for btn in RETRO_BUTTONS:
            key = imap.player2.get(btn, "")
            if key:
                lines.append(f'{btn} = "{key}"')
    return "\n".join(lines) + "\n"


def write_overlay(imap: EmulatorInputMap, cfg_path: str | Path) -> None:
    """Write the RetroArch overlay cfg to ``cfg_path``."""
    Path(cfg_path).write_text(to_retroarch_cfg(imap))


@dataclass
class JoypadInputMap:
    """RetroArch button -> native joypad bind, for player 1 (and optionally 2).

    Used for a "joystick"-kind deck (a true HID joystick/gamepad), where
    RetroArch reads the physical device directly — a keyboard bind (as
    :class:`EmulatorInputMap` writes) can't represent that at all.

    Each bind is ``("btn", "<index>")`` (a joypad button), ``("btn",
    "h<hat>up"/"down"/"left"/"right")`` (a hat, bound in the *button* slot —
    RetroArch's own convention), or ``("axis", "+<n>"/"-<n>")`` (a signed
    analog axis). ``p1_joypad_index``/``p2_joypad_index`` pin which physical
    joypad (by RetroArch's own enumeration order) each player's binds use —
    required whenever more than one joypad is connected.

    This cfg syntax is corroborated by multiple independent community
    references (RetroPie forum configs, libretro's autoconfig guide) but not
    a single official docs page — if a bind doesn't take effect, check
    RetroArch's own Settings -> Input -> Port Controls menu to read back what
    it actually bound, which is the authoritative check.
    """

    player1: dict[str, tuple[str, str]] = field(default_factory=dict)
    player2: dict[str, tuple[str, str]] = field(default_factory=dict)
    p1_joypad_index: int | None = None
    p2_joypad_index: int | None = None


def to_retroarch_joypad_cfg(jmap: JoypadInputMap) -> str:
    """Render the joypad overlay RetroArch reads via ``--appendconfig``."""
    lines = ["# Arcadia emulator-input overlay: native joypad binds (joystick deck).",
             "# Generated — edit the joystick deck profile (F3) and re-apply."]
    for player, mapping, idx in (("player1", jmap.player1, jmap.p1_joypad_index),
                                 ("player2", jmap.player2, jmap.p2_joypad_index)):
        if idx is not None:
            lines.append(f'input_{player}_joypad_index = "{idx}"')
        for btn, (kind, spec) in mapping.items():
            suffix = "btn" if kind == "btn" else "axis"
            lines.append(f'input_{player}_{btn}_{suffix} = "{spec}"')
    return "\n".join(lines) + "\n"


def write_joypad_overlay(jmap: JoypadInputMap, cfg_path: str | Path) -> None:
    """Write the RetroArch joypad overlay cfg to ``cfg_path``."""
    Path(cfg_path).write_text(to_retroarch_joypad_cfg(jmap))


def save_source(imap: EmulatorInputMap, toml_path: str | Path) -> None:
    """Write Arcadia's emulator_input.toml source file."""
    Path(toml_path).write_text(to_toml(imap))
