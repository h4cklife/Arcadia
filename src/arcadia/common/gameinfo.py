"""Extra game details for the menu: year, publisher, developer, players, series,
age rating, and (arcade) a description — plus your own play stats.

Sources (public, downloaded by ``scripts/fetch_gameinfo.py``, cached in
``~/.cache/arcadia/catdb``):
  * libretro-database ``metadat/<field>/<System>.dat`` for NES/SNES/N64/2600 —
    ``releaseyear``, ``publisher``, ``developer``, ``maxusers`` (``users N``),
    ``franchise``, ``esrb`` (``esrb_rating``). Matched like categories: ROM
    checksum first, then normalized title, preferring USA/World entries.
  * MAME 2003-Plus ``metadata/mame2003-plus.xml`` (year, manufacturer, players)
    and ``metadata/history.dat`` (a write-up per romset) for arcade.

The result is ``config/gameinfo.json`` ({content id: {field: value}}), read by the
UI. Play stats come live from RetroArch's runtime logs
(``playlists/logs/<core>/<rom>.lrtl``). Descriptions for *console* games are a
documented future upgrade (online services; see IMPLEMENTATION.md).
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path

from .catdb import _CRC_RE, _GAME_RE, normalize_title, title_keys

FIELDS = ("year", "publisher", "developer", "players", "franchise", "rating")
# metadat folder -> (dat field name, GameInfo field)
METADAT = {
    "releaseyear": ("releaseyear", "year"),
    "publisher": ("publisher", "publisher"),
    "developer": ("developer", "developer"),
    "maxusers": ("users", "players"),
    "franchise": ("franchise", "franchise"),
    "esrb": ("esrb_rating", "rating"),
}


@dataclass
class GameInfo:
    year: str = ""
    publisher: str = ""
    developer: str = ""
    players: int = 0
    franchise: str = ""
    rating: str = ""
    description: str = ""
    source: str = ""          # "db" (crc), "title", "mame"

    def is_empty(self) -> bool:
        return not any((self.year, self.publisher, self.developer, self.players,
                        self.franchise, self.rating, self.description))

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v}

    @classmethod
    def from_json(cls, raw: dict) -> "GameInfo":
        gi = cls()
        for k in asdict(gi):
            if k in raw:
                setattr(gi, k, int(raw[k]) if k == "players" else str(raw[k]))
        return gi


# -- libretro metadat ----------------------------------------------------------
def _region_rank(name: str) -> int:
    n = name.lower()
    if "(usa" in n or "(world" in n or ", usa" in n:
        return 0
    if "(europe" in n:
        return 1
    return 2


def parse_field_dat(text: str, field: str) -> list[tuple[str, str, list[str]]]:
    """``[(game name, value, [crc, ...])]`` for one metadat field."""
    pat = re.compile(rf'^\s*(comment|name|{re.escape(field)})\s+"?([^"\n]*?)"?\s*$', re.M)
    out = []
    for block in _GAME_RE.findall(text):
        fields = dict(pat.findall(block))
        value = fields.get(field, "").strip()
        name = fields.get("comment") or fields.get("name", "")
        if value:
            out.append((name, value, [c.upper() for c in _CRC_RE.findall(block)]))
    return out


class FieldDB:
    """One field for one console: by CRC, then by title (USA/World preferred)."""

    def __init__(self, entries):
        self.by_crc: dict[str, str] = {}
        self.by_title: dict[str, tuple[int, str]] = {}
        for name, value, crcs in entries:
            for c in crcs:
                self.by_crc.setdefault(c, value)
            rank = _region_rank(name)
            for key in title_keys(name):
                cur = self.by_title.get(key)
                if cur is None or rank < cur[0]:
                    self.by_title[key] = (rank, value)

    def lookup(self, crcs: set[str], title: str) -> tuple[str, str] | None:
        for c in crcs:
            if c in self.by_crc:
                return self.by_crc[c], "db"
        hit = self.by_title.get(normalize_title(title))
        return (hit[1], "title") if hit else None


def console_info(field_dbs: dict[str, FieldDB], crcs: set[str], title: str) -> GameInfo:
    gi = GameInfo()
    sources = set()
    for folder, db in field_dbs.items():
        hit = db.lookup(crcs, title)
        if not hit:
            continue
        value, how = hit
        attr = METADAT[folder][1]
        if attr == "players":
            try:
                gi.players = int(value)
            except ValueError:
                continue
        else:
            setattr(gi, attr, value)
        sources.add(how)
    gi.source = "db" if "db" in sources else ("title" if sources else "")
    return gi


# -- MAME 2003-Plus ------------------------------------------------------------
def _clean_manufacturer(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("[", "").replace("]", "")).strip()


def parse_mame_xml(path: str | Path, wanted: set[str] | None = None) -> dict[str, GameInfo]:
    """``{romset: GameInfo(year, publisher=manufacturer, players)}`` (streamed)."""
    out: dict[str, GameInfo] = {}
    for _ev, el in ET.iterparse(str(path), events=("end",)):
        if el.tag != "game":
            continue
        name = el.get("name", "")
        if wanted is None or name in wanted:
            gi = GameInfo(source="mame")
            gi.year = (el.findtext("year") or "").strip().rstrip("?")
            gi.publisher = _clean_manufacturer(el.findtext("manufacturer") or "")
            inp = el.find("input")
            if inp is not None:
                try:
                    gi.players = int(inp.get("players", "0"))
                except ValueError:
                    pass
            out[name] = gi
        el.clear()
    return out


def parse_history(text: str, max_chars: int = 700) -> dict[str, str]:
    """``{romset: summary}`` from history.dat: the first prose paragraphs of each
    ``$bio`` (skipping the "Title (c) date Maker." line), trimmed to ``max_chars``."""
    out: dict[str, str] = {}
    for m in re.finditer(r"^\$info=([^\n]*)\n\$bio\n(.*?)^\$end", text, re.S | re.M):
        sets = [s.strip() for s in m.group(1).split(",") if s.strip()]
        paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", m.group(2))]
        prose = [p for p in paras if p and not re.search(r"\(c\)\s*\d", p[:80])
                 and not p.startswith("- ")]
        summary = ""
        for p in prose:
            if summary and len(summary) + len(p) > max_chars:
                break
            summary = f"{summary} {p}".strip()
        if len(summary) > max_chars:
            summary = summary[: max_chars - 1].rsplit(" ", 1)[0] + "…"
        for s in sets:
            out.setdefault(s, summary)
    return out


# -- PC games (no online database covers these well; written by hand) ------------
# Keyed by the game's file stem / folder name, lower-cased.
PC_GAMES: dict[str, dict] = {
    "doom1": dict(year="1993", publisher="id Software", developer="id Software",
                  players=1, franchise="Doom", rating="M",
                  description="Knee-Deep in the Dead: the free shareware first episode "
                              "of id Software's 1993 shooter. A lone space marine fights "
                              "through the overrun bases of Mars's moon Phobos."),
    "doom": dict(year="1993", publisher="id Software", developer="id Software",
                 players=1, franchise="Doom", rating="M",
                 description="The complete original Doom: a lone space marine fights "
                             "the forces of Hell across the moons of Mars and beyond."),
    "doom2": dict(year="1994", publisher="id Software", developer="id Software",
                  players=1, franchise="Doom", rating="M",
                  description="Doom II: Hell on Earth. The invasion reaches Earth — 32 "
                              "levels, the super shotgun and a bigger demon roster."),
    "freedoom1": dict(year="2024", publisher="Freedoom project",
                      developer="Freedoom project", players=1, franchise="Freedoom",
                      description="Free, open-source game for Doom engines: four "
                                  "episodes of new levels, art, sound and music in the "
                                  "style of the original Doom."),
    "freedoom2": dict(year="2024", publisher="Freedoom project",
                      developer="Freedoom project", players=1, franchise="Freedoom",
                      description="Free, open-source Doom II-style campaign: 32 levels "
                                  "with the larger monster roster and the double-barrel "
                                  "shotgun."),
    "wolfenstein 3d (shareware)": dict(
        year="1992", publisher="Apogee Software", developer="id Software", players=1,
        franchise="Wolfenstein",
        description="Escape from Castle Wolfenstein: the free shareware first episode. "
                    "As B.J. Blazkowicz, break out of a Nazi fortress in the game that "
                    "launched the first-person shooter."),
    "wolfenstein 3d": dict(
        year="1992", publisher="Apogee Software", developer="id Software", players=1,
        franchise="Wolfenstein",
        description="All six episodes of the 1992 classic: B.J. Blazkowicz fights his "
                    "way out of Castle Wolfenstein and on to the Third Reich's leaders."),
    "quake (shareware)": dict(
        year="1996", publisher="id Software", developer="id Software", players=1,
        franchise="Quake", rating="M",
        description="Dimension of the Doomed: the free shareware first episode of id "
                    "Software's fully 3D shooter. Fight through slipgate bases and "
                    "gothic dungeons against Lovecraftian monsters."),
    # Freeware Games (Roms/freeware)
    "cave story": dict(
        year="2004", publisher="Studio Pixel", developer="Daisuke \"Pixel\" Amaya",
        players=1,
        description="A freeware action-adventure made by one person over five years: "
                    "an amnesiac robot explores a floating island, finding weapons and "
                    "secrets. Runs on the NXEngine remake of its engine."),
    "dinothawr": dict(
        year="2013", publisher="libretro", developer="Agnes Heyer, Hans-Kristian Arntzen",
        players=1,
        description="A free, open-source sliding-block puzzle game: push ice blocks "
                    "across slippery floors to free your frozen dinosaur friends."),
    "rick dangerous": dict(
        year="1989", publisher="Firebird", developer="Core Design", players=1,
        description="Pith-helmeted adventurer Rick Dangerous braves traps in an Amazon "
                    "temple, an Egyptian tomb and a Nazi castle. Famously tough 80s "
                    "platformer, played here on the open-source XRick engine."),
    "mr. boom": dict(
        year="1997", publisher="Remdy Software", developer="Remdy Software", players=8,
        description="A free, open-source party game in the Bomberman style for up to 8 "
                    "players: drop bombs, blast walls, grab power-ups and be the last "
                    "one standing."),
}


def pc_info(item) -> "GameInfo":
    """Details for a PC or freeware game from :data:`PC_GAMES` (by its id's name part)."""
    name = item.id.split(":", 2)[-1].lower()
    raw = PC_GAMES.get(name)
    return GameInfo(**raw, source="manual") if raw else GameInfo()


# -- storage ------------------------------------------------------------------
def save_gameinfo(path: str | Path, infos: dict[str, GameInfo]) -> None:
    data = {k: v.to_json() for k, v in sorted(infos.items()) if not v.is_empty()}
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1, ensure_ascii=False))


