"""Attract-mode game demos: which games to launch during idle so their own
built-in demo plays, and for how long, stored in ``config/attract_demos.toml``.

Arcadia never records or simulates input here — it just launches the real ROM
and lets the game's own attract-mode code (most classic NES/arcade titles have
one) run on its own; see :meth:`arcadia.launchers.rom.RomLauncher.play_demo`.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_SECONDS = 25
SECONDS_CHOICES = (15, 25, 40, 60)   # presets offered in F4
_SECONDS_RE = re.compile(r"^\s*seconds\s*=")
_ID_RE = re.compile(r'^\s*id\s*=\s*"([^"]*)"')
_HEADER = (
    "# Arcadia attract-mode demos: games listed here are launched during idle so\n"
    "# their own built-in demo sequence plays, then Arcadia quits them and moves\n"
    '# to the next. Reference games by content id: "rom:<console>:<rom filename\n'
    "# without extension>\" (see Roms/<console>/). A single keypress returns to the\n"
    "# menu; this never costs a credit, writes a save, or affects the Scoreboard.\n"
)


@dataclass(frozen=True)
class DemoGame:
    id: str                       # content id, e.g. "rom:nes:Super Mario Bros"
    seconds: int | None = None    # per-game override of the default dwell time


@dataclass
class DemoConfig:
    default_seconds: int = DEFAULT_SECONDS
    games: list[DemoGame] = field(default_factory=list)

    def seconds_for(self, game: DemoGame) -> int:
        return game.seconds if game.seconds is not None else self.default_seconds

    def toggle(self, item_id: str) -> bool:
        """Add or remove a game by content id (in memory only); returns True
        if it's now included. Pair with :func:`add_game`/:func:`remove_game`
        to persist the change to ``config/attract_demos.toml``."""
        for g in self.games:
            if g.id == item_id:
                self.games.remove(g)
                return False
        self.games.append(DemoGame(item_id))
        return True


def load_demo_games(path: str | Path) -> DemoConfig:
    p = Path(path)
    if not p.is_file():
        return DemoConfig()
    try:
        with open(p, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return DemoConfig()
    try:
        default_seconds = max(5, int(raw.get("seconds", DEFAULT_SECONDS)))
    except (TypeError, ValueError):
        default_seconds = DEFAULT_SECONDS
    games: list[DemoGame] = []
    for entry in raw.get("game", []):
        if not isinstance(entry, dict):
            continue
        gid = entry.get("id")
        if not isinstance(gid, str) or not gid.strip():
            continue
        seconds = entry.get("seconds")
        try:
            seconds = max(5, int(seconds)) if seconds is not None else None
        except (TypeError, ValueError):
            seconds = None
        games.append(DemoGame(gid.strip(), seconds))
    return DemoConfig(default_seconds, games)


def set_default_seconds(path: str | Path, seconds: int) -> None:
    """Set the top-level ``seconds =`` default (F4), editing just that line —
    every ``[[game]]`` entry and its comments are left untouched. Adds the key
    (and the file, if missing) when there's no existing top-level ``seconds``.
    """
    p = Path(path)
    lines = p.read_text().splitlines() if p.is_file() else []
    boundary = next((i for i, line in enumerate(lines) if line.strip() == "[[game]]"),
                    len(lines))
    for i in range(boundary):
        if _SECONDS_RE.match(lines[i]):
            lines[i] = f"seconds = {int(seconds)}"
            p.write_text("\n".join(lines) + "\n")
            return
    lines.insert(boundary, f"seconds = {int(seconds)}")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n")


def _game_blocks(lines: list[str]) -> list[tuple[int, int, str | None]]:
    """``(start, end, id-or-None)`` for every ``[[game]]`` block in ``lines``."""
    starts = [i for i, line in enumerate(lines) if line.strip() == "[[game]]"]
    out = []
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        gid = next((m.group(1) for line in lines[start:end]
                   if (m := _ID_RE.match(line))), None)
        out.append((start, end, gid))
    return out


def add_game(path: str | Path, item_id: str, seconds: int | None = None) -> bool:
    """Add a ``[[game]]`` entry (F5 → Attract demo), editing just that —
    every other block and comment is left untouched. Returns False (no-op)
    if ``item_id`` is already present; creates the file if it's missing."""
    p = Path(path)
    lines = p.read_text().splitlines() if p.is_file() else _HEADER.splitlines()
    if any(gid == item_id for _s, _e, gid in _game_blocks(lines)):
        return False
    lines += ["", "[[game]]", f'id = "{item_id}"']
    if seconds is not None:
        lines.append(f"seconds = {int(seconds)}")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n")
    return True


def remove_game(path: str | Path, item_id: str) -> bool:
    """Remove the ``[[game]]`` entry for ``item_id`` (F5 → Attract demo), if
    present — every other block and comment is left untouched. Returns False
    (no-op) if it wasn't there."""
    p = Path(path)
    if not p.is_file():
        return False
    lines = p.read_text().splitlines()
    target = next(((s, e) for s, e, gid in _game_blocks(lines) if gid == item_id), None)
    if target is None:
        return False
    start, end = target
    if start > 0 and not lines[start - 1].strip():
        start -= 1          # drop the blank line before it too (no pile-up)
    del lines[start:end]
    p.write_text("\n".join(lines).rstrip() + "\n")
    return True
