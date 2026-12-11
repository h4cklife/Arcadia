"""High scores read from save states / MAME high-score files, for the Scoreboard.

A save state is a snapshot of the game's memory, so a score is wherever that game
keeps it, in that game's format. Each supported game therefore has a *recipe*
(``config/score_recipes.toml``) saying where its score / high-score table / level
live and how they're encoded. Sources:

  * NES (Nestopia) and SNES (Snes9x) save states — RetroArch's (optionally
    RZIP-compressed) ``RASTATE`` file; we pull the console's work RAM out of the
    core's own snapshot (Nestopia ``NST`` "RAM" chunk, Snes9x ``RAM:`` block).
  * Arcade (MAME 2003-Plus) ``.hi`` files — the memory regions listed for the game
    in MAME's hiscore.dat, concatenated; recipe addresses are file offsets.
  * Visual Pinball X tables — ``<table folder>/user/VPReg.ini``, where a table's
    script keeps its high-score table (``SaveValue``) as plain text. Most tables
    use ``HighScoreN`` / ``HighScoreNName`` keys, which are read without a recipe;
    a recipe names the section and keys of tables that do it differently. A table
    saves only scores that make its list, so Arcadia records a VPX score when a new
    entry appears in that list during a game.

Two kinds of score:
  * ``table`` — the game's own high-score table (names + scores + levels).
  * ``score`` / ``level`` — the current score when the player quit. Arcadia keeps
    those in its own history (``config/scoreboard.json``) so games without a table
    still get a top 5, with the player's 3-letter save initials.
"""

from __future__ import annotations

import json
import logging
import re
import struct
import time
import tomllib
import zlib
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("arcadia.scores")

# -- reading save files ------------------------------------------------------------


def unrzip(data: bytes) -> bytes:
    """RetroArch's RZIP container (``#RZIPv1#``) → raw bytes; raw input unchanged."""
    if not data.startswith(b"#RZIPv"):
        return data
    _chunk, total = struct.unpack_from("<IQ", data, 8)
    pos, out = 20, bytearray()
    while pos + 4 <= len(data) and len(out) < total:
        (n,) = struct.unpack_from("<I", data, pos)
        pos += 4
        out += zlib.decompress(data[pos:pos + n])
        pos += n
    return bytes(out)


def core_snapshot(data: bytes) -> bytes:
    """The core's own snapshot inside a RetroArch ``RASTATE`` file (else ``data``)."""
    if not data.startswith(b"RASTATE"):
        return data
    pos = 8
    while pos + 8 <= len(data):
        tag = data[pos:pos + 4]
        (n,) = struct.unpack_from("<I", data, pos + 4)
        body = data[pos + 8:pos + 8 + n]
        if tag == b"MEM ":
            return body
        if tag == b"END ":
            break
        pos += 8 + n + ((8 - n % 8) % 8)          # chunks are 8-byte aligned
    return data


def nes_ram(snapshot: bytes) -> bytes | None:
    """2 KB NES work RAM from a Nestopia ``NST`` snapshot."""
    i = snapshot.find(b"RAM\x00")
    if i < 0:
        return None
    (n,) = struct.unpack_from("<I", snapshot, i + 4)
    body = snapshot[i + 8:i + 8 + n]
    if n == 0x801 and body[:1] == b"\x00":        # leading 0 = stored uncompressed
        return body[1:]
    if n == 0x800:
        return body
    return None


def nes_nametable(snapshot: bytes) -> bytes | None:
    """The PPU's 2 KB nametable (the screen's tile map) from a Nestopia snapshot.
    Some games keep a score only on screen (Arkanoid's title screen)."""
    i = snapshot.find(b"PPU\x00")
    j = snapshot.find(b"NMT\x00", i + 8) if i >= 0 else -1
    if j < 0:
        return None
    (n,) = struct.unpack_from("<I", snapshot, j + 4)
    body = snapshot[j + 8:j + 8 + n]
    if n == 0x801 and body[:1] == b"\x00":
        return body[1:]
    return body if n == 0x800 else None