def load_gameinfo(path: str | Path) -> dict[str, GameInfo]:
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return {k: GameInfo.from_json(v) for k, v in raw.items() if isinstance(v, dict)}


# -- play stats (RetroArch runtime logs) ---------------------------------------
@dataclass
class PlayStats:
    play_count: int = 0
    runtime: int = 0            # seconds
    last_played: float = 0.0    # epoch


def _hms(text: str) -> int:
    try:
        h, m, s = (int(x) for x in text.split(":"))
        return h * 3600 + m * 60 + s
    except ValueError:
        return 0


def read_runtime_log(path: str | Path) -> PlayStats | None:
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    stats = PlayStats(runtime=_hms(str(raw.get("runtime", "0:0:0"))))
    try:
        stats.play_count = int(raw.get("play_count", 0))
    except ValueError:
        pass
    try:
        stats.last_played = time.mktime(time.strptime(raw.get("last_played", ""),
                                                      "%Y-%m-%d %H:%M:%S"))
    except (ValueError, TypeError, OverflowError):
        pass
    return stats


def runtime_log_dir(retroarch_cfg: dict[str, str], cfg_dir: Path) -> Path:
    custom = retroarch_cfg.get("runtime_log_directory", "default")
    if custom and custom != "default":
        return Path(custom).expanduser()
    playlists = retroarch_cfg.get("playlist_directory", "")
    base = Path(playlists).expanduser() if playlists and playlists != "default" \
        else cfg_dir / "playlists"
    return base / "logs"


def info_lines(info: GameInfo | None, category: str = "", stats: PlayStats | None = None,
               saves: int = 0, now: float | None = None) -> list[str]:
    """Short display lines for the art panel (pure, so it is testable)."""
    from .saves import format_age, format_playtime
    lines: list[str] = []
    if info is not None:
        first = " · ".join(x for x in (info.year, info.publisher) if x)
        if first:
            lines.append(first)
        if info.developer and info.developer != info.publisher:
            lines.append(f"Developer: {info.developer}")
        players = f"{info.players} player{'s' if info.players != 1 else ''}" \
            if info.players else ""
        rating = f"Rated {info.rating}" if info.rating else ""
        second = " · ".join(x for x in (players, category, rating) if x)
        if second:
            lines.append(second)
        if info.franchise:
            lines.append(f"Series: {info.franchise}")
    elif category:
        lines.append(category)
    if stats is not None and stats.play_count:
        played = (f"Played {stats.play_count}× · {format_playtime(stats.runtime)}")
        if stats.last_played:
            played += f" · {format_age(stats.last_played, now)}"
        lines.append(played)
    if saves:
        lines.append(f"{saves} save{'s' if saves != 1 else ''}")
    return lines


class InfoProvider:
    """Art-panel details per item, cached (call :meth:`invalidate` after a game,
    since play stats and saves change)."""

    def __init__(self, infos: dict[str, GameInfo], categories=None, saves=None,
                 log_dir: Path | None = None):
        self.infos = infos
        self.categories = categories
        self.saves = saves                 # SaveManager (for save count + core name)
        self.log_dir = log_dir
        self._cache: dict[str, tuple[list[str], str]] = {}

    def invalidate(self) -> None:
        self._cache.clear()

    def stats_for(self, item) -> PlayStats | None:
        if self.log_dir is None or self.saves is None or not item.console:
            return None
        core = self.saves.store.core_name(item.console, item.target)
        if not core:
            return None
        return read_runtime_log(self.log_dir / core / f"{Path(item.target).stem}.lrtl")

    def details(self, item) -> tuple[list[str], str]:
        """``(info lines, description)`` for the highlighted item."""
        if item.id in self._cache:
            return self._cache[item.id]
        info = self.infos.get(item.id)
        if info is None and getattr(item, "console", "") in ("pc", "freeware"):
            info = pc_info(item)            # PC / freeware games: built-in details
            info = None if info.is_empty() else info
        category = ""
        if self.categories is not None:
            cat = self.categories.category_of(item.id)
            category = "" if cat == "Uncategorized" else cat
        saves = 0
        if self.saves is not None and item.kind.value == "rom":
            try:
                saves = len(self.saves.slots_for(item))
            except OSError:
                saves = 0
        result = (info_lines(info, category, self.stats_for(item), saves),
                  info.description if info else "")
        self._cache[item.id] = result
        return result
