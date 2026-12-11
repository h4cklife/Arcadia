"""Per-game control layouts (e.g. pinball flippers on the deck's side buttons).

A *layout* says, per console, which inputs should also act as which game buttons
for certain games. Built-in: **Pinball** — the X-Arcade's two side **mouse-click**
buttons (left click / right click) become the flippers:

  * NES  — left click → D-pad Left, right click → A  (NES Pinball, Pinball Quest…)
  * SNES — left click → L,          right click → R

How it's applied (per launch, nothing global): a mouse source is added as the
button's *mouse binding* (``input_player1_left_mbtn = "1"``) in Arcadia's
per-launch session overlay. RetroArch keeps mouse and keyboard bindings
separately, so the stick, the A button, the coin buttons and Select all keep
working exactly as before. (Verified on RetroArch 1.22.2 with the x input
driver: mbtn "1" = left click, "2" = right click.)

Keyboard sources (deck control ids such as ``coin1``) are still supported: they
go through the RetroPad's spare L2/R2 plus a game-specific RetroArch remap
(``<remaps>/<core>/<rom>.rmp``) so nothing is replaced. Arcadia records every remap
it creates in ``config/.arcadia-remaps.json`` and only ever deletes those; an
existing remap of your own is never touched (direct binding is used instead).

Which games: every game in a layout's category (Pinball) automatically, overridable
per game in F5 (Auto / Standard / Pinball) — stored in ``config/game_layouts.toml``.
Turn the whole feature off with ``enabled = false`` in ``config/control_layouts.toml``
(Arcadia then removes its remap files on the next launch of each game, or all at
once via :meth:`LayoutManager.remove_all_remaps`).
"""

from __future__ import annotations

import json
import logging
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("arcadia.layouts")

# libretro RETRO_DEVICE_ID_JOYPAD_* ids (what a remap file assigns).
RETRO_IDS = {"b": 0, "y": 1, "select": 2, "start": 3, "up": 4, "down": 5, "left": 6,
             "right": 7, "a": 8, "x": 9, "l": 10, "r": 11, "l2": 12, "r2": 13,
             "l3": 14, "r3": 15}
CARRIERS = ("l2", "r2")          # spare RetroPad buttons that carry keyboard sources
# Mouse-button sources -> RetroArch mbtn numbers (verified: 1 = left, 2 = right).
MOUSE_BUTTONS = {"mouse_left": "1", "mouse_right": "2", "mouse_middle": "3"}
MARKER = "# Written by Arcadia (control layout); removed when the layout is turned off."

# joy_flippers (joystick-kind decks): one shared virtual key per *target*,
# injected via hw/key_bridge.py whenever any control bridged to it fires.
# Reused across consoles (only one game's overlay is ever active at a time),
# so NES's left/a and SNES's l/r safely share the same two keys.
# Must be keys RetroArch acts on and that nothing else binds: RetroArch 1.22's
# X input driver silently ignores F13/F14 (verified on the cabinet, even via
# xdotool), while insert/home work and are unbound by default.
BRIDGE_KEYS: dict[str, str] = {"left": "insert", "a": "home", "l": "insert", "r": "home"}

# Visual Pinball X (a standalone program, not RetroArch): `joy_keys` maps a deck
# control straight to the keyboard key VPX already listens for by default, typed
# through the same uinput key bridge. (action id, label, VPX default key).
VPX_ACTIONS: list[tuple[str, str, str]] = [
    ("left_flipper", "Left flipper", "left shift"),
    ("right_flipper", "Right flipper", "right shift"),
    ("launch", "Launch ball", "return"),
    ("fire", "Fire / lockbar", "left alt"),
    ("left_magna", "Left magna save", "left ctrl"),
    ("right_magna", "Right magna save", "right ctrl"),
    ("start", "Start game", "1"),
    ("coin", "Add credit", "5"),
    ("left_nudge", "Nudge left", "z"),
    ("right_nudge", "Nudge right", "/"),
    ("center_nudge", "Nudge forward", "space"),
]
VPX_KEYS = {key for _, _, key in VPX_ACTIONS}