class MemImage(bytes):
    """A game's RAM, plus other memory regions by name (``regions["nmt"]``)."""
    regions: dict[str, bytes]

    def __new__(cls, ram: bytes, **regions: bytes | None):
        obj = super().__new__(cls, ram)
        obj.regions = {k: v for k, v in regions.items() if v is not None}
        return obj


def snes_ram(snapshot: bytes) -> bytes | None:
    """128 KB SNES work RAM from a Snes9x ``#!s9xsnp`` snapshot."""
    m = re.search(rb"RAM:(\d{6}):", snapshot)
    if m is None:
        return None
    n = int(m.group(1))
    return snapshot[m.end():m.end() + n]


def state_memory(path: str | Path, console: str) -> bytes | None:
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    try:
        snap = core_snapshot(unrzip(data))
    except (zlib.error, struct.error, ValueError) as exc:
        log.debug("unreadable state %s: %s", path, exc)
        return None
    if console == "nes":
        ram = nes_ram(snap)
        return None if ram is None else MemImage(ram, nmt=nes_nametable(snap))
    if console == "snes":
        return snes_ram(snap)
    return None


# -- decoding ------------------------------------------------------------------------
CHARSETS: dict[str, dict[int, str]] = {
    # Tetris (NES): 1..26 = A..Z, $2B = space
    "tetris_nes": {**{i + 1: chr(65 + i) for i in range(26)}, 0x2B: " ", 0: " "},
    # Asteroids (arcade): 0 = space, 1..10 = 0..9, 11..36 = A..Z
    "asteroids": {0: " ", **{i + 1: str(i) for i in range(10)},
                  **{i + 11: chr(65 + i) for i in range(26)}},
    "ascii": {i: chr(i) for i in range(32, 127)},
}


@dataclass
class Field:
    addr: int
    length: int = 1
    enc: str = "bin_le"          # digits_be|digits_le|bcd_be|bcd_le|bin_le|bin_be|chars
    scale: int = 1               # multiply (scores stored /10 etc.)
    add: int = 0                 # e.g. level stored 0-based -> add = 1
    stride: int = 0              # table: bytes between entries
    charset: str = ""
    mem: str = "ram"             # ram | nmt (NES screen tile map)
    blank: int | None = None     # digits: this byte counts as 0 (a blank leading tile)
    base: int = 0                # digits: value of the "0" (screen tiles: e.g. 0x30)
    when_addr: int | None = None  # only read when RAM[when_addr] == when (e.g. whose
    when: int = 0                 # turn it is, in games that swap the players' scores)

    @classmethod
    def from_raw(cls, raw: dict | None) -> "Field | None":
        if not raw:
            return None
        return cls(int(raw["addr"]), int(raw.get("len", 1)), str(raw.get("enc", "bin_le")),
                   int(raw.get("scale", 1)), int(raw.get("add", 0)),
                   int(raw.get("stride", 0)), str(raw.get("charset", "")),
                   str(raw.get("mem", "ram")),
                   int(raw["blank"]) if raw.get("blank") is not None else None,
                   int(raw.get("base", 0)),
                   int(raw["when_addr"]) if raw.get("when_addr") is not None else None,
                   int(raw.get("when", 0)))

    @classmethod
    def list_from_raw(cls, *raws) -> list["Field"]:
        """Fields from TOML values that may each be a table or a list of tables."""
        out = []
        for raw in raws:
            for r in (raw if isinstance(raw, list) else [raw]):
                f = cls.from_raw(r)
                if f is not None:
                    out.append(f)
        return out


