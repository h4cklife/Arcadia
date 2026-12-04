#!/usr/bin/env python3
"""Sort the ROM library into categories (writes config/categories.toml).

No ROM file is moved: each game gets a category *pointer* by content id.

Order of precedence for each game:
  1. ``manual`` — anything you set in the UI (F5) is never overwritten;
  2. ``db``     — MAME catver.ini (arcade, by romset) or libretro-database genre
                  dats (NES/SNES/N64/2600, by ROM checksum, then by title), or
                  the built-in list of games Arcadia's installers add (BUNDLED);
  3. ``guess``  — scripts/category_guesses.toml (titles the databases miss);
  otherwise the game stays Uncategorized. Guessed + uncategorized games are
  listed for review in F4 Config.

The databases are public files from GitHub, cached in ~/.cache/arcadia/catdb
(``--refresh`` re-downloads). Re-run any time you add ROMs.

Usage:  .venv/bin/python scripts/categorize.py [--dry-run] [--refresh]
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from arcadia.common import catdb, config, emulators  # noqa: E402
from arcadia.common.dbfetch import (  # noqa: E402
    DEFAULT_DIR, MAME2003_METADATA, fetch, metadat_url)
from arcadia.common.categories import CATEGORIES, load_categories  # noqa: E402
from arcadia.ui.content_scan import scan_all  # noqa: E402

# Games Arcadia's own installers add (scripts/fetch_pc_games.py and
# fetch_free_games.py): no genre database lists them, so they're known here.
BUNDLED: dict[str, str] = {
    "rom:pc:doom1": "Shooter",
    "rom:pc:freedoom1": "Shooter",
    "rom:pc:freedoom2": "Shooter",
    "rom:pc:Wolfenstein 3D (Shareware)": "Shooter",
    "rom:pc:Quake (Shareware)": "Shooter",
    "rom:freeware:Cave Story": "Platformer",
    "rom:freeware:Rick Dangerous": "Platformer",
    "rom:freeware:Dinothawr": "Puzzle",
    "rom:freeware:Mr. Boom": "Action",
}


def load_guesses(path: Path) -> dict[str, str]:
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return {k: v for k, v in raw.get("guess", {}).items() if v in CATEGORIES}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    ap.add_argument("--refresh", action="store_true", help="re-download the databases")
    ap.add_argument("--db-dir", default=DEFAULT_DIR)
    args = ap.parse_args(argv)

    cfg = config.load()
    emu = emulators.load(cfg.emulators_path)
    scanned = scan_all(cfg, emu)
    items = [*scanned["Roms"], *scanned["Games"]]
    cats = load_categories(cfg.root / "config" / "categories.toml")
    guesses = load_guesses(ROOT / "scripts" / "category_guesses.toml")

    db_dir = Path(args.db_dir).expanduser()
    print(f"databases: {db_dir}")
    dbs: dict[str, catdb.ConsoleDB] = {}
    for console, system in catdb.DAT_SYSTEMS.items():
        p = fetch(metadat_url("genre", system), db_dir / f"{system}.dat", args.refresh)
        if p:
            dbs[console] = catdb.ConsoleDB(catdb.parse_dat(p.read_text(errors="ignore")))
    cv = fetch(MAME2003_METADATA.format(name="catver.ini"), db_dir / "catver.ini",
               args.refresh)
    catver = catdb.parse_catver(cv.read_text(errors="ignore")) if cv else {}

    tally: Counter = Counter()
    for it in items:
        if cats.source_of(it.id) == "manual":
            tally["manual (kept)"] += 1
            continue
        found = None
        if it.console == "arcade":
            v = catver.get(Path(it.target).stem.lower())
            if v:
                found = (catdb.map_catver(v), "db", "catver")
        elif it.console in dbs:
            m = dbs[it.console].match(catdb.rom_crcs(it.target, it.console), it.title)
            if m:
                found = (m[0], "db", m[2])
        if found is None and it.id in BUNDLED:
            found = (BUNDLED[it.id], "db", "bundled")
        if found is None and it.id in guesses:
            found = (guesses[it.id], "guess", "title guess")
        if found is None:
            tally["uncategorized"] += 1
            cats.games.pop(it.id, None)
            continue
        cats.set(it.id, found[0], found[1])
        tally[f"{found[1]} ({found[2]})"] += 1

    print(f"\n{len(items)} games:")
    for k, n in sorted(tally.items()):
        print(f"  {n:5d}  {k}")
    per_cat = Counter(cats.category_of(i.id) for i in items)
    print("\nper category:")
    for c, n in sorted(per_cat.items(), key=lambda t: -t[1]):
        print(f"  {n:5d}  {c}")
    review = cats.needs_review()
    print(f"\n{len(review)} guessed by title — review them in F4 Config "
          "(or edit per game with F5).")
    if args.dry_run:
        print("\n(dry run: nothing written)")
        return 0
    cats.save()
    print(f"\nwrote {cats.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
