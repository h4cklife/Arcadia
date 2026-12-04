#!/usr/bin/env python3
"""Fetch libretro cores that aren't packaged in apt, from the nightly buildbot.

NES (nestopia), SNES (snes9x) and Genesis (genesis_plus_gx) ship as Debian/Ubuntu/
Kali/Raspberry Pi OS apt packages. N64, Atari 2600, Arcade and the PC Games
engines (prboom, ecwolf, dosbox_pure) do not, so we pull them from https://buildbot.libretro.com into ~/.config/retroarch/cores/.

Arch-aware (x86_64 laptop or arm64 Raspberry Pi) and idempotent — a core already
present is left alone. Pure helpers (``arch_slug`` / ``buildbot_url``) so the
logic is unit-testable without hitting the network.
"""

from __future__ import annotations

import argparse
import io
import os
import platform
import sys
import urllib.request
import zipfile
from pathlib import Path

# Cores we need that are not in apt.
DEFAULT_CORES: tuple[str, ...] = (
    "mupen64plus_next", "stella", "mame2003_plus",
    # PC Games: Doom (PrBoom), Wolfenstein 3D (ECWolf), other DOS games
    "prboom", "ecwolf", "dosbox_pure",
    # Quake (TyrQuake) in PC Games; Freeware Games: Cave Story, Dinothawr,
    # Rick Dangerous, Mr. Boom
    "tyrquake", "nxengine", "dinothawr", "xrick", "mrboom",
)

# uname machine -> libretro buildbot arch directory.
_ARCH_SLUG = {
    "x86_64": "x86_64", "amd64": "x86_64",
    "aarch64": "arm64", "arm64": "arm64",
}


def arch_slug(machine: str | None = None) -> str:
    m = (machine or platform.machine()).lower()
    if m not in _ARCH_SLUG:
        raise ValueError(
            f"unsupported arch {m!r} for buildbot cores; use RetroArch's "
            "Online Updater > Core Downloader instead")
    return _ARCH_SLUG[m]


def buildbot_url(core: str, arch: str) -> str:
    return (f"https://buildbot.libretro.com/nightly/linux/{arch}/latest/"
            f"{core}_libretro.so.zip")


def cores_dir() -> Path:
    return Path.home() / ".config" / "retroarch" / "cores"


def fetch_core(core: str, arch: str, dest: Path, timeout: int = 180) -> str:
    """Download+unzip one core. Returns 'exists' or 'installed'."""
    so = f"{core}_libretro.so"
    target = dest / so
    if target.is_file():
        return "exists"
    url = buildbot_url(core, arch)
    req = urllib.request.Request(url, headers={"User-Agent": "arcadia-installer"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        member = next(n for n in z.namelist() if n.endswith(".so"))
        with z.open(member) as src, open(target, "wb") as out:
            out.write(src.read())
    os.chmod(target, 0o755)
    return "installed"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cores", nargs="*", default=list(DEFAULT_CORES),
                    help="core base names (default: N64/Atari/arcade/PC/freeware)")
    ap.add_argument("--arch", default=None,
                    help="override detected arch (x86_64 / arm64)")
    ap.add_argument("--dest", default=None,
                    help="cores directory (default: ~/.config/retroarch/cores)")
    args = ap.parse_args(argv)

    try:
        arch = args.arch or arch_slug()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    dest = Path(args.dest).expanduser() if args.dest else cores_dir()
    dest.mkdir(parents=True, exist_ok=True)

    rc = 0
    for core in args.cores:
        try:
            status = fetch_core(core, arch, dest)
            print(f"  [{status:9}] {core}")
        except Exception as exc:  # noqa: BLE001
            print(f"  [FAILED   ] {core}: {exc}", file=sys.stderr)
            rc = 1
    print(f"cores dir: {dest}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
