#!/usr/bin/env python3
"""Regenerate the RetroArch input overlay from config/emulator_input.toml.

The Controls screen writes both files when you rebind in the UI; run this if you
hand-edit config/emulator_input.toml instead. The overlay is applied to every
ROM launch via RetroArch's --appendconfig, so your retroarch.cfg is untouched.

    python scripts/gen_emulator_overlay.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from arcadia.common.config import load  # noqa: E402
from arcadia.common.emulators import load as load_emu  # noqa: E402
from arcadia.hw.emulator_input import (  # noqa: E402
    load_emulator_input, to_retroarch_cfg, write_overlay,
)


def main(argv: list[str] | None = None) -> int:
    cfg = load(argv[0] if argv else None)
    source = cfg.root / "config" / "emulator_input.toml"
    overlay = Path(load_emu(cfg.emulators_path).defaults.appendconfig)

    imap = load_emulator_input(source)
    write_overlay(imap, overlay)
    print(f"source : {source}{'' if source.is_file() else '  (missing -> defaults)'}")
    print(f"overlay: {overlay}")
    print("--- overlay ---")
    print(to_retroarch_cfg(imap), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