DEFAULT_LAYOUTS = {
    "pinball": {
        "name": "Pinball flippers",
        "categories": ["Pinball"],
        "message": "Pinball controls: side click buttons = flippers",
        "console": {
            # joy_flippers keys are deck control ids (not RetroPad slot names) —
            # multiple controls, even from different players, can target the
            # same action (P1's board = left flipper, P2's board = right).
            "nes": {"flippers": {"mouse_left": "left", "mouse_right": "a"},
                    "joy_flippers": {"p1_l2": "left", "p1_r2": "left",
                                     "p2_l2": "a", "p2_r2": "a"}},
            "snes": {"flippers": {"mouse_left": "l", "mouse_right": "r"},
                     "joy_flippers": {"p1_l2": "l", "p1_r2": "l",
                                      "p2_l2": "r", "p2_r2": "r"}},
            # Visual Pinball: deck control -> VPX key (changeable in F3).
            "vpx": {"joy_keys": {"p1_l2": "left shift", "p2_l2": "right shift",
                                 "p1_b1": "return", "p2_b1": "return",
                                 "p1_b2": "left alt", "p2_b2": "left alt",
                                 "p1_b3": "left ctrl", "p2_b3": "right ctrl",
                                 "p1_start": "1", "p2_start": "1",
                                 "p1_coin": "5", "p2_coin": "5",
                                 # bump the table: P1 R2 / P1 stick left = left,
                                 # P2 R2 / P2 stick right = right, either stick up = forward
                                 "p1_r2": "z", "p1_left": "z", "p2_r2": "/", "p2_right": "/",
                                 "p1_up": "space", "p2_up": "space"}},
        },
    },
    # PC Games: B7/B8 switch weapons (the engines use RetroPad L2/R2, which no deck
    # button sent) and B4 fires in both games. PrBoom already fires on X (= B4);
    # ECWolf fires on A (= B2), so for ECWolf B4 and B2 trade places (B2 = run).
    "pc": {
        "name": "PC Games (B4 fire, B7/B8 weapons)",
        "auto_consoles": ["pc"],
        "direct": True,
        "message": "B4 = fire   B7 / B8 = previous / next weapon",
        "console": {
            "pc:prboom": {"binds": {"p1_b7": "l2", "p1_b8": "r2"}},
            "pc:ecwolf": {"binds": {"p1_b4": "a", "p1_b2": "x",
                                    "p1_b7": "l2", "p1_b8": "r2"}},
            # Quake: TyrQuake fires on Y (= B3) and has no previous-weapon button;
            # B4 and B3 trade places, B8 = next weapon (its A), B1 jumps.
            "pc:tyrquake": {"binds": {"p1_b4": "y", "p1_b3": "x", "p1_b8": "a"}},
        },
    },
}


@dataclass
class Layout:
    key: str
    name: str
    categories: list[str] = field(default_factory=list)
    message: str = ""
    consoles: dict[str, dict] = field(default_factory=dict)
    auto_consoles: list[str] = field(default_factory=list)  # every game on these
    direct: bool = False          # bind deck keys straight to the targets (no remap)

    def for_console(self, console: str, core: str | None = None) -> dict | None:
        """Bindings for a console — ``"<console>:<core>"`` entries (one engine of
        a mixed console such as PC) win over the plain console entry."""
        spec = (self.consoles.get(f"{console}:{core}") if core else None) \
            or self.consoles.get(console)
        return spec if spec and (spec.get("flippers") or spec.get("joy_flippers")
                                 or spec.get("joy_keys")) else None


def _layouts_from_raw(raw: dict) -> dict[str, Layout]:
    out = {}
    for key, spec in raw.items():
        if not isinstance(spec, dict):
            continue
        consoles = {}
        for console, c in (spec.get("console") or {}).items():
            raw_binds = {**(c.get("flippers") or {}), **(c.get("binds") or {})}
            flips = {str(k): str(v).lower() for k, v in raw_binds.items()
                     if str(v).lower() in RETRO_IDS}
            joy_flips = {str(k): str(v).lower() for k, v in (c.get("joy_flippers") or {}).items()
                        if str(v).lower() in RETRO_IDS}
            moves = {str(k): str(v) for k, v in (c.get("move") or {}).items()}
            joy_keys = {str(k): str(v).lower() for k, v in (c.get("joy_keys") or {}).items()
                        if str(v).strip()}
            if flips or joy_flips or joy_keys:
                consoles[console] = {"flippers": flips, "joy_flippers": joy_flips,
                                     "move": moves, "joy_keys": joy_keys}
        out[key] = Layout(key, str(spec.get("name", key)),
                          [str(c) for c in spec.get("categories", [])],
                          str(spec.get("message", "")), consoles,
                          [str(c) for c in spec.get("auto_consoles", [])],
                          bool(spec.get("direct", False)))
    return out


