#!/usr/bin/env python3
"""Install free games that need no purchase:

  arcade    Classic coin-op games whose owners released the original ROMs for
            free, NON-COMMERCIAL use, downloaded from mamedev.org (the only site
            allowed to distribute them) into Roms/arcade/. You must accept those
            terms: pass --accept-mame-terms, or answer the question when asked.
            Only sets that run in Arcadia's arcade engine (mame2003_plus) are
            listed — Looping, Alien Arena and Top Gunner are not.
  freeware  Freeware games with their own libretro engine, from the libretro
            buildbot, into Roms/freeware/: Cave Story (NXEngine), Dinothawr,
            Rick Dangerous (XRick), and Mr. Boom (built into its engine; a small
            placeholder file launches it).

Quake (shareware) is installed by scripts/fetch_pc_games.py into PC Games.

Every download is checked (SHA-256 for the arcade sets; the main game file's
MD5 for the freeware games) before anything is written. Idempotent: games
already present are left alone, so re-running is safe.
"""

from __future__ import annotations

import argparse
import io
import sys
import zipfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_pc_games import (Result, VerifyError, _write, fetch, md5,  # noqa: E402
                            sha256)

MAME_ROMS = "https://www.mamedev.org/roms/{set}/{set}.zip"
MAME_TERMS = ("These arcade ROM images are released by their owners for FREE, "
              "NON-COMMERCIAL use only (https://www.mamedev.org/roms/).")

# romset -> (title, sha256 of mamedev.org's zip)
ARCADE_SETS: dict[str, tuple[str, str]] = {
    "robby": ("Robby Roto", "d3f7ae3afeeedb7d2476ea05e326a6a6f6e851c969f07a1de36133fcb4d0a8d8"),
    "gridlee": ("Gridlee", "df977ceba0ae1c8d0ecf489ae8423390ff5c7c76ce95f5ee6ba9bc892b18056e"),
    "supertnk": ("Super Tank", "c24002ca4e4a63ffe11f45cc96bed4441c2a95930bff79da413fd6197eca31c0"),
    "circus": ("Circus", "27d3952dba171d50ef63a7a651e063f83830d2e07e4799dadcc5c42e0371d424"),
    "robotbwl": ("Robot Bowl", "4d8c93fc2837a7b3335082c4c15e55f62b19965669031309459738f25bf92ea6"),
    "carpolo": ("Car Polo", "cde6077be7cf552f2147181a3ef858ee261b0adce47198cadd16d33dedaa928f"),
    "sidetrac": ("Side Trak", "2ac03e47d67db378166b18ec3a7eaf40c3791a780a44042f80d24e9141a3f228"),
    "ripcord": ("Rip Cord", "bc89a9c731745b1a04c21541c28d383be96332498a6dfdd29a44f4225e04d006"),
    "fireone": ("Fire One", "2fd017b91d75d3c364510b639dc3d660b5697b4ab50de5fa19ba2bbf481736ff"),
    "crash": ("Crash", "6267cd9e38b065137f4b1eaa99a24110488629c4bf31dd490d42215430f21d0e"),
    "starfire": ("Star Fire", "5ede6d40e3b577a810f5c02a98de2683b3c3e8d12c7fa46e12014d6e5197a408"),
    "targ": ("Targ", "a24eb4fec6487c8d09ac44d87a4fefb1b453b8eb1ca5fdeb1dd73b98eaf272e3"),
    "spectar": ("Spectar", "222e4fb639571ffb0d73f4ad19376211ecfe9798067826b20e4b1790886705ba"),
    "hardhat": ("Hard Hat", "6bb042c5a45ff1d60b4115d0ecfd58eef3e060b3c7a83670c3b197d9312fc9a4"),
    "victory": ("Victory", "2d67a07e65b0052921858f78f7086ea95fc0928b62cb418f9ec67177fd2c2db3"),
    "teetert": ("Teeter Torture", "6bc87b12deaec9b528513ccba37bca1fc04236b97725190b5463942d5046b2b6"),
    "fax": ("FAX", "52ff9720e9a85acafa07c1d6dc1cd167b6596fd20133b86e5489f4ed3e7380f1"),
}

_ASSETS = "https://buildbot.libretro.com/assets/cores"
# folder name -> (zip url, folder inside the zip, file to verify, its md5,
#                 launch name: rename the verified file to this, or None)
FREEWARE: dict[str, tuple[str, str, str, str, str | None]] = {
    "Cave Story": (f"{_ASSETS}/Cave%20Story/Cave%20Story%20%28En%29.zip", "Cave Story (en)",
                   "Doukutsu.exe", "38695d3d69d7a0ada8178072dad4c58b", None),
    "Dinothawr": (f"{_ASSETS}/Dinothawr/Dinothawr.zip", "dinothawr",
                  "dinothawr.game", "a8db0d14628759a5ebafb420e05105bf", None),
    "Rick Dangerous": (f"{_ASSETS}/Rick%20Dangerous/Rick%20Dangerous.zip", "Rick Dangerous",
                       "data.zip", "a471e64e9f69afbe59c10cc94ed1b184", "Rick Dangerous.zip"),
}
MRBOOM_FILE = "Mr. Boom.desktop"
MRBOOM_TEXT = ("[Desktop Entry]\nType=Game\nName=Mr. Boom\n"
               "Comment=Launches the Mr.Boom libretro core (the game is built in)\n")


# -- pure helpers (unit-tested) ---------------------------------------------------
def folder_files(data: bytes, prefix: str) -> dict[str, bytes]:
    """Files under ``prefix/`` in a zip, keyed by their path below it. Refuses
    absolute paths and ``..`` (nothing may land outside the game folder)."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            path = PurePosixPath(info.filename)
            if path.is_absolute() or ".." in path.parts:
                raise VerifyError(f"unsafe path in archive: {info.filename}")
            if path.parts and path.parts[0].lower() == prefix.lower() and len(path.parts) > 1:
                out[str(PurePosixPath(*path.parts[1:]))] = z.read(info)
    if not out:
        raise VerifyError(f"{prefix}/ not in archive")
    return out


def check_arcade(romset: str, data: bytes) -> None:
    if sha256(data) != ARCADE_SETS[romset][1]:
        raise VerifyError(f"{romset}.zip checksum mismatch")


# -- installers ---------------------------------------------------------------------
def install_arcade(dest: Path, sets=None, get=fetch) -> list[Result]:
    out = []
    for romset in sets or ARCADE_SETS:
        title = ARCADE_SETS[romset][0]
        target = dest / f"{romset}.zip"
        if target.is_file():
            out.append(Result(title, "exists"))
            continue
        try:
            data = get(MAME_ROMS.format(set=romset))
            check_arcade(romset, data)
            _write(target, data)
            out.append(Result(title, "installed", f"mamedev.org {romset}.zip"))
        except Exception as exc:  # noqa: BLE001 - report each set, carry on
            out.append(Result(title, "FAILED", str(exc)))
    return out


def install_freeware_game(dest: Path, name: str, get=fetch) -> Result:
    url, prefix, key, want, launch = FREEWARE[name]
    folder = dest / name
    final_key = folder / (launch or key)
    if final_key.is_file():
        return Result(name, "exists")
    files = folder_files(get(url), prefix)
    body = next((b for p, b in files.items() if p.lower() == key.lower()), None)
    if body is None:
        raise VerifyError(f"{key} not in archive")
    if md5(body) != want:
        raise VerifyError(f"{key} checksum mismatch")
    for rel, data in files.items():
        if launch and rel.lower() == key.lower():
            rel = launch                 # unique launch name -> its own save files
        _write(folder / rel, data)
    return Result(name, "installed", "libretro buildbot (verified)")


def install_mrboom(dest: Path) -> Result:
    target = dest / MRBOOM_FILE
    if target.is_file():
        return Result("Mr. Boom", "exists")
    _write(target, MRBOOM_TEXT.encode())
    return Result("Mr. Boom", "installed", "placeholder for the Mr.Boom engine")


def install_freeware(dest: Path, get=fetch) -> list[Result]:
    out = []
    for name in FREEWARE:
        try:
            out.append(install_freeware_game(dest, name, get))
        except Exception as exc:  # noqa: BLE001
            out.append(Result(name, "FAILED", str(exc)))
    out.append(install_mrboom(dest))
    return out


def default_roms_dir() -> Path:
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "src"))
    from arcadia.common import config as cfgmod
    return cfgmod.load(root=root).roms_dir


def accepted(flag: bool, ask=input) -> bool:
    """MAME's non-commercial terms: the flag, else ask (no terminal = no)."""
    if flag:
        return True
    if not sys.stdin.isatty():
        return False
    print(MAME_TERMS)
    try:
        return ask("Use them only non-commercially? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--roms", help="Roms folder (default: Arcadia's roms_dir)")
    ap.add_argument("--only", nargs="*", choices=["arcade", "freeware"],
                    help="install just these parts")
    ap.add_argument("--accept-mame-terms", action="store_true",
                    help="accept the free, non-commercial terms of the arcade ROMs")
    args = ap.parse_args(argv)
    roms = Path(args.roms).expanduser() if args.roms else default_roms_dir()
    parts = args.only or ["arcade", "freeware"]
    rc = 0
    for part in parts:
        if part == "arcade":
            if not accepted(args.accept_mame_terms):
                print("  [skipped  ] free arcade ROMs (terms not accepted; "
                      "re-run with --accept-mame-terms)")
                continue
            results = install_arcade(roms / "arcade")
        else:
            results = install_freeware(roms / "freeware")
        for r in results:
            rc |= r.status == "FAILED"
            extra = f"  ({r.detail})" if r.detail else ""
            print(f"  [{r.status:9}] {r.name}{extra}")
    print(f"roms: {roms}")
    return int(rc)


if __name__ == "__main__":
    raise SystemExit(main())
