#!/usr/bin/env python3
"""Populate assets/consoles/<key>.png with a console logo for each console (CLI).

Shares the Wikimedia Commons logic with arcadia.ui.artfetch. Tries each console's
candidate files; downloads one if its license is public domain, otherwise renders
a themed placeholder badge (no third-party marks).

    python scripts/fetch_console_art.py            # fetch PD logos + badges
    python scripts/fetch_console_art.py --badges-only   # offline, badges only
    python scripts/fetch_console_art.py --force    # overwrite existing files
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from arcadia.ui.art import CONSOLE_ART, save_badge  # noqa: E402
from arcadia.ui.artfetch import fetch_public_domain_logo  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch/generate console logos")
    parser.add_argument("--assets", default="assets")
    parser.add_argument("--badges-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    out = Path(args.assets) / "consoles"
    out.mkdir(parents=True, exist_ok=True)

    for key, spec in CONSOLE_ART.items():
        dest = out / f"{key}.png"
        if dest.exists() and not args.force:
            print(f"{key}: exists, skipping (use --force to replace)")
            continue
        lic = ""
        if not args.badges_only:
            lic = fetch_public_domain_logo(spec.get("wikimedia", []), dest)
        if lic:
            print(f"{key}: public-domain logo ({lic})")
        else:
            save_badge(str(dest), spec["label"], tuple(spec["color"]))
            print(f"{key}: themed badge")
    print(f"\nDone. Console art in {out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
