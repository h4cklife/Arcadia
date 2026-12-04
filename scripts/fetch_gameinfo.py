#!/usr/bin/env python3
"""Collect extra game details (year, publisher, developer, players, series, age
rating; arcade descriptions) into config/gameinfo.json for the menu's art panel.

Console games (NES/SNES/N64/2600): libretro-database ``metadat`` lists, matched by
ROM checksum then title (USA/World entries preferred). Arcade: MAME 2003-Plus
``mame2003-plus.xml`` + ``history.dat`` by romset. Downloads are public files,
cached in ~/.cache/arcadia/catdb (``--refresh`` re-downloads). Re-run any time
you add ROMs.

Usage:  .venv/bin/python scripts/fetch_gameinfo.py [--dry-run] [--refresh]
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from arcadia.common import catdb, config, emulators, gameinfo  # noqa: E402
from arcadia.common.dbfetch import (  # noqa: E402
    DEFAULT_DIR, MAME2003_METADATA, fetch, metadat_url)
from arcadia.ui.content_scan import scan_roms  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    ap.add_argument("--refresh", action="store_true", help="re-download the databases")
    ap.add_argument("--db-dir", default=DEFAULT_DIR)
    args = ap.parse_args(argv)

    cfg = config.load()
    emu = emulators.load(cfg.emulators_path)
    items = scan_roms(cfg, emu)
    db_dir = Path(args.db_dir).expanduser()
    print(f"databases: {db_dir}")

    # Console field databases: {console: {metadat folder: FieldDB}}
    consoles = {it.console for it in items}
    field_dbs: dict[str, dict[str, gameinfo.FieldDB]] = {}
    for console, system in catdb.DAT_SYSTEMS.items():
        if console not in consoles:
            continue
        field_dbs[console] = {}
        for folder, (field, _attr) in gameinfo.METADAT.items():
            p = fetch(metadat_url(folder, system), db_dir / folder / f"{system}.dat",
                      args.refresh)
            if p:
                entries = gameinfo.parse_field_dat(p.read_text(errors="ignore"), field)
                field_dbs[console][folder] = gameinfo.FieldDB(entries)

    arcade_sets = {Path(it.target).stem.lower() for it in items if it.console == "arcade"}
    mame, history = {}, {}
    if arcade_sets:
        xml = fetch(MAME2003_METADATA.format(name="mame2003-plus.xml"),
                    db_dir / "mame2003-plus.xml", args.refresh)
        hist = fetch(MAME2003_METADATA.format(name="history.dat"),
                     db_dir / "history.dat", args.refresh)
        if xml:
            mame = gameinfo.parse_mame_xml(xml, arcade_sets)
        if hist:
            history = gameinfo.parse_history(hist.read_text(errors="ignore"))

    infos: dict[str, gameinfo.GameInfo] = {}
    tally: Counter = Counter()
    have: Counter = Counter()
    for it in items:
        if it.console == "arcade":
            romset = Path(it.target).stem.lower()
            gi = mame.get(romset, gameinfo.GameInfo())
            gi.description = history.get(romset, "")
        elif it.console in ("pc", "freeware"):
            gi = gameinfo.pc_info(it)
        elif it.console in field_dbs:
            gi = gameinfo.console_info(field_dbs[it.console],
                                       catdb.rom_crcs(it.target, it.console), it.title)
        else:
            gi = gameinfo.GameInfo()
        if gi.is_empty():
            tally[f"{it.console}: no details"] += 1
            continue
        infos[it.id] = gi
        tally[f"{it.console}: matched"] += 1
        for f in (*gameinfo.FIELDS, "description"):
            if getattr(gi, f):
                have[f] += 1

    print(f"\n{len(items)} ROMs:")
    for k, n in sorted(tally.items()):
        print(f"  {n:5d}  {k}")
    print("\ngames with each detail:")
    for f in (*gameinfo.FIELDS, "description"):
        print(f"  {have[f]:5d}  {f}")
    if args.dry_run:
        print("\n(dry run: nothing written)")
        return 0
    out = cfg.root / "config" / "gameinfo.json"
    gameinfo.save_gameinfo(out, infos)
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