def decode(mem: bytes, f: Field, index: int = 0):
    """Value of field ``f`` (entry ``index`` of a table) or None if unreadable."""
    if f.when_addr is not None:
        if f.when_addr >= len(mem) or mem[f.when_addr] != f.when:
            return None
    if f.mem != "ram":
        mem = getattr(mem, "regions", {}).get(f.mem)
        if mem is None:
            return None
    a = f.addr + index * f.stride
    b = mem[a:a + f.length]
    if f.blank is not None or f.base:
        if any(x != f.blank and x < f.base for x in b):
            return None
        b = bytes(0 if x == f.blank else x - f.base for x in b)
    if len(b) != f.length:
        return None
    if f.enc == "chars":
        cs = CHARSETS.get(f.charset, CHARSETS["ascii"])
        return "".join(cs.get(x, "?") for x in b).strip()
    if f.enc in ("digits_be", "digits_le"):
        digits = b if f.enc == "digits_be" else b[::-1]
        if any(d > 9 for d in digits):
            return None
        v = int("".join(str(d) for d in digits) or "0")
    elif f.enc in ("bcd_be", "bcd_le"):
        h = (b if f.enc == "bcd_be" else b[::-1]).hex()
        if not h.isdigit():
            return None
        v = int(h or "0")
    elif f.enc == "bin_be":
        v = int.from_bytes(b, "big")
    else:
        v = int.from_bytes(b, "little")
    return v * f.scale + f.add


# -- recipes ---------------------------------------------------------------------------
@dataclass
class Recipe:
    key: str
    title: str
    console: str
    crcs: set[str] = field(default_factory=set)      # ROM CRC32s (NES/SNES)
    romsets: set[str] = field(default_factory=set)   # MAME romset names (arcade)
    source: str = "state"                            # state | hi | vpreg
    # current score at quit: places to look, in order (first non-zero wins)
    scores: list[Field] = field(default_factory=list)
    scores2: list[Field] = field(default_factory=list)   # player 2 (2-player games)
    level: Field | None = None
    level_label: str = "LV"
    entries: int = 0                                 # game's own table size
    t_score: Field | None = None
    t_name: Field | None = None
    t_level: Field | None = None
    verified: bool = True
    notes: str = ""
    # VPX (source = "vpreg"): VPReg.ini section + key templates ("{n}" = 1, 2, ...)
    section: str = ""
    vpx: set[str] = field(default_factory=set)       # table folder / .vpx names
    key_score: str = ""
    key_name: str = ""


def load_recipes(path: str | Path) -> list[Recipe]:
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        log.warning("score recipes unreadable (%s) — scoreboard has no games", exc)
        return []
    out = []
    for key, g in (raw.get("game") or {}).items():
        table = g.get("table") or {}
        if str(g.get("source", "")) == "vpreg":
            out.append(Recipe(
                key=key, title=str(g.get("title", key)), console=str(g.get("console", "vpx")),
                source="vpreg", section=str(g.get("section", "")),
                vpx={str(v).lower() for v in g.get("vpx", [])},
                entries=int(table.get("entries", 0)),
                key_score=str(table.get("score", "HighScore{n}")),
                key_name=str(table.get("name", "")),
                verified=bool(g.get("verified", True)), notes=str(g.get("notes", ""))))
            continue
        out.append(Recipe(
            key=key, title=str(g.get("title", key)), console=str(g.get("console", "")),
            crcs={str(c).upper() for c in g.get("crc", [])},
            romsets={str(r).lower() for r in g.get("romset", [])},
            source=str(g.get("source", "state")),
            scores=Field.list_from_raw(g.get("score"), g.get("score_alt")),
            scores2=Field.list_from_raw(g.get("score2"), g.get("score2_alt")),
            level=Field.from_raw(g.get("level")),
            level_label=str(g.get("level_label", "LV")),
            entries=int(table.get("entries", 0)),
            t_score=Field.from_raw(table.get("score")), t_name=Field.from_raw(table.get("name")),
            t_level=Field.from_raw(table.get("level")),
            verified=bool(g.get("verified", True)), notes=str(g.get("notes", ""))))
    return out


def match_recipe(item, recipes: list[Recipe], crcs_of) -> Recipe | None:
    """The recipe for a content item (arcade: by romset; NES/SNES: by ROM CRC;
    VPX: by table name or VPReg.ini section, else the built-in HighScoreN reader)."""
    if item.console == "vpx":
        return match_vpx_recipe(item, recipes)
    stem = Path(item.target).stem.lower()
    candidates = [r for r in recipes if r.console == item.console]
    for r in candidates:
        if r.romsets and stem in r.romsets:
            return r
    if not any(r.crcs for r in candidates):
        return None
    crcs = crcs_of(item)
    for r in candidates:
        if r.crcs & crcs:
            return r
    return None


# -- Visual Pinball X: VPReg.ini ------------------------------------------------------------
def vpreg_path(item) -> Path:
    """Where VPX keeps the table's saved values: ``<table folder>/user/VPReg.ini``."""
    return Path(item.target).parent / "user" / "VPReg.ini"


def read_vpreg(path: str | Path) -> dict[str, dict[str, str]]:
    """``{section: {key: value}}`` from a VPReg.ini ({} if missing / unreadable).
    Keys keep their case; a key repeated in a section keeps its last value."""
    out: dict[str, dict[str, str]] = {}
    try:
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return out
    sec = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in ";#":
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = out.setdefault(line[1:-1].strip(), {})
        elif sec is not None and "=" in line:
            k, v = line.split("=", 1)
            sec[k.strip()] = v.strip()
    return out


def _vpx_number(text: str) -> int | None:
    try:
        v = int(float(text.replace(",", "")))
    except (ValueError, OverflowError):
        return None
    return v if v > 0 else None


def vpreg_entries(sections: dict[str, dict[str, str]], r: Recipe) -> list[Entry]:
    """The table's high-score list, in its own order."""
    values = sections.get(r.section, {})
    out = []
    for n in range(1, r.entries + 1):
        s = _vpx_number(values.get(r.key_score.format(n=n), ""))
        if s is None:
            continue
        name = values.get(r.key_name.format(n=n), "") if r.key_name else ""
        out.append(Entry(s, name.strip()))
    return out


def auto_vpx_recipe(item, sections: dict[str, dict[str, str]]) -> Recipe | None:
    """A recipe for a table that keeps the common ``HighScoreN`` / ``HighScoreNName``
    keys (the first section that has ``HighScore1``)."""
    for name, values in sections.items():
        if "HighScore1" not in values:
            continue
        n = 1
        while f"HighScore{n + 1}" in values:
            n += 1
        return Recipe(key=f"auto:{name}", title=item.title, console="vpx",
                      source="vpreg", section=name, entries=n,
                      key_score="HighScore{n}", key_name="HighScore{n}Name")
    return None


def match_vpx_recipe(item, recipes: list[Recipe]) -> Recipe | None:
    """A VPX table's recipe: one naming the table (folder or .vpx name), else one
    whose section is in the table's VPReg.ini, else the built-in reader."""
    names = {Path(item.target).stem.lower(), Path(item.target).parent.name.lower()}
    candidates = [r for r in recipes if r.console == "vpx" and r.source == "vpreg"]
    for r in candidates:
        if r.vpx & names:
            return r
    sections = read_vpreg(vpreg_path(item))
    for r in candidates:
        if not r.vpx and r.section in sections:
            return r
    return auto_vpx_recipe(item, sections)


def new_entries(before: list[Entry], after: list[Entry]) -> list[Entry]:
    """Entries of ``after`` that weren't in ``before`` (same score + name counted
    as many times as it appears) — the scores just added to a table's list."""
    left = [(e.score, e.name) for e in before]
    out = []
    for e in after:
        if (e.score, e.name) in left:
            left.remove((e.score, e.name))
        else:
            out.append(e)
    return out


# -- reading a game's scores ----------------------------------------------------------------
@dataclass
class Entry:
    score: int
    name: str = ""          # from the game's own table
    initials: str = ""      # Arcadia save initials
    level: int | None = None
    when: float = 0.0
    origin: str = "game"    # game | arcadia
    player: int = 1         # 2 = player 2 of a 2-player game (no initials of its own)

    def label(self) -> str:
        if self.name and self.initials and self.initials.upper() != self.name.upper():
            return f"{self.name} · {self.initials}"
        return self.name or self.initials or ("2UP" if self.player == 2 else "---")


def table_entries(mem: bytes, r: Recipe) -> list[Entry]:
    out = []
    for i in range(r.entries):
        s = decode(mem, r.t_score, i) if r.t_score else None
        if not s:
            continue
        name = decode(mem, r.t_name, i) if r.t_name else ""
        lvl = decode(mem, r.t_level, i) if r.t_level else None
        out.append(Entry(s, name or "", level=lvl))
    return out


