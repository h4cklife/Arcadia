#!/usr/bin/env python3
"""Install Visual Pinball X (standalone, Linux x64) for Arcadia's "Visual Pinball"
system.

Downloads pinned VPX releases from GitHub, checks each against a SHA-256 and
unpacks it into ``Emulators/vpinball-<renderer>/`` (git-ignored). Two builds of
the same release, switchable in F4 (Visual Pinball > Renderer):

  * bgfx (default) — can show a table's backglass on its own (second) screen;
  * gl             — OpenGL; draws the backglass inside the playfield only.

Idempotent: a build that's already installed is left alone. Tables go in
``Roms/vpx/<Table>/`` (one folder per table, with its .vpx); none are bundled.

    python3 scripts/fetch_vpinball.py                 # both builds
    python3 scripts/fetch_vpinball.py --renderer gl   # just one
"""

from __future__ import annotations

import argparse
import io
import platform
import shutil
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_pc_games import Result, VerifyError, fetch, sha256  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
VERSION = "10.8.1-5436-af26b2d93"
_BASE = f"https://github.com/vpinball/vpinball/releases/download/v{VERSION}/"

# renderer: (label, folder under Emulators/, program, download URL, SHA-256)
BUILDS: dict[str, tuple[str, str, str, str, str]] = {
    "bgfx": ("BGFX", "vpinball-bgfx", "VPinballX_BGFX",
             _BASE + f"VPinballX_BGFX-{VERSION}-linux-x64-Release.tar.gz",
             "9d3f9793b0c8ebc3e53cea42e9963beeb5305a259f830d87cab9f1cda6c81a5d"),
    "gl": ("OpenGL", "vpinball-gl", "VPinballX_GL",
           _BASE + f"VPinballX_GL-{VERSION}-linux-x64-Release.tar.gz",
           "9096937abb1a5dd22dc46782db6779d638d8e3c2fac533184d87699c62ad5a33"),
}


def safe_extract(data: bytes, dest: Path) -> None:
    """Unpack a .tar.gz into ``dest``; refuses absolute paths, ``..`` and links
    that point outside it (tarfile's "data" filter)."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar.getmembers():
            if m.name.startswith("/") or ".." in Path(m.name).parts:
                raise VerifyError(f"unsafe path in archive: {m.name!r}")
        tar.extractall(dest, filter="data")


def install_build(renderer: str, emulators_dir: Path, get=fetch) -> Result:
    label, folder, program, url, digest = BUILDS[renderer]
    name = f"Visual Pinball X {VERSION.split('-')[0]} ({label})"
    dest = emulators_dir / folder
    if (dest / program).is_file():
        return Result(name, "exists", str(dest))
    if platform.machine().lower() not in ("x86_64", "amd64"):
        return Result(name, "FAILED", f"no Linux build for {platform.machine()} "
                                      "(x86_64 only)")
    data = get(url)
    if sha256(data) != digest:
        raise VerifyError(f"{name}: checksum mismatch")
    tmp = dest.with_name(dest.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        safe_extract(data, tmp)
        if not (tmp / program).is_file():
            raise VerifyError(f"{name}: {program} missing from the archive")
        (tmp / program).chmod(0o755)
        if dest.exists():
            shutil.rmtree(dest)
        tmp.rename(dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return Result(name, "installed", str(dest))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--renderer", choices=[*BUILDS, "all"], default="all",
                    help="which build to install (default: all)")
    ap.add_argument("--emulators-dir", help="default: <Arcadia>/Emulators")
    args = ap.parse_args(argv)
    emulators_dir = (Path(args.emulators_dir).expanduser() if args.emulators_dir
                     else ROOT / "Emulators")
    (ROOT / "Roms" / "vpx").mkdir(parents=True, exist_ok=True)
    rc = 0
    for renderer in (BUILDS if args.renderer == "all" else [args.renderer]):
        try:
            r = install_build(renderer, emulators_dir)
        except Exception as exc:  # noqa: BLE001 - report, non-zero exit
            r = Result(f"Visual Pinball X ({BUILDS[renderer][0]})", "FAILED", str(exc))
        if r.status == "FAILED":
            rc = 1
        extra = f"  ({r.detail})" if r.detail else ""
        print(f"  [{r.status:9}] {r.name}{extra}")
    print(f"tables: {ROOT / 'Roms' / 'vpx'}/<Table name>/<Table name>.vpx")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
