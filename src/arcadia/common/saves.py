"""Save system: per-game save modes, slot files, and the per-launch RetroArch overlay.

Pure Python (no pygame) so it is unit-testable. How it works with RetroArch:

* Arcadia launches every ROM itself, so it knows the exact ROM, console and core.
  RetroArch keeps that game's save states at
  ``<savestate_directory>/<core name>/<rom stem>.state[N]`` (core name from the
  core's ``.info`` file, e.g. "Nestopia"), plus a screenshot ``….png`` next to each.
* Before a launch Arcadia writes ``retroarch-saves.cfg`` (applied with
  ``--appendconfig``): auto-save ON (RetroArch writes ``<stem>.state.auto`` when the
  player quits), auto-load/auto-index OFF (Arcadia decides what loads). To resume,
  it passes ``--entryslot N``.
* After RetroArch exits, :meth:`SaveStore.finish` files the fresh ``.state.auto``
  into a slot according to the game's mode, and records a small JSON sidecar
  (saved-at, cumulative play time, initials) used by the picker.

Modes (per console default, overridable per game):
  * ``off``    — nothing saved or loaded (RetroArch auto-save forced off).
  * ``single`` — Rule A: one save per game (slot 0, ``<stem>.state``), overwritten
                 each time. Ideal for high-score games (one score table).
  * ``multi``  — Rule B: a new slot (1, 2, 3 …) each time, keeping the newest N.
"""

from __future__ import annotations

import inspect
import json
import os
import re
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

MODES = ("off", "single", "multi")
MODE_LABELS = {"off": "Off", "single": "Single save", "multi": "Multiple saves"}
DEFAULT_MODE = "single"
DEFAULT_KEEP = 5
MAX_KEEP = 50
# Arcade: MAME keeps high scores itself, and a save state would also capture the
# game's in-game credit counter (free play on reload) — so states default off.
CONSOLE_DEFAULT_MODES = {"arcade": "off"}

# Fallback core-name map, used only when a core's .info file can't be found.
CORE_NAMES = {
    "nestopia": "Nestopia",
    "snes9x": "Snes9x",
    "mupen64plus_next": "Mupen64Plus-Next",
    "stella": "Stella",
    "mame2003_plus": "MAME 2003-Plus",
    "genesis_plus_gx": "Genesis Plus GX",
    "pcsx_rearmed": "PCSX-ReARMed",
    "fceumm": "FCEUmm",
}

_SLOT_RE = re.compile(r"\.state(\d*)$")
_CFG_RE = re.compile(r'^\s*([A-Za-z0-9_]+)\s*=\s*"([^"]*)"\s*$')


# -- policy / settings ------------------------------------------------------
@dataclass(frozen=True)
class Policy:
    mode: str = DEFAULT_MODE
    keep: int = DEFAULT_KEEP
    initials: bool = False

    @property
    def enabled(self) -> bool:
        return self.mode != "off"


def _clean_mode(value, fallback: str) -> str:
    return value if value in MODES else fallback


def _clean_keep(value, fallback: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(1, min(MAX_KEEP, n))


def _q(text: str) -> str:
    """A TOML basic string (JSON escaping is valid TOML for these values)."""
    return json.dumps(str(text), ensure_ascii=False)


@dataclass
class SaveSettings:
    """Console defaults + per-game overrides, stored in ``config/saves.toml``."""

    path: Path | None = None
    consoles: dict[str, dict] = field(default_factory=dict)
    games: dict[str, dict] = field(default_factory=dict)

    # -- resolution ---------------------------------------------------------
    def console_policy(self, console: str) -> Policy:
        raw = self.consoles.get(console, {})
        mode = _clean_mode(raw.get("mode"),
                           CONSOLE_DEFAULT_MODES.get(console, DEFAULT_MODE))
        return Policy(mode, _clean_keep(raw.get("keep"), DEFAULT_KEEP),
                      bool(raw.get("initials", False)))

    def policy_for(self, item_id: str, console: str) -> Policy:
        base = self.console_policy(console)
        raw = self.games.get(item_id, {})
        return Policy(
            _clean_mode(raw.get("mode"), base.mode),
            _clean_keep(raw.get("keep"), base.keep),
            bool(raw["initials"]) if "initials" in raw else base.initials,
        )

    def game_override(self, item_id: str) -> dict:
        return dict(self.games.get(item_id, {}))

    # -- edits --------------------------------------------------------------
    def set_console(self, console: str, **values) -> None:
        entry = self.consoles.setdefault(console, {})
        entry.update({k: v for k, v in values.items() if v is not None})

    def set_game(self, item_id: str, **values) -> None:
        """Set per-game overrides; a value of ``"default"`` removes that override."""
        entry = self.games.setdefault(item_id, {})
        for key, value in values.items():
            if value == "default":
                entry.pop(key, None)
            elif value is not None:
                entry[key] = value
        if not entry:
            self.games.pop(item_id, None)

    # -- persistence --------------------------------------------------------
    def save(self, path: str | Path | None = None) -> None:
        target = Path(path or self.path)
        lines = [
            "# Arcadia save settings (written by Arcadia: F4 Config / F5 game options).",
            "# mode: off | single (one save, overwritten) | multi (new save each time,",
            "# keep the newest `keep`).  initials: ask for 3 letters when saving.",
            "",
        ]
        for console in sorted(self.consoles):
            lines.append(f"[console.{console}]")
            lines += _toml_body(self.consoles[console])
            lines.append("")
        for item_id in sorted(self.games):
            lines.append(f"[game.{_q(item_id)}]")
            lines += _toml_body(self.games[item_id])
            lines.append("")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines))