def load_layouts(path: str | Path) -> tuple[bool, dict[str, Layout]]:
    """(enabled, layouts) from control_layouts.toml; built-ins if it's missing."""
    p = Path(path)
    if not p.is_file():
        return True, _layouts_from_raw(DEFAULT_LAYOUTS)
    try:
        with open(p, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        log.warning("control_layouts.toml unreadable (%s) — using built-ins", exc)
        return True, _layouts_from_raw(DEFAULT_LAYOUTS)
    layouts = _layouts_from_raw(raw.get("layout", {})) or _layouts_from_raw(DEFAULT_LAYOUTS)
    return bool(raw.get("enabled", True)), layouts


def bridge_key_names(layouts: dict[str, Layout]) -> list[str]:
    """Every key the uinput bridge may need to type (its key set is fixed when
    the virtual keyboard is created): the RetroArch flipper keys, VPX's keys
    and any key a layout's ``joy_keys`` names."""
    names = set(BRIDGE_KEYS.values()) | VPX_KEYS
    for lay in layouts.values():
        for spec in lay.consoles.values():
            names.update(spec.get("joy_keys", {}).values())
    return sorted(names)


class VpxButtons:
    """F3 deck screen: which deck controls press which Visual Pinball action.

    Edits the live ``joy_keys`` of the pinball layout's ``vpx`` entry (so the
    next launch uses them) and saves them to their own small file
    (``config/vpinball_buttons.toml``), which overrides the shipped defaults
    in control_layouts.toml — that file is never rewritten.
    """

    def __init__(self, path: str | Path, joy_keys: dict[str, str],
                 defaults: dict[str, str] | None = None):
        self.path = Path(path)
        self.joy_keys = joy_keys                      # shared, live
        self.defaults = dict(defaults if defaults is not None else joy_keys)

    @classmethod
    def attach(cls, path: str | Path, layouts: dict[str, Layout],
               layout_key: str = "pinball") -> "VpxButtons":
        """Load the saved choice (if any) into ``layouts`` and return the editor."""
        lay = layouts.get(layout_key)
        if lay is None:
            lay = layouts[layout_key] = Layout(layout_key, "Pinball flippers", ["Pinball"])
        spec = lay.consoles.setdefault(
            "vpx", {"flippers": {}, "joy_flippers": {}, "move": {}, "joy_keys": {}})
        joy_keys = spec.setdefault("joy_keys", {})
        if not joy_keys:
            joy_keys.update(DEFAULT_LAYOUTS["pinball"]["console"]["vpx"]["joy_keys"])
        editor = cls(path, joy_keys)
        saved = cls._read(Path(path))
        if saved is not None:
            joy_keys.clear()
            joy_keys.update(saved)
        return editor

    @staticmethod
    def _read(path: Path) -> dict[str, str] | None:
        try:
            with open(path, "rb") as fh:
                raw = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError):
            return None
        keys = raw.get("joy_keys")
        if not isinstance(keys, dict):
            return None
        return {str(c): str(k).lower() for c, k in keys.items() if str(k).lower() in VPX_KEYS}

    def controls_for(self, action: str) -> list[str]:
        key = self._key(action)
        return sorted(c for c, k in self.joy_keys.items() if k == key)

    def toggle(self, action: str, cid: str) -> bool:
        """Give ``cid`` to ``action`` (moving it from any other action), or take
        it away if it already has it. Saves. Returns True if now assigned."""
        key = self._key(action)
        if self.joy_keys.get(cid) == key:
            del self.joy_keys[cid]
            assigned = False
        else:
            self.joy_keys[cid] = key
            assigned = True
        self.save()
        return assigned

    def reset(self, action: str) -> None:
        """Back to the shipped buttons for one action."""
        key = self._key(action)
        for cid in [c for c, k in self.joy_keys.items() if k == key]:
            del self.joy_keys[cid]
        for cid, k in self.defaults.items():
            if k == key:
                self.joy_keys[cid] = key
        self.save()

    def save(self) -> None:
        lines = ["# Visual Pinball buttons (F3 deck screen): deck control -> VPX key.",
                 "# Delete this file to go back to config/control_layouts.toml.",
                 "", "[joy_keys]"]
        lines += [f"{json.dumps(c)} = {json.dumps(k)}" for c, k in sorted(self.joy_keys.items())]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("\n".join(lines) + "\n")

    @staticmethod
    def _key(action: str) -> str:
        for aid, _, key in VPX_ACTIONS:
            if aid == action:
                return key
        raise KeyError(action)


