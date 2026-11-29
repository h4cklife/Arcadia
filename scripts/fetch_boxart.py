#!/usr/bin/env python3
"""Auto-fetch ROM box art from the libretro-thumbnails project (CLI).

Shares its engine with the in-UI fetch screen (arcadia.ui.artfetch). For every
ROM under Roms/<console>/ with no local art, downloads a matching cover into
Roms/<console>/boxart/<stem>.png, matched by normalized title.

    python scripts/fetch_boxart.py                 # all consoles
    python scripts/fetch_boxart.py --console nes    # just one
    python scripts/fetch_boxart.py --dry-run        # show matches, no download
    python scripts/fetch_boxart.py --limit 50       # cap downloads per run
    python scripts/fetch_boxart.py --exact          # exact stem (skip fuzzy index)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from arcadia.common.config import load  # noqa: E402
from arcadia.ui.art import LIBRETRO_SYSTEMS, boxart_url  # noqa: E402
from arcadia.ui.artfetch import (  # noqa: E402
    FETCH_ROM_EXT, boxart_index, cover_url, download,
)
from arcadia.ui.content_scan import _find_boxart  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch ROM box art")
    parser.add_argument("--config")
    parser.add_argument("--console", help="only this console folder (e.g. nes)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="max downloads/run")
    parser.add_argument("--force", action="store_true",
                        help="re-download even if local art exists")
    parser.add_argument("--exact", action="store_true",
                        help="match by exact stem (skip the fuzzy index)")
    args = parser.parse_args(argv)

    cfg = load(args.config)
    if not cfg.roms_dir.is_dir():
        print(f"no Roms dir at {cfg.roms_dir}")
        return 1

    got = miss = skipped = 0
    for console_dir in sorted(p for p in cfg.roms_dir.iterdir() if p.is_dir()):
        console = console_dir.name
        if args.console and console != args.console:
            continue
        if console not in LIBRETRO_SYSTEMS:
            print(f"{console}: no libretro mapping, skipping")
            continue
        print(f"{console}:")
        index = None if args.exact else boxart_index(console)
        for f in sorted(console_dir.iterdir()):
            if not f.is_file() or f.suffix.lower() not in FETCH_ROM_EXT:
                continue
            if not args.force and _find_boxart(console_dir, f.stem):
                skipped += 1
                continue
            if args.limit and got >= args.limit:
                print(f"  (limit {args.limit} reached)")
                break
            url = cover_url(console, f.stem, index) if not args.exact \
                else boxart_url(console, f.stem)
            if not url:
                miss += 1
                continue
            if args.dry_run:
                print(f"    ? {f.stem} <- {url.rsplit('/', 1)[-1]}")
                continue
            if download(url, console_dir / "boxart" / f"{f.stem}.png"):
                got += 1
                print(f"    + {f.stem}")
            else:
                miss += 1

    print(f"\nDone. downloaded={got} missing={miss} already-had={skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
