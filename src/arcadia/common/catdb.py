"""Game-database matching for categories (pure functions; no network here).

Sources (public, downloaded by ``scripts/categorize.py``):
  * libretro-database ``metadat/genre/<System>.dat`` — clrmamepro entries with a
    ``comment`` (game name), ``genre`` and ROM ``crc``. Matched by checksum (works
    even when the file is renamed), then by normalized title.
  * MAME 2003-Plus ``metadata/catver.ini`` — ``romset=Category / Subcategory``,
    matched exactly by the arcade zip's romset name.

Checksums follow the databases' conventions: NES without the 16-byte iNES header,
SNES without a 512-byte copier header, N64 in big-endian (.z64) byte order, and
each member of a .zip.
"""

from __future__ import annotations

import re
import zlib
import zipfile
from pathlib import Path

# libretro genre -> Arcadia category
CONSOLE_GENRES = {
    "Action": "Action",
    "Platform": "Platformer",
    "Shooter": "Shooter", "Shoot'em Up": "Shooter", "Lightgun Shooter": "Shooter",
    "Puzzle": "Puzzle", "Thinking": "Puzzle",
    "Sports": "Sports", "Sports with Animals": "Sports",
    "Hunting and Fishing": "Sports",
    "Racing": "Racing",
    "Fighting": "Fighting",
    "Beat'em Up": "Beat 'em up",
    "Role-playing (RPG)": "RPG",
    "Adventure": "Adventure",
    "Strategy": "Strategy", "Simulation": "Strategy",
    "Pinball": "Pinball",
    "Board": "Board & Card", "Card": "Board & Card", "Gambling": "Board & Card",
    "Quiz": "Board & Card",
}

# Console key -> libretro-database system name
DAT_SYSTEMS = {
    "nes": "Nintendo - Nintendo Entertainment System",
    "snes": "Nintendo - Super Nintendo Entertainment System",
    "n64": "Nintendo - Nintendo 64",
    "atari2600": "Atari - 2600",
}

_GAME_RE = re.compile(r"game\s*\((.*?)\n\)", re.S)
_FIELD_RE = re.compile(r'^\s*(comment|name|genre)\s+"([^"]*)"', re.M)
_CRC_RE = re.compile(r"\bcrc\s+([0-9A-Fa-f]{8})")


def parse_dat(text: str) -> list[tuple[str, str, list[str]]]:
    """``[(game name, genre, [crc, ...])]`` from a libretro genre .dat."""
    out = []
    for block in _GAME_RE.findall(text):
        fields = dict(_FIELD_RE.findall(block))
        genre = fields.get("genre", "")
        name = fields.get("comment") or fields.get("name", "")
        crcs = [c.upper() for c in _CRC_RE.findall(block)]
        if genre and (name or crcs):
            out.append((name, genre, crcs))
    return out


def parse_catver(text: str) -> dict[str, str]:
    """``{romset: "Category / Sub"}`` from the [Category] section of catver.ini."""
    out: dict[str, str] = {}
    section = ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("["):
            section = line.strip("[]").lower()
            continue
        if section in ("", "category") and "=" in line:
            key, _, val = line.partition("=")
            out[key.strip().lower()] = val.strip()
    return out


def map_console_genre(genre: str) -> str:
    return CONSOLE_GENRES.get(genre.strip(), "Other")


def map_catver(value: str) -> str:
    v = value.replace("* Mature *", "").strip()
    main, _, sub = (p.strip() for p in v.partition("/"))
    if main == "Platform":
        if sub.startswith("Fighter"):
            return "Beat 'em up"
        if sub.startswith("Shooter"):
            return "Shooter"
        return "Platformer"
    if main == "Arcade" and sub.startswith("Pinball"):
        return "Pinball"
    return {
        "Shooter": "Shooter", "Fighter": "Fighting", "Sports": "Sports",
        "Maze": "Maze", "Puzzle": "Puzzle", "Driving": "Racing",
        "Tabletop": "Board & Card", "Quiz": "Board & Card", "Casino": "Board & Card",
        "Slot Machine": "Board & Card", "Medal Game": "Board & Card",
        "Ball & Paddle": "Action", "Climbing": "Platformer", "Whac-A-Mole": "Action",
    }.get(main, "Other")


