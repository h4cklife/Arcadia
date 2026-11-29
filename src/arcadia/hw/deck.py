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
from .emulator_input import RETRO_BUTTONS, EmulatorInputMap, pygame_to_retroarch


@dataclass
class DeckControl:
    """One physical control on the deck and the pygame key name it emits."""

    id: str
    label: str
    key: str           # pygame key name, or "" for the trackball (mouse)
    group: str         # "p1" | "p2" | "system" | "trackball"


@dataclass
class DeckProfile:
    name: str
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

    def emulator_input(self) -> EmulatorInputMap:
        """Build the RetroArch overlay map (P1 + P2) from the deck's keys."""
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
    return DeckProfile("xarcade", controls, menu_bindings,
                       retro_p1, retro_p2, uses_trackball=True)


def _none() -> DeckProfile:
    """Empty profile: no deck configured, nothing changes."""
    return DeckProfile("none")


def builtin_profiles() -> dict[str, DeckProfile]:
    return {"xarcade": _xarcade(), "none": _none()}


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
    for cid, key in raw.get("keys", {}).items():
        if isinstance(key, str):
            if not profile.set_key(cid, key):  # unknown control: add it
                profile.controls.append(DeckControl(cid, cid, key.lower(), "custom"))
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
        "# profile: a built-in ('xarcade' or 'none'). [keys] records calibrated",
        "# key names per control; [menu] maps a menu action to deck control ids.",
        "",
        f'profile = "{profile.name}"',
        "",
        "[keys]",
    ]
    for c in profile.controls:
        if c.group == "trackball":
            continue
        lines.append(f'{c.id} = "{c.key}"')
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