def _score(mem: bytes, fields: list[Field]) -> int | None:
    for f in fields:
        s = decode(mem, f)
        if s:
            return s
    return None


def current_entry(mem: bytes, r: Recipe) -> Entry | None:
    """Player 1's score when the save was made (None if 0 / unreadable)."""
    s = _score(mem, r.scores)
    if not s:
        return None
    lvl = decode(mem, r.level) if r.level else None
    return Entry(s, level=lvl, origin="arcadia")


def current_entries(mem: bytes, r: Recipe) -> list[Entry]:
    """Every player's score in the save: player 1, then player 2 if the recipe
    has one and it's above 0."""
    out = []
    p1 = current_entry(mem, r)
    if p1 is not None:
        out.append(p1)
    s2 = _score(mem, r.scores2)
    if s2:
        out.append(Entry(s2, origin="arcadia", player=2))
    return out


# -- Arcadia's own score history ----------------------------------------------------------
class ScoreBook:
    """``config/scoreboard.json``: scores read at each quit, per game, with initials.

    Each record remembers the save file it came from (``src``: path + mtime), so the
    same save is never counted twice, and initials typed after the game are added
    to it. Keeps the best ``keep`` per game. ``hidden`` = games left off the board."""

    def __init__(self, path: str | Path, keep: int = 20):
        self.path = Path(path)
        self.keep = keep
        self.games: dict[str, list[dict]] = {}
        self.hidden: set[str] = set()

    @classmethod
    def load(cls, path: str | Path) -> "ScoreBook":
        book = cls(path)
        try:
            raw = json.loads(Path(path).read_text())
            book.games = {k: list(v) for k, v in raw.get("games", {}).items()}
            book.hidden = set(raw.get("hidden", []))
        except (OSError, ValueError, AttributeError):
            pass
        return book

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.part")
        tmp.write_text(json.dumps({"games": self.games, "hidden": sorted(self.hidden)},
                                  indent=1))
        tmp.replace(self.path)

    @staticmethod
    def src_key(path: str | Path) -> str:
        p = Path(path)
        try:
            return f"{p}@{int(p.stat().st_mtime)}"
        except OSError:
            return str(p)

    def record(self, item_id: str, e: Entry, src: str, initials: str = "") -> bool:
        recs = self.games.setdefault(item_id, [])
        if e.player != 1:
            src, initials = f"{src}#p{e.player}", ""   # its own record; save initials are P1's
        if any(r.get("src") == src for r in recs):
            return False
        rec = {"score": e.score, "level": e.level, "initials": initials.upper(),
               "when": e.when or time.time(), "src": src}
        if e.player != 1:
            rec["player"] = e.player
        recs.append(rec)
        recs.sort(key=lambda r: r["score"], reverse=True)
        del recs[self.keep:]
        return True

    def _key(self, slot_path: str | Path, player: int) -> str:
        key = self.src_key(slot_path)
        return key if player == 1 else f"{key}#p{player}"

    def has_record(self, slot_path: str | Path, player: int = 1) -> bool:
        """Was a score of ``player`` recorded from the save at ``slot_path`` (as it
        is now)? Used to ask player 2 for initials only when they scored."""
        key = self._key(slot_path, player)
        return any(r.get("src") == key for recs in self.games.values() for r in recs)

    def set_initials(self, slot_path: str | Path, initials: str, player: int = 1) -> bool:
        """Initials typed for a save go on ``player``'s score from THAT save only —
        not on older scores recorded from the same (overwritten) save file."""
        key = self._key(slot_path, player)
        changed = False
        for recs in self.games.values():
            for r in recs:
                if r.get("src", "") == key:
                    r["initials"] = initials.upper()
                    changed = True
        return changed

    def entries(self, item_id: str) -> list[Entry]:
        return [Entry(r["score"], initials=r.get("initials", ""), level=r.get("level"),
                      when=r.get("when", 0.0), origin="arcadia",
                      player=int(r.get("player", 1)))
                for r in self.games.get(item_id, [])]

    def clear(self, item_id: str) -> int:
        return len(self.games.pop(item_id, []))

    def set_hidden(self, item_id: str, hidden: bool) -> None:
        (self.hidden.add if hidden else self.hidden.discard)(item_id)