# -- titles ------------------------------------------------------------------
_TAGS = re.compile(r"[\(\[][^\)\]]*[\)\]]")


_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7",
          "viii": "8"}
_WORDS = {"brothers": "bros", "bros": "bros", "and": "and", "n": "and"}


def normalize_title(title: str) -> str:
    """'Super Mario Bros. 3 (USA) (Rev 1)' and 'super_mario_brothers3' ->
    'supermariobros3'. Roman numerals become digits ('II' -> '2')."""
    t = _TAGS.sub(" ", title).lower().replace("&", " and ").replace("_", " ")
    t = re.sub(r"^the\s+|,\s*the\b", " ", t)
    t = re.sub(r"(?<=[a-z])(?=\d)", " ", t)          # 'brothers3' -> 'brothers 3'
    words = re.findall(r"[a-z0-9']+", t)
    out = []
    for w in words:
        w = w.replace("'", "")
        out.append(_ROMAN.get(w, _WORDS.get(w, w)) if len(out) else _WORDS.get(w, w))
    return "".join(out)


def title_keys(name: str) -> list[str]:
    """Lookup keys for a database name: the full title and the title without its
    subtitle ('Castlevania II - Simon's Quest' -> also 'castlevania2')."""
    keys = [normalize_title(name)]
    base = re.split(r"\s+-\s+|:\s+", _TAGS.sub(" ", name), maxsplit=1)[0]
    keys.append(normalize_title(base))
    return [k for k in dict.fromkeys(keys) if k]


# -- checksums -----------------------------------------------------------------
def _crc(data: bytes) -> str:
    return f"{zlib.crc32(data) & 0xFFFFFFFF:08X}"


def _variants(data: bytes, console: str) -> list[bytes]:
    out = [data]
    if console == "nes" and data[:4] == b"NES\x1a" and len(data) > 16:
        out.append(data[16:])
    elif console == "snes" and len(data) % 1024 == 512:
        out.append(data[512:])
    elif console == "n64" and len(data) >= 4:
        magic = data[:4]
        if magic == b"\x37\x80\x40\x12":          # .v64 (byte-swapped)
            b = bytearray(data)
            b[0::2], b[1::2] = data[1::2], data[0::2]
            out.append(bytes(b))
        elif magic == b"\x40\x12\x37\x80":        # .n64 (little-endian words)
            b = bytearray(data)
            for i in range(4):
                b[i::4] = data[3 - i::4]
            out.append(bytes(b))
    return out


def rom_crcs(path: str | Path, console: str, max_bytes: int = 96 * 1024 * 1024) -> set[str]:
    """Every CRC this ROM could be listed under (header-stripped, byte-order fixed,
    zip members)."""
    p = Path(path)
    crcs: set[str] = set()
    try:
        if p.suffix.lower() == ".zip":
            with zipfile.ZipFile(p) as z:
                for info in z.infolist():
                    crcs.add(f"{info.CRC:08X}")
                    if info.file_size <= max_bytes and console in ("nes", "snes", "n64"):
                        for v in _variants(z.read(info), console)[1:]:
                            crcs.add(_crc(v))
            return crcs
        if p.stat().st_size > max_bytes:
            return crcs
        data = p.read_bytes()
    except (OSError, zipfile.BadZipFile):
        return crcs
    for v in _variants(data, console):
        crcs.add(_crc(v))
    return crcs


class ConsoleDB:
    """Lookup for one console's genre dat: by CRC first, then by title."""

    def __init__(self, entries: list[tuple[str, str, list[str]]]):
        self.by_crc: dict[str, tuple[str, str]] = {}
        self.by_title: dict[str, tuple[str, str]] = {}
        for name, genre, crcs in entries:
            for c in crcs:
                self.by_crc.setdefault(c, (name, genre))
            for key in title_keys(name):
                self.by_title.setdefault(key, (name, genre))

    def match(self, crcs: set[str], title: str) -> tuple[str, str, str] | None:
        """``(category, matched game name, how)`` or None."""
        for c in crcs:
            if c in self.by_crc:
                name, genre = self.by_crc[c]
                return map_console_genre(genre), name, "crc"
        hit = self.by_title.get(normalize_title(title))
        if hit:
            return map_console_genre(hit[1]), hit[0], "title"
        return None