# -- per-game choices ----------------------------------------------------------------
class GameLayouts:
    """F5 overrides: ``auto`` (default, by category), ``standard`` or a layout key."""

    def __init__(self, path: str | Path, choices: dict[str, str] | None = None):
        self.path = Path(path)
        self.choices = dict(choices or {})

    def get(self, item_id: str) -> str:
        return self.choices.get(item_id, "auto")

    def set(self, item_id: str, choice: str) -> None:
        if choice == "auto":
            self.choices.pop(item_id, None)
        else:
            self.choices[item_id] = choice
        lines = ["# Arcadia per-game control layout choices (F5 game options).",
                 "# auto = by category (default), standard = deck as usual, or a layout.", ""]
        for k in sorted(self.choices):
            lines.append(f"{json.dumps(k)} = {json.dumps(self.choices[k])}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("\n".join(lines) + "\n")

    @classmethod
    def load(cls, path: str | Path) -> "GameLayouts":
        p = Path(path)
        try:
            with open(p, "rb") as fh:
                raw = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError):
            raw = {}
        return cls(p, {str(k): str(v) for k, v in raw.items() if isinstance(v, str)})


# -- plan + apply ----------------------------------------------------------------------
@dataclass
class LayoutPlan:
    layout: Layout
    overlay: list[str]            # lines for the per-launch session overlay
    remap: dict[str, int]         # carrier -> retro id (empty = direct binding)
    message: str
    bridge: dict[str, str] = field(default_factory=dict)  # control id -> bridged key name


def _ra(key: str) -> str:
    from ..hw.emulator_input import pygame_to_retroarch
    return pygame_to_retroarch(key)


def build_plan(layout: Layout, console: str, deck, use_remap: bool = True,
               core: str | None = None) -> LayoutPlan | None:
    """Overlay lines (+ remap) for a layout on a console, using the deck's keys."""
    spec = layout.for_console(console, core)
    if spec is None or deck is None:
        return None
    if getattr(deck, "kind", "keyboard") == "joystick":
        # Two independent physical joysticks (P1's board, P2's board) can't be
        # combined into one player's native joypad bind — RetroArch assigns
        # exactly one physical pad per player slot. Instead, every control
        # bridged to a given target injects the SAME virtual key (see
        # hw/key_bridge.py), added as an extra keyboard bind alongside the
        # stick's own native binding — RetroArch ORs keyboard + joypad binds
        # for one RetroPad button, so nothing existing is replaced.
        if spec.get("joy_keys"):
            # A standalone program (Visual Pinball): no RetroArch overlay, the
            # bridge types the program's own keys directly.
            return LayoutPlan(layout, [], {}, layout.message,
                              bridge=dict(spec["joy_keys"]))
        lines, bridge, seen = [], {}, set()
        for cid, target in spec.get("joy_flippers", {}).items():
            key = BRIDGE_KEYS.get(target)
            if key is None:
                continue
            if target not in seen:
                lines.append(f'input_player1_{target} = "{key}"')
                seen.add(target)
            bridge[cid] = key
        if not lines:
            return None
        return LayoutPlan(layout, lines, {}, layout.message, bridge=bridge)
    if layout.direct:
        use_remap = False
    lines: list[str] = []
    remap: dict[str, int] = {}
    carriers = iter(CARRIERS)
    for cid, target in spec["flippers"].items():
        if cid in MOUSE_BUTTONS:     # extra mouse binding: replaces nothing
            lines.append(f'input_player1_{target}_mbtn = "{MOUSE_BUTTONS[cid]}"')
            continue
        key = deck.key_of(cid)
        if not key:
            continue
        if use_remap:
            carrier = next(carriers, None)    # only remaps need a spare button
            if carrier is None:
                continue
            lines.append(f'input_player1_{carrier} = "{_ra(key)}"')
            remap[carrier] = RETRO_IDS[target]
        else:
            lines.append(f'input_player1_{target} = "{_ra(key)}"')
    if not lines:
        return None
    for bind, cid in spec.get("move", {}).items():   # e.g. p1_select -> p1_b7
        player, _, button = bind.partition("_")
        key = deck.key_of(cid)
        if player in ("p1", "p2") and button and key:
            lines.append(f'input_player{player[1]}_{button} = "{_ra(key)}"')
    return LayoutPlan(layout, lines, remap, layout.message)