def merge(table: list[Entry], recorded: list[Entry], n: int) -> list[Entry]:
    """Top ``n``: the game's table + Arcadia's records. The same score (and level)
    from both is one entry showing both names ("ASHLEY · ASH")."""
    out: list[Entry] = [Entry(e.score, e.name, e.initials, e.level, e.when, e.origin,
                              e.player) for e in table]
    for rec in recorded:
        twin = next((e for e in out if e.score == rec.score
                     and (e.level is None or rec.level is None or e.level == rec.level)
                     and not e.initials), None)
        if twin is not None:
            twin.initials = rec.initials
            twin.when = max(twin.when, rec.when)
        else:
            out.append(rec)
    out.sort(key=lambda e: e.score, reverse=True)
    return out[:n]


# -- the board ------------------------------------------------------------------------------
@dataclass
class BoardGame:
    item_id: str
    title: str
    console_title: str
    entries: list[Entry]
    level_label: str = "LV"
    last_played: float = 0.0


class Scoreboard:
    """Builds the scoreboard from the library, the recipes, the save store and the
    ScoreBook. ``refresh()`` reads every matching game's saves (fast: a few ms per
    NES state); ``record_quit(item, slot)`` is called after each game."""

    def __init__(self, recipes: list[Recipe], store, book: ScoreBook, crcs_of):
        self.recipes = recipes
        self.store = store                  # saves.SaveStore
        self.book = book
        self._crcs_of = crcs_of             # item -> set of ROM CRCs (cached by caller)
        self._match: dict[str, Recipe | None] = {}
        self._before: dict[str, list[Entry] | None] = {}   # VPX: table list at launch
        self.games: list[BoardGame] = []

    def recipe_for(self, item) -> Recipe | None:
        if item.id not in self._match:
            try:
                self._match[item.id] = match_recipe(item, self.recipes, self._crcs_of)
            except Exception:  # noqa: BLE001 - a bad ROM must not break the menu
                log.exception("score recipe match failed for %s", item.title)
                self._match[item.id] = None
        return self._match[item.id]

    _UNKNOWN = object()

    def cached_recipe(self, item):
        """The recipe already matched for ``item`` (may be None = no recipe), or
        ``Scoreboard._UNKNOWN`` if it hasn't been matched yet (no ROM reading)."""
        return self._match.get(item.id, self._UNKNOWN)

    def _hi_file(self, item) -> Path | None:
        for s in self.store.other_saves(item.console, item.target):
            if s.path.suffix == ".hi":
                return s.path
        return None

    def read(self, item, recipe: Recipe) -> tuple[list[Entry], float]:
        """(game-table entries from every save, newest save time); also files the
        current score of each save into the ScoreBook (once per save)."""
        table: list[Entry] = []
        newest = 0.0
        if recipe.source == "vpreg":
            path = vpreg_path(item)
            try:
                newest = path.stat().st_mtime
            except OSError:
                return table, newest
            return vpreg_entries(read_vpreg(path), recipe), newest
        if recipe.source == "hi":
            hi = self._hi_file(item)
            if hi is not None:
                try:
                    table = table_entries(hi.read_bytes(), recipe)
                    newest = hi.stat().st_mtime
                except OSError:
                    pass
            return table, newest
        changed = False
        for slot in self.store.slots(item.console, item.target):
            mem = state_memory(slot.path, item.console)
            if mem is None:
                continue
            newest = max(newest, slot.saved_at)
            for e in table_entries(mem, recipe):
                if not any(t.score == e.score and t.name == e.name for t in table):
                    table.append(e)
            for cur in current_entries(mem, recipe):
                cur.when = slot.saved_at
                changed |= self.book.record(item.id, cur, ScoreBook.src_key(slot.path),
                                            initials=getattr(slot, "initials", "") or "")
        if changed:
            self.book.save()
        return table, newest

    @staticmethod
    def group_key(item, recipe: Recipe) -> str:
        """Board entry id: one per game (several ROM files of the same game merge).
        VPX: one per table folder (versions of a table keep separate lists)."""
        if item.console == "vpx":
            return item.id
        return f"{item.console}:{recipe.key}"

    def _has_saves(self, item) -> bool:
        if item.console == "arcade":
            return self._hi_file(item) is not None
        if item.console == "vpx":
            return vpreg_path(item).is_file()
        return bool(self.store.slots(item.console, item.target))

    def refresh(self, items, entries: int = 5, order: str = "recent") -> list[BoardGame]:
        """Rebuild the board. Only games with saves are looked at (so ROM checksums
        are computed for a handful of files, not the whole library)."""
        groups: dict[str, dict] = {}
        for it in items:
            if it.console not in ("nes", "snes", "arcade", "vpx") or not self._has_saves(it):
                continue
            r = self.recipe_for(it)
            if r is None:
                continue
            key = self.group_key(it, r)
            if key in self.book.hidden or it.id in self.book.hidden:
                continue
            try:
                table, newest = self.read(it, r)
            except Exception:  # noqa: BLE001
                log.exception("score read failed for %s", it.title)
                continue
            g = groups.setdefault(key, {"recipe": r, "item": it, "table": [], "recs": [],
                                        "newest": 0.0})
            for e in table:
                if not any(t.score == e.score and t.name == e.name for t in g["table"]):
                    g["table"].append(e)
            g["recs"] += self.book.entries(it.id)
            g["newest"] = max(g["newest"], newest)
        games = []
        for key, g in groups.items():
            top = merge(g["table"], g["recs"], entries)
            if not top:
                continue
            it, r = g["item"], g["recipe"]
            newest = max([g["newest"]] + [e.when for e in top])
            games.append(BoardGame(key, it.title if it.console == "vpx" else r.title,
                                   (it.metadata or {}).get("console_title", it.console),
                                   top, r.level_label, newest))
        if order == "az":
            games.sort(key=lambda g: (g.title.lower(), g.console_title))
        elif order == "score":
            games.sort(key=lambda g: g.entries[0].score, reverse=True)
        else:
            games.sort(key=lambda g: g.last_played, reverse=True)
        self.games = games
        return games

    def before_launch(self, item) -> None:
        """Before a game: remember a VPX table's high-score list, so the entries
        added during the game can be found afterwards (None = no list yet)."""
        if item.console != "vpx":
            return
        self._match.pop(item.id, None)      # the table may have saved new keys
        r = self.recipe_for(item)
        path = vpreg_path(item)
        self._before[item.id] = (vpreg_entries(read_vpreg(path), r)
                                 if r is not None and path.is_file() else None)

    def _record_vpx(self, item) -> bool:
        """After a VPX game: file each entry the game added to the table's list,
        with the name typed into the table. A table seen for the first time (no
        list before the game) is only read: its default entries aren't scores."""
        before = self._before.pop(item.id, None)
        self._match.pop(item.id, None)
        r = self.recipe_for(item)
        path = vpreg_path(item)
        if r is None or before is None or not path.is_file():
            return False
        added = False
        src = ScoreBook.src_key(path)
        now = time.time()
        for i, e in enumerate(new_entries(before, vpreg_entries(read_vpreg(path), r))):
            if self.book.record(item.id, Entry(e.score, when=now, origin="arcadia"),
                                f"{src}#{i}", initials=e.name):
                added = True
                log.info("scoreboard: %s — %s scored %s", item.title, e.name or "?",
                         f"{e.score:,}")
        if added:
            self.book.save()
        return added

    def record_quit(self, item, slot) -> bool:
        """After a game: file the score from the save just written (if any)."""
        if item.console == "vpx":
            return self._record_vpx(item)
        r = self.recipe_for(item)
        if r is None or not r.scores or slot is None:
            return False
        mem = state_memory(slot.path, item.console)
        if mem is None:
            return False
        added = False
        for cur in current_entries(mem, r):
            cur.when = time.time()
            if self.book.record(item.id, cur, ScoreBook.src_key(slot.path),
                                initials=getattr(slot, "initials", "") or ""):
                added = True
                log.info("scoreboard: %s player %d scored %s", item.title, cur.player,
                         f"{cur.score:,}")
        if added:
            self.book.save()
        return added