def _toml_body(values: dict) -> list[str]:
    out = []
    for key in ("mode", "keep", "initials"):
        if key not in values:
            continue
        v = values[key]
        if isinstance(v, bool):
            out.append(f"{key} = {'true' if v else 'false'}")
        elif isinstance(v, int):
            out.append(f"{key} = {v}")
        else:
            out.append(f"{key} = {_q(v)}")
    return out


def load_settings(path: str | Path) -> SaveSettings:
    p = Path(path)
    settings = SaveSettings(path=p)
    if not p.is_file():
        return settings
    try:
        with open(p, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return settings
    settings.consoles = {k: dict(v) for k, v in raw.get("console", {}).items()
                         if isinstance(v, dict)}
    settings.games = {k: dict(v) for k, v in raw.get("game", {}).items()
                      if isinstance(v, dict)}
    return settings


# -- RetroArch locations ----------------------------------------------------
def read_retroarch_cfg(path: str | Path) -> dict[str, str]:
    p = Path(path).expanduser()
    out: dict[str, str] = {}
    try:
        for line in p.read_text(errors="ignore").splitlines():
            m = _CFG_RE.match(line)
            if m:
                out[m.group(1)] = m.group(2)
    except OSError:
        pass
    return out


def _cfg_dir(value: str | None, fallback: Path) -> Path:
    if not value or value == "default":
        return fallback
    return Path(value).expanduser()


def core_display_name(core: str, info_dirs: list[Path]) -> str:
    """RetroArch's per-core folder name ("Nestopia") from the core's .info file."""
    for d in info_dirs:
        info = Path(d).expanduser() / f"{core}_libretro.info"
        try:
            for line in info.read_text(errors="ignore").splitlines():
                m = _CFG_RE.match(line)
                if m and m.group(1) == "corename":
                    return m.group(2)
        except OSError:
            continue
    return CORE_NAMES.get(core, core)


@dataclass
class RetroArchPaths:
    states_root: Path
    saves_root: Path
    sort_states: bool = True
    sort_saves: bool = True
    info_dirs: list[Path] = field(default_factory=list)

    @classmethod
    def from_cfg(cls, cfg_path: str | Path) -> "RetroArchPaths":
        cfg = read_retroarch_cfg(cfg_path)
        base = Path(cfg_path).expanduser().parent
        info_dirs = [_cfg_dir(cfg.get("libretro_info_path"),
                              Path("/usr/share/libretro/info")),
                     base / "info", base / "cores", Path("/usr/share/libretro/info")]
        return cls(
            states_root=_cfg_dir(cfg.get("savestate_directory"), base / "states"),
            saves_root=_cfg_dir(cfg.get("savefile_directory"), base / "saves"),
            sort_states=cfg.get("sort_savestates_enable", "true") == "true",
            sort_saves=cfg.get("sort_savefiles_enable", "true") == "true",
            info_dirs=info_dirs,
        )


# -- slots --------------------------------------------------------------------
@dataclass
class SaveSlot:
    slot: int
    path: Path
    saved_at: float
    playtime: int = 0          # seconds, cumulative along this save's history
    initials: str = ""

    @property
    def thumb(self) -> Path | None:
        png = Path(str(self.path) + ".png")
        return png if png.is_file() else None

    @property
    def meta_path(self) -> Path:
        return Path(str(self.path) + ".arcadia.json")


@dataclass
class OtherSave:
    """A non-slot save file (battery save, MAME high scores)."""
    label: str
    path: Path


def slot_filename(stem: str, slot: int) -> str:
    return f"{stem}.state" if slot == 0 else f"{stem}.state{slot}"


def format_playtime(seconds: int) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    return f"{h}h {rem // 60:02d}m" if h else f"{rem // 60}m {rem % 60:02d}s"


def format_age(saved_at: float, now: float | None = None) -> str:
    now = time.time() if now is None else now
    delta = max(0, now - saved_at)
    if delta < 120:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400 * 2:
        return f"{int(delta // 3600)} h ago" if delta < 86400 else "yesterday"
    return f"{int(delta // 86400)} days ago"


def _takes_target(fn) -> bool:
    """True when a core lookup accepts (console, target) — consoles such as PC
    mix engines, so the core depends on the game file."""
    try:
        return len(inspect.signature(fn).parameters) >= 2
    except (TypeError, ValueError):
        return False


def lookup_core(fn, console: str, target: str | None = None):
    """Call a ``console -> x`` or ``(console, target) -> x`` lookup."""
    if target is not None and _takes_target(fn):
        return fn(console, target)
    return fn(console)


def core_dir(root: Path, name: str) -> Path:
    """``root/name``, matching case-insensitively when only another case exists:
    a core's .info file and its runtime name can differ (ECWolf's info says
    "ECWolf", newer builds write to "ecwolf/"), and Linux paths are case-sensitive."""
    exact = root / name
    if exact.is_dir() or not root.is_dir():
        return exact
    low = name.lower()
    for child in root.iterdir():
        if child.name.lower() == low and child.is_dir():
            return child
    return exact


class SaveStore:
    """Find, file, prune and delete one game's save files."""

    def __init__(self, paths: RetroArchPaths, core_for_console):
        self.paths = paths
        # console key (+ optional game file) -> core id or ""
        self._core_for_console = core_for_console
        self._names: dict[str, str] = {}

    def _core_name(self, console: str, target: str | None = None) -> str | None:
        core = lookup_core(self._core_for_console, console, target)
        if not core:
            return None
        if core not in self._names:
            self._names[core] = core_display_name(core, self.paths.info_dirs)
        return self._names[core]

    def core_name(self, console: str, target: str | None = None) -> str | None:
        """RetroArch's folder name for this console's (or game's) core
        ("Nestopia", "PrBoom"), or None."""
        return self._core_name(console, target)

    def state_dir(self, console: str, target: str | None = None) -> Path | None:
        name = self._core_name(console, target)
        if name is None:
            return None
        root = self.paths.states_root
        return core_dir(root, name) if self.paths.sort_states else root

    @staticmethod
    def stem(target: str) -> str:
        return Path(target).stem

    def slots(self, console: str, target: str) -> list[SaveSlot]:
        """This game's save slots, newest first (the ``.state.auto`` is excluded)."""
        d = self.state_dir(console, target)
        if d is None or not d.is_dir():
            return []
        stem = self.stem(target)
        found: list[SaveSlot] = []
        for f in d.iterdir():
            if not f.name.startswith(stem + ".state") or not f.is_file():
                continue
            m = _SLOT_RE.search(f.name)
            if not m or f.name[: m.start()] != stem:
                continue
            found.append(self._load_slot(int(m.group(1) or 0), f))
        found.sort(key=lambda s: s.saved_at, reverse=True)
        return found

    def get_slot(self, console: str, target: str, slot: int) -> SaveSlot | None:
        for s in self.slots(console, target):
            if s.slot == slot:
                return s
        return None

    @staticmethod
    def _load_slot(slot: int, path: Path) -> SaveSlot:
        s = SaveSlot(slot, path, path.stat().st_mtime)
        try:
            meta = json.loads(s.meta_path.read_text())
            s.saved_at = float(meta.get("saved_at", s.saved_at))
            s.playtime = int(meta.get("playtime", 0))
            s.initials = str(meta.get("initials", ""))[:3]
        except (OSError, ValueError, TypeError):
            pass
        return s

    @staticmethod
    def write_meta(slot: SaveSlot) -> None:
        slot.meta_path.write_text(json.dumps({
            "saved_at": slot.saved_at, "playtime": slot.playtime,
            "initials": slot.initials}))

    def next_new_slot(self, console: str, target: str) -> int:
        numbers = [s.slot for s in self.slots(console, target)]
        return max([0, *numbers]) + 1

    def finish(self, console: str, target: str, policy: Policy,
               resumed: SaveSlot | None, started_at: float,
               ended_at: float | None = None) -> SaveSlot | None:
        """File the ``.state.auto`` RetroArch wrote on quit into a slot.

        Returns the new/updated slot, or None if nothing was saved (mode off, or
        no fresh auto-save — e.g. the game crashed). Stale auto files (older than
        this session) are ignored, never filed.
        """
        if not policy.enabled:
            return None
        d = self.state_dir(console, target)
        if d is None:
            return None
        stem = self.stem(target)
        auto = d / f"{stem}.state.auto"
        if not auto.is_file() or auto.stat().st_mtime < started_at - 2:
            return None
        ended_at = time.time() if ended_at is None else ended_at
        number = 0 if policy.mode == "single" else self.next_new_slot(console, target)
        dest = d / slot_filename(stem, number)
        os.replace(auto, dest)
        auto_png, dest_png = Path(str(auto) + ".png"), Path(str(dest) + ".png")
        if auto_png.is_file():
            os.replace(auto_png, dest_png)
        elif dest_png.is_file():
            dest_png.unlink()          # don't show an old screenshot for new state
        session = max(0, int(ended_at - started_at))
        slot = SaveSlot(number, dest, ended_at,
                        playtime=(resumed.playtime if resumed else 0) + session,
                        initials=resumed.initials if resumed else "")
        self.write_meta(slot)
        if policy.mode == "multi":
            self.prune(console, target, policy.keep)
        return slot

    def prune(self, console: str, target: str, keep: int) -> list[SaveSlot]:
        """Delete the oldest numbered slots beyond ``keep`` (slot 0 is never pruned)."""
        numbered = [s for s in self.slots(console, target) if s.slot > 0]
        doomed = numbered[keep:]
        for s in doomed:
            self.delete_slot(s)
        return doomed

    @staticmethod
    def delete_slot(slot: SaveSlot) -> None:
        for p in (slot.path, Path(str(slot.path) + ".png"), slot.meta_path):
            try:
                p.unlink()
            except FileNotFoundError:
                pass

    def set_initials(self, slot: SaveSlot, initials: str) -> None:
        slot.initials = initials.strip().upper()[:3]
        self.write_meta(slot)

    def other_saves(self, console: str, target: str) -> list[OtherSave]:
        """Battery saves (.srm) and MAME high-score files for this game."""
        name = self._core_name(console, target)
        if name is None:
            return []
        root = self.paths.saves_root
        d = core_dir(root, name) if self.paths.sort_saves else root
        stem = self.stem(target)
        out = []
        for ext, label in ((".srm", "Battery save (in-game progress)"),
                           (".rtc", "Battery clock")):
            p = d / f"{stem}{ext}"
            if p.is_file():
                out.append(OtherSave(label, p))
        if d.is_dir():   # MAME: <saves>/<core name>/<core id>/hi/<romset>.hi
            for hi in d.glob(f"*/hi/{stem}.hi"):
                out.append(OtherSave("High scores (MAME)", hi))
        return out


# -- per-launch overlay ------------------------------------------------------
def write_save_overlay(path: str | Path, policy: Policy, state_slot: int = 0) -> Path:
    """Write the RetroArch save overlay for one launch.

    Arcadia, not RetroArch, chooses what loads (``--entryslot``), so auto-load and
    auto-index are always off. ``state_slot`` is where an in-game F2 save goes.
    """
    on = "true" if policy.enabled else "false"
    lines = [
        "# Arcadia save overlay (per launch; written by Arcadia, do not edit).",
        f'savestate_auto_save = "{on}"',
        'savestate_auto_load = "false"',
        'savestate_auto_index = "false"',
        f'state_slot = "{int(state_slot)}"',
    ]
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n")
    return p


class SaveManager:
    """Glue used by the ROM launcher and the UI."""

    def __init__(self, settings: SaveSettings, store: SaveStore,
                 overlay_path: str | Path):
        self.settings = settings
        self.store = store
        self.overlay_path = Path(overlay_path)

    def policy_for(self, item) -> Policy:
        return self.settings.policy_for(item.id, item.console)

    def slots_for(self, item) -> list[SaveSlot]:
        return self.store.slots(item.console, item.target)

    def prepare(self, item, resume: SaveSlot | None) -> tuple[Path, list[str]]:
        """Write the overlay for this launch; return (overlay, extra RetroArch args)."""
        policy = self.policy_for(item)
        if policy.mode == "multi":
            slot = self.store.next_new_slot(item.console, item.target)
        else:
            slot = 0
        overlay = write_save_overlay(self.overlay_path, policy, slot)
        args = ["--entryslot", str(resume.slot)] if (resume and policy.enabled) else []
        return overlay, args

    def finish(self, item, resume: SaveSlot | None, started_at: float,
               ended_at: float | None = None) -> SaveSlot | None:
        return self.store.finish(item.console, item.target, self.policy_for(item),
                                 resume, started_at, ended_at)