class LayoutManager:
    """Decides the layout for a game and owns Arcadia's remap files."""

    def __init__(self, layouts: dict[str, Layout], enabled: bool, game_choices: GameLayouts,
                 remaps_root: Path | None, core_name, manifest: str | Path,
                 core_id=None):
        self.layouts = layouts
        self.enabled = enabled
        self.choices = game_choices
        self.remaps_root = Path(remaps_root).expanduser() if remaps_root else None
        self._core_name = core_name          # console -> RetroArch core folder name
        self.manifest = Path(manifest)
        self._core_id = core_id              # (console, target) -> core id, e.g. "ecwolf"

    def core_of(self, item) -> str | None:
        if self._core_id is None:
            return None
        from .saves import lookup_core
        return lookup_core(self._core_id, item.console, item.target) or None

    # -- which layout ------------------------------------------------------------------
    def auto_layout(self, category: str, console: str | None = None) -> Layout | None:
        """By category first (e.g. Pinball), then by console (e.g. every PC game)."""
        for lay in self.layouts.values():
            if category in lay.categories:
                return lay
        if console:
            for lay in self.layouts.values():
                if console in lay.auto_consoles:
                    return lay
        return None

    def layout_for(self, item, category: str) -> tuple[Layout | None, str]:
        """(layout or None, reason)."""
        if not self.enabled:
            return None, "control layouts disabled"
        choice = self.choices.get(item.id)
        if choice == "standard":
            return None, "set to Standard"
        if choice != "auto":
            lay = self.layouts.get(choice)
            return (lay, "chosen in F5") if lay else (None, f"unknown layout {choice!r}")
        lay = self.auto_layout(category, item.console)
        if lay is None:
            return None, ""
        how = (f"{category} category" if category in lay.categories
               else f"{item.console} console")
        return lay, f"auto — {how}"

    # -- remap files ---------------------------------------------------------------------
    def _owned(self) -> set[str]:
        try:
            return set(json.loads(self.manifest.read_text()))
        except (OSError, ValueError):
            return set()

    def _save_owned(self, owned: set[str]) -> None:
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        self.manifest.write_text(json.dumps(sorted(owned), indent=1))

    def remap_path(self, item) -> Path | None:
        from .saves import lookup_core
        core = lookup_core(self._core_name, item.console, item.target)
        if not core or self.remaps_root is None:
            return None
        return self.remaps_root / core / f"{Path(item.target).stem}.rmp"

    def _may_write(self, path: Path) -> bool:
        """Only files that don't exist yet, or that Arcadia created itself."""
        return not path.exists() or str(path) in self._owned()

    def _write_remap(self, path: Path, remap: dict[str, int]) -> bool:
        owned = self._owned()
        if not self._may_write(path):
            return False
        lines = [MARKER, 'input_remap_port_p1 = "0"']
        lines += [f'input_player1_btn_{carrier} = "{rid}"' for carrier, rid in remap.items()]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n")
        owned.add(str(path))
        self._save_owned(owned)
        return True

    def remove_remap(self, item) -> bool:
        path = self.remap_path(item)
        owned = self._owned()
        if path is None or str(path) not in owned:
            return False
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        owned.discard(str(path))
        self._save_owned(owned)
        log.info("removed control-layout remap %s", path)
        return True

    def remove_all_remaps(self) -> int:
        owned = self._owned()
        for p in owned:
            try:
                Path(p).unlink()
            except FileNotFoundError:
                pass
        self._save_owned(set())
        return len(owned)

    # -- the per-launch hook ---------------------------------------------------------
    def prepare(self, item, category: str, deck) -> tuple[list[str], str | None, dict[str, str]]:
        """Called before each ROM launch: returns (session-overlay lines, OSD
        message, control-id -> bridged-key map for a joystick deck) and keeps
        this game's remap file in sync (written or removed)."""
        layout, why = self.layout_for(item, category)
        if layout is None:
            self.remove_remap(item)          # e.g. switched back to Standard
            return [], None, {}
        path = self.remap_path(item)
        core = self.core_of(item)
        spec = layout.for_console(item.console, core) or {}
        is_joystick = deck is not None and getattr(deck, "kind", "keyboard") == "joystick"
        if is_joystick:
            # The key-bridge mechanism (see hw/key_bridge.py) never needs a
            # RetroArch remap file — it just adds extra keyboard binds.
            needs_remap = False
        else:
            needs_remap = not layout.direct and any(
                src not in MOUSE_BUTTONS for src in spec.get("flippers", {}))
        use_remap = needs_remap and path is not None and self._may_write(path)
        if needs_remap and path is not None and not use_remap:
            log.warning("own remap file exists for %s (%s) — leaving it alone and "
                        "binding the flipper buttons directly", item.title, path)
        plan = build_plan(layout, item.console, deck, use_remap=use_remap, core=core)
        if plan is None:
            self.remove_remap(item)
            return [], None, {}
        if use_remap and plan.remap:
            self._write_remap(path, plan.remap)
        else:
            self.remove_remap(item)          # mouse-only / bridged layouts need no remap file
        log.info("control layout for %s: %s (%s; %s)", item.title, layout.name, why,
                 "remap" if (use_remap and plan.remap) else "direct binding")
        return plan.overlay, plan.message, plan.bridge
