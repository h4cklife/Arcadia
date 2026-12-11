"""Arcade-deck profiles (Phase 5).

An arcade deck like the **X-Arcade Tankstick** is a USB **keyboard + mouse** HID:
each joystick direction / button emits a fixed keystroke, and the trackball moves
the mouse. So nothing needs forwarding — the deck just types into whichever window
has focus (the Arcadia menu, or RetroArch).

A :class:`DeckProfile` records, for one physical deck:
  * every physical control and the pygame key *name* it emits (``""`` = the mouse
    for the trackball), so we can show the layout and **calibrate** it;
  * which control triggers each Arcadia **menu** action; and
  * which control maps to each RetroArch **player 1 / player 2** button, so we can
    write an emulator overlay that makes games playable on the deck.

Pure data + helpers — no pygame — so it is fully unit-testable.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .controls import Action
from .emulator_input import (
    RETRO_BUTTONS, EmulatorInputMap, JoypadInputMap, pygame_to_retroarch,
)


@dataclass
class DeckControl:
    """One physical control on the deck and the pygame key name it emits.

    A *keyboard*-kind deck (e.g. X-Arcade) is a real keyboard HID, so ``key``
    is the literal keystroke the control sends. A *joystick*-kind deck's
    control physically sends a raw joystick button/hat/axis report, never a
    keystroke — ``key`` there is only a **virtual convention name** Arcadia
    assigns so the rest of the app (menu dispatch, exit combo, calibration)
    can keep treating every deck the same way; nothing types it or reads it
    as a real key. ``source``/``joy_player``/``joy_code`` describe the real
    physical signal for a joystick control (ignored for a keyboard control).
    """

    id: str
    label: str
    key: str           # pygame key name, or "" for the trackball (mouse)
    group: str         # "p1" | "p2" | "system" | "trackball"
    source: str = "key"       # "key" | "button" | "hat" | "axis"
    joy_player: str = ""      # "p1" | "p2" (source != "key" only)
    joy_code: str = ""        # "button": "3"   "hat": "0:up"   "axis": "1:-"


@dataclass
class DeckProfile:
    name: str
    # "keyboard" (e.g. X-Arcade: a keyboard+mouse HID) or "joystick" (a true
    # HID joystick/gamepad, e.g. a DragonRise-style arcade encoder board).
    kind: str = "keyboard"
    controls: list[DeckControl] = field(default_factory=list)
    # action value -> list of control ids that trigger it in the menu
    menu_bindings: dict[str, list[str]] = field(default_factory=dict)
    # RetroArch button -> control id, per player
    retro_p1: dict[str, str] = field(default_factory=dict)
    retro_p2: dict[str, str] = field(default_factory=dict)
    uses_trackball: bool = False
    # Exit-game combo: hold these controls together for exit_hold seconds.
    exit_combo: list[str] = field(default_factory=lambda: ["p1_start", "p2_start"])
    exit_hold: float = 1.5
    exit_enabled: bool = True
    # Physical-device pinning for a "joystick" deck: {"p1": phys, "p2": phys}.
    # "phys" is the stable evdev topology string (see hw/joystick_device.py) —
    # the only way to tell apart two identical joystick boards by USB port.
    joy_pins: dict[str, str] = field(default_factory=dict)

    def exit_keys(self) -> set[str]:
        """Key names of the exit combo (empty if any control has no key)."""
        keys = {self.key_of(c) for c in self.exit_combo}
        return set() if "" in keys or not keys else keys

    def exit_label(self) -> str:
        names = [self.control(c).label if self.control(c) else c for c in self.exit_combo]
        return " + ".join(names)

    # -- lookups ----------------------------------------------------------
    def control(self, cid: str) -> DeckControl | None:
        for c in self.controls:
            if c.id == cid:
                return c
        return None

    def key_of(self, cid: str) -> str:
        c = self.control(cid)
        return c.key if c else ""

    def control_for_key(self, key: str) -> DeckControl | None:
        key = key.lower()
        for c in self.controls:
            if c.key and c.key == key:
                return c
        return None

    def set_key(self, cid: str, key: str) -> bool:
        """Calibration: record the key a physical control actually emits."""
        c = self.control(cid)
        if c is None:
            return False
        c.key = key.lower().strip()
        return True

    def control_for_joy(self, player: str, source: str, code: str) -> DeckControl | None:
        """The control a raw joystick signal maps to (joystick decks only)."""
        for c in self.controls:
            if c.source == source and c.joy_player == player and c.joy_code == code:
                return c
        return None

    def set_joy(self, cid: str, player: str, source: str, code: str) -> bool:
        """Calibration: record the raw joystick signal a control actually sends."""
        c = self.control(cid)
        if c is None:
            return False
        c.source, c.joy_player, c.joy_code = source, player, code
        return True

    # -- derived maps -----------------------------------------------------
    def menu_keymap(self) -> dict[str, Action]:
        """Emitted pygame key name -> Arcadia menu :class:`Action`."""
        out: dict[str, Action] = {}
        for action_value, cids in self.menu_bindings.items():
            try:
                action = Action(action_value)
            except ValueError:
                continue
            for cid in cids:
                key = self.key_of(cid)
                if key:
                    out[key] = action
        return out

    def action_for_key(self, key: str) -> Action | None:
        return self.menu_keymap().get(key.lower())

    def emulator_input(self, p1_joypad_index: int | None = None,
                       p2_joypad_index: int | None = None
                       ) -> EmulatorInputMap | JoypadInputMap:
        """Build the RetroArch overlay map (P1 + P2) from the deck's controls.

        A keyboard deck (e.g. X-Arcade) returns an :class:`EmulatorInputMap`
        (RetroArch *keyboard* binds) exactly as before. A joystick deck
        returns a :class:`JoypadInputMap` (RetroArch *native joypad* binds —
        RetroArch reads the real device directly, independent of Arcadia, so
        a keyboard bind can't represent it).
        """
        if self.kind == "joystick":
            def joy_side(mapping: dict[str, str]) -> dict[str, tuple[str, str]]:
                out: dict[str, tuple[str, str]] = {}
                for btn in RETRO_BUTTONS:
                    c = self.control(mapping.get(btn, ""))
                    if c is None or c.source == "key":
                        continue
                    if c.source == "button":
                        out[btn] = ("btn", c.joy_code)
                    elif c.source == "hat":
                        hat, direction = c.joy_code.split(":", 1)
                        out[btn] = ("btn", f"h{hat}{direction}")
                    elif c.source == "axis":
                        axis, sign = c.joy_code.split(":", 1)
                        out[btn] = ("axis", f"{sign}{axis}")
                return out
            return JoypadInputMap(player1=joy_side(self.retro_p1),
                                  player2=joy_side(self.retro_p2),
                                  p1_joypad_index=p1_joypad_index,
                                  p2_joypad_index=p2_joypad_index)

        def side(mapping: dict[str, str]) -> dict[str, str]:
            out: dict[str, str] = {}
            for btn in RETRO_BUTTONS:
                cid = mapping.get(btn)
                key = self.key_of(cid) if cid else ""
                if key:
                    out[btn] = pygame_to_retroarch(key)
            return out
        return EmulatorInputMap(player1=side(self.retro_p1),
                                player2=side(self.retro_p2),
                                trackball=self.uses_trackball)


# ---------------------------------------------------------------------------
# Built-in profiles
# ---------------------------------------------------------------------------
def _xarcade() -> DeckProfile:
    """X-Arcade Tankstick factory default keyboard map.

    From the documented default (Zoeblade Tankstick reference / Batocera wiki).
    Older/newer boards can differ — that is what calibration is for.
    """
    controls = [
        # Player 1 joystick + buttons
        DeckControl("p1_up", "P1 Up", "up", "p1"),
        DeckControl("p1_down", "P1 Down", "down", "p1"),
        DeckControl("p1_left", "P1 Left", "left", "p1"),
        DeckControl("p1_right", "P1 Right", "right", "p1"),
        DeckControl("p1_b1", "P1 Button 1", "left ctrl", "p1"),
        DeckControl("p1_b2", "P1 Button 2", "left alt", "p1"),
        DeckControl("p1_b3", "P1 Button 3", "space", "p1"),
        DeckControl("p1_b4", "P1 Button 4", "left shift", "p1"),
        DeckControl("p1_b5", "P1 Button 5", "z", "p1"),
        DeckControl("p1_b6", "P1 Button 6", "x", "p1"),
        DeckControl("p1_b7", "P1 Button 7", "c", "p1"),
        DeckControl("p1_b8", "P1 Button 8", "5", "p1"),
        DeckControl("p1_start", "P1 Start", "1", "p1"),
        # Player 2 joystick + buttons
        DeckControl("p2_up", "P2 Up", "r", "p2"),
        DeckControl("p2_down", "P2 Down", "f", "p2"),
        DeckControl("p2_left", "P2 Left", "d", "p2"),
        DeckControl("p2_right", "P2 Right", "g", "p2"),
        DeckControl("p2_b1", "P2 Button 1", "a", "p2"),
        DeckControl("p2_b2", "P2 Button 2", "s", "p2"),
        DeckControl("p2_b3", "P2 Button 3", "q", "p2"),
        DeckControl("p2_b4", "P2 Button 4", "w", "p2"),
        DeckControl("p2_b5", "P2 Button 5", "e", "p2"),
        DeckControl("p2_b6", "P2 Button 6", "[", "p2"),
        DeckControl("p2_b7", "P2 Button 7", "]", "p2"),
        DeckControl("p2_b8", "P2 Button 8", "6", "p2"),
        DeckControl("p2_start", "P2 Start", "2", "p2"),
        # System
        DeckControl("coin1", "Coin 1", "3", "system"),
        DeckControl("coin2", "Coin 2", "4", "system"),
        # Trackball (mouse)
        DeckControl("trackball", "Trackball", "", "trackball"),
    ]
    menu_bindings = {
        Action.UP.value: ["p1_up"],
        Action.DOWN.value: ["p1_down"],
        Action.LEFT.value: ["p1_left"],
        Action.RIGHT.value: ["p1_right"],
        Action.SELECT.value: ["p1_b1", "p1_start"],
        Action.BACK.value: ["p1_b2"],
        Action.INSERT_COIN.value: ["coin1", "coin2"],
        Action.FAVORITE.value: ["p1_b3"],
    }
    # RetroArch RetroPad face layout: B=bottom, A=right, Y=left, X=top.
    retro_p1 = {
        "up": "p1_up", "down": "p1_down", "left": "p1_left", "right": "p1_right",
        "b": "p1_b1", "a": "p1_b2", "y": "p1_b3", "x": "p1_b4",
        "l": "p1_b5", "r": "p1_b6", "start": "p1_start", "select": "coin1",
    }
    retro_p2 = {
        "up": "p2_up", "down": "p2_down", "left": "p2_left", "right": "p2_right",
        "b": "p2_b1", "a": "p2_b2", "y": "p2_b3", "x": "p2_b4",
        "l": "p2_b5", "r": "p2_b6", "start": "p2_start", "select": "coin2",
    }
    return DeckProfile("xarcade", controls=controls, menu_bindings=menu_bindings,
                       retro_p1=retro_p1, retro_p2=retro_p2, uses_trackball=True)


def _joystick() -> DeckProfile:
    """Generic USB joystick/gamepad profile: two independent physical HID
    joystick devices, one per player slot (unlike the X-Arcade's single
    keyboard HID split in software into P1/P2 halves). Button numbering below
    is a plausible generic ~12-button arcade-encoder layout (e.g. a
    DragonRise-style board, B1-B8 + Start + L2/R2) — calibrate against the
    real board/gamepad, same as `_xarcade()`'s own keys are a starting
    point, not a guarantee.
    """
    def side(player: str, keys: dict[str, str]) -> list[DeckControl]:
        p = player.upper()
        controls = [
            DeckControl(f"{player}_up", f"{p} Up", keys["up"], player,
                       "hat", player, "0:up"),
            DeckControl(f"{player}_down", f"{p} Down", keys["down"], player,
                       "hat", player, "0:down"),
            DeckControl(f"{player}_left", f"{p} Left", keys["left"], player,
                       "hat", player, "0:left"),
            DeckControl(f"{player}_right", f"{p} Right", keys["right"], player,
                       "hat", player, "0:right"),
        ]
        for i in range(1, 9):
            controls.append(DeckControl(f"{player}_b{i}", f"{p} Button {i}",
                                        keys[f"b{i}"], player, "button", player, str(i - 1)))
        controls.append(DeckControl(f"{player}_start", f"{p} Start", keys["start"],
                                    player, "button", player, "9"))
        # L2/R2: a second pair of buttons beyond the original 8+Start (e.g. side
        # buttons added later for pinball flippers) — indices 10/11 are a starting
        # guess, same spirit as every other button default here; calibrate in F3.
        controls.append(DeckControl(f"{player}_l2", f"{p} L2", keys["l2"],
                                    player, "button", player, "10"))
        controls.append(DeckControl(f"{player}_r2", f"{p} R2", keys["r2"],
                                    player, "button", player, "11"))
        # Coin: a DragonRise board's "SE" (select) port — raw button 8 on the
        # cabinet. Calibrate in F3 if a board numbers it differently.
        controls.append(DeckControl(f"{player}_coin", f"{p} Coin", keys["coin"],
                                    player, "button", player, "8"))
        return controls

    p1_keys = {"up": "up", "down": "down", "left": "left", "right": "right",
              "b1": "return", "b2": "escape", "b3": "space", "b4": "left shift",
              "b5": "z", "b6": "x", "b7": "c", "b8": "5", "start": "1",
              "l2": "v", "r2": "b", "coin": "3"}
    p2_keys = {"up": "r", "down": "f", "left": "d", "right": "g",
              "b1": "a", "b2": "s", "b3": "q", "b4": "w",
              "b5": "e", "b6": "[", "b7": "]", "b8": "6", "start": "2",
              "l2": "t", "r2": "y", "coin": "4"}
    controls = side("p1", p1_keys) + side("p2", p2_keys)
    menu_bindings = {
        Action.UP.value: ["p1_up"],
        Action.DOWN.value: ["p1_down"],
        Action.LEFT.value: ["p1_left"],
        Action.RIGHT.value: ["p1_right"],
        Action.SELECT.value: ["p1_b1", "p1_start"],
        Action.BACK.value: ["p1_b2"],
        Action.INSERT_COIN.value: ["p1_coin", "p2_coin", "p1_b8", "p2_b8"],
        Action.FAVORITE.value: ["p1_b3"],
    }
    retro_p1 = {
        "up": "p1_up", "down": "p1_down", "left": "p1_left", "right": "p1_right",
        "b": "p1_b1", "a": "p1_b2", "y": "p1_b3", "x": "p1_b4",
        "l": "p1_b5", "r": "p1_b6", "l2": "p1_l2", "r2": "p1_r2",
        "start": "p1_start", "select": "p1_b8",
    }
    retro_p2 = {
        "up": "p2_up", "down": "p2_down", "left": "p2_left", "right": "p2_right",
        "b": "p2_b1", "a": "p2_b2", "y": "p2_b3", "x": "p2_b4",
        "l": "p2_b5", "r": "p2_b6", "l2": "p2_l2", "r2": "p2_r2",
        "start": "p2_start", "select": "p2_b8",
    }
    return DeckProfile("joystick", kind="joystick", controls=controls,
                       menu_bindings=menu_bindings, retro_p1=retro_p1, retro_p2=retro_p2,
                       uses_trackball=False)


def _none() -> DeckProfile:
    """Empty profile: no deck configured, nothing changes."""
    return DeckProfile("none")


def builtin_profiles() -> dict[str, DeckProfile]:
    return {"xarcade": _xarcade(), "joystick": _joystick(), "none": _none()}


# ---------------------------------------------------------------------------
# Persistence (config/deck.toml)
# ---------------------------------------------------------------------------
def load_deck(path: str | Path | None) -> DeckProfile:
    """Load the configured deck profile.

    Starts from a built-in named by ``profile`` (default: none when the file is
    missing), then applies calibrated ``[keys]`` and ``[menu]`` overrides.
    """
    if not path or not Path(path).is_file():
        return _none()
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return _none()
    name = str(raw.get("profile", "none"))
    profile = builtin_profiles().get(name)
    if profile is None:
        profile = DeckProfile(name)
    if isinstance(raw.get("kind"), str) and raw["kind"] in ("keyboard", "joystick"):
        profile.kind = raw["kind"]
    for cid, key in raw.get("keys", {}).items():
        if isinstance(key, str):
            if not profile.set_key(cid, key):  # unknown control: add it
                profile.controls.append(DeckControl(cid, cid, key.lower(), "custom"))
    for cid, spec in raw.get("joy", {}).items():
        if not isinstance(spec, dict):
            continue
        player = str(spec.get("player", ""))
        source = str(spec.get("source", ""))
        code = str(spec.get("code", ""))
        if not profile.set_joy(cid, player, source, code):  # unknown control: add it
            profile.controls.append(DeckControl(cid, cid, "", "custom", source, player, code))
    jpins = raw.get("joystick", {})
    for slot in ("p1", "p2"):
        phys = jpins.get(f"{slot}_phys", "")
        if isinstance(phys, str) and phys:
            profile.joy_pins[slot] = phys
    menu = raw.get("menu", {})
    for action_value, cids in menu.items():
        if isinstance(cids, list):
            profile.menu_bindings[action_value] = [str(c) for c in cids]
        elif isinstance(cids, str):
            profile.menu_bindings[action_value] = [cids]
    ex = raw.get("exit", {})
    if isinstance(ex.get("combo"), list) and ex["combo"]:
        profile.exit_combo = [str(c) for c in ex["combo"]]
    try:
        profile.exit_hold = min(5.0, max(0.5, float(ex.get("hold", profile.exit_hold))))
    except (TypeError, ValueError):
        pass
    profile.exit_enabled = bool(ex.get("enabled", profile.exit_enabled))
    return profile


def save_deck(profile: DeckProfile, path: str | Path) -> None:
    """Persist the profile selection + calibrated keys + menu bindings."""
    lines = [
        "# Arcadia arcade-deck profile (Phase 5).",
        "# profile: a built-in ('xarcade', 'joystick' or 'none'). [keys] records",
        "# calibrated key names per control; [menu] maps a menu action to deck",
        "# control ids. A 'joystick' profile also has [joy] (the raw joystick",
        "# signal per control) and [joystick] (which physical board is P1/P2).",
        "",
        f'profile = "{profile.name}"',
        f'kind = "{profile.kind}"',
        "",
        "[keys]",
    ]
    for c in profile.controls:
        if c.group == "trackball":
            continue
        lines.append(f'{c.id} = "{c.key}"')
    if profile.kind == "joystick":
        lines.append("")
        lines.append("[joy]")
        for c in profile.controls:
            if c.source == "key":
                continue
            lines.append(f'{c.id} = {{ source = "{c.source}", player = "{c.joy_player}", '
                         f'code = "{c.joy_code}" }}')
        lines.append("")
        lines.append("[joystick]")
        lines.append(f'p1_phys = "{profile.joy_pins.get("p1", "")}"')
        lines.append(f'p2_phys = "{profile.joy_pins.get("p2", "")}"')
    lines.append("")
    lines.append("[menu]")
    for action_value, cids in profile.menu_bindings.items():
        rendered = ", ".join(f'"{c}"' for c in cids)
        lines.append(f"{action_value} = [{rendered}]")
    lines += ["", "# Exit a game from the deck: hold these controls together for `hold`",
              "# seconds (a quick press-together, e.g. 2-player starts, does nothing).",
              "[exit]",
              f"enabled = {'true' if profile.exit_enabled else 'false'}",
              "combo = [" + ", ".join(f'"{c}"' for c in profile.exit_combo) + "]",
              f"hold = {profile.exit_hold:g}"]
    Path(path).write_text("\n".join(lines) + "\n")
