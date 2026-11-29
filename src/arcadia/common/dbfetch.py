"""Download-and-cache helper for the public game databases (categories, game info).

Only public files are fetched (GitHub raw URLs) with a generic User-Agent;
nothing about the cabinet or its owner is sent.
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from pathlib import Path

UA = {"User-Agent": "arcadia-categorize"}
DEFAULT_DIR = "~/.cache/arcadia/catdb"
LIBRETRO_METADAT = ("https://raw.githubusercontent.com/libretro/libretro-database/"
                    "master/metadat/{folder}/{system}.dat")
MAME2003_METADATA = ("https://raw.githubusercontent.com/libretro/mame2003-plus-libretro/"
                     "master/metadata/{name}")


def metadat_url(folder: str, system: str) -> str:
    return LIBRETRO_METADAT.format(folder=folder, system=urllib.parse.quote(system))


def fetch(url: str, dest: Path, refresh: bool = False, log=print) -> Path | None:
    """Return ``dest`` (downloading it unless cached). On a network error, falls back
    to an existing cached copy, else None."""
    if dest.is_file() and not refresh:
        return dest
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
    except OSError as exc:
        log(f"  ! could not download {url}: {exc}")
        return dest if dest.is_file() else None
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest
