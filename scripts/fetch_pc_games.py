#!/usr/bin/env python3
"""Install the free PC games (and the engine files they need) for Roms/pc/.

  * Doom — shareware episode 1 (doom1.wad v1.9). From the distro package
    ``doom-wad-shareware`` if installed (/usr/share/games/doom), else Debian's
    package file downloaded and unpacked here (no root needed).
  * Freedoom: Phase 1 + Phase 2 — free Doom-compatible games. From the distro
    package ``freedoom`` if installed, else the official GitHub release.
  * Wolfenstein 3D — shareware episode 1 (v1.4 .WL1 files), archive.org.
  * Quake — shareware episode 1 (pak0.pak v1.06), from the libretro buildbot,
    into Roms/pc/Quake (Shareware)/id1/ (TyrQuake needs the "id1" folder).
  * Engine support files into RetroArch's system folder: prboom.wad (PrBoom)
    and ecwolf.pk3 (ECWolf), from the libretro buildbot.

Every game file is checked against a known checksum (Debian's for the shareware
data) before it is installed. Idempotent: anything already present is left
alone, so re-running is safe. Full (purchased) games are never downloaded —
see README "PC Games" for adding them from GOG/Steam with innoextract.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import lzma
import os
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

UA = {"User-Agent": "arcadia-installer"}
SYSTEM_WADS = Path("/usr/share/games/doom")      # where the apt packages put them

DOOM1_MD5 = "f0cefca49926d00903cf57551d901abe"   # doom1.wad v1.9 (DoomWiki/Debian)
DOOM1_DEB = ("http://deb.debian.org/debian/pool/non-free/d/doom-wad-shareware/"
             "doom-wad-shareware_1.9.fixed-5_all.deb")

FREEDOOM_ZIP = ("https://github.com/freedoom/freedoom/releases/download/v0.13.0/"
                "freedoom-0.13.0.zip")
FREEDOOM_ZIP_SHA256 = "3f9b264f3e3ce503b4fb7f6bdcb1f419d93c7b546f4df3e874dd878db9688f59"

WOLF_FOLDER = "Wolfenstein 3D (Shareware)"
WOLF_ZIP = "https://archive.org/download/Wolfenstein3d/Wolfenstein3dV14sw.ZIP"
# Wolfenstein 3D v1.4 shareware data (Debian game-data-packager, data/wolf3d.yaml).
WOLF_WL1_MD5 = {
    "AUDIOHED.WL1": "58aa1b9892d5adfa725fab343d9446f8",
    "AUDIOT.WL1": "4b6109e957b584e4ad7f376961f3887e",
    "GAMEMAPS.WL1": "30fecd7cce6bc70402651ec922d2da3d",
    "MAPHEAD.WL1": "7b6dd4e55c33c33a41d1600be5df3228",
    "VGADICT.WL1": "76a6128f3c0dd9b77939ce8313992746",
    "VGAGRAPH.WL1": "74decb641b1a4faed173e10ab744bff0",
    "VGAHEAD.WL1": "61bf1616e78367853c91f2c04e2c1cb7",
    "VSWAP.WL1": "6efa079414b817c97db779cecfb081c9",
}

QUAKE_FOLDER = "Quake (Shareware)"
QUAKE_ZIP = "https://buildbot.libretro.com/assets/cores/Quake/Quake%20(Shareware).zip"
QUAKE_PAK0_MD5 = "5906e5998fc3d896ddaf5e6a62e03abb"   # shareware pak0.pak v1.06

# Engine support files (libretro buildbot "system" assets).
SYSTEM_ASSETS = {
    "prboom.wad": "https://buildbot.libretro.com/assets/system/PrBoom.zip",
    "ecwolf.pk3": "https://buildbot.libretro.com/assets/system/ECWolf.zip",
}


class VerifyError(RuntimeError):
    pass


# -- pure helpers (unit-tested) ---------------------------------------------------
def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_iwad(data: bytes) -> bool:
    return data[:4] == b"IWAD"


def deb_member(deb: bytes, member: str) -> bytes:
    """Extract one file from a .deb (an ``ar`` archive holding data.tar.*)."""
    if not deb.startswith(b"!<arch>\n"):
        raise VerifyError("not a .deb archive")
    pos = 8
    while pos + 60 <= len(deb):
        header = deb[pos:pos + 60]
        name = header[:16].decode().strip().rstrip("/")
        size = int(header[48:58].decode().strip())
        body = deb[pos + 60:pos + 60 + size]
        pos += 60 + size + (size & 1)
        if name.startswith("data.tar"):
            if name.endswith(".xz"):
                body = lzma.decompress(body)
                mode = "r:"
            elif name.endswith(".gz"):
                mode = "r:gz"
            else:
                mode = "r:*"
            with tarfile.open(fileobj=io.BytesIO(body), mode=mode) as tar:
                for m in tar.getmembers():
                    if m.name.lstrip("./") == member.lstrip("./"):
                        return tar.extractfile(m).read()
            raise VerifyError(f"{member} not in package")
    raise VerifyError("package has no data archive")


def zip_member(data: bytes, basename: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in z.namelist():
            if Path(n).name.lower() == basename.lower():
                return z.read(n)
    raise VerifyError(f"{basename} not in archive")


def wolf_files_from_zip(data: bytes) -> dict[str, bytes]:
    """The eight v1.4 shareware data files, verified; raises on any mismatch."""
    out = {}
    for name, want in WOLF_WL1_MD5.items():
        body = zip_member(data, name)
        if md5(body) != want:
            raise VerifyError(f"{name}: checksum mismatch (not v1.4 shareware)")
        out[name] = body
    return out


# -- I/O ----------------------------------------------------------------------------
def fetch(url: str, timeout: int = 300) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


@dataclass
class Result:
    name: str
    status: str          # exists | installed | FAILED
    detail: str = ""


def install_doom1(dest: Path, get=fetch) -> Result:
    target = dest / "doom1.wad"
    if target.is_file():
        return Result("Doom (shareware)", "exists")
    local = SYSTEM_WADS / "doom1.wad"
    if local.is_file():
        data, src = local.read_bytes(), str(local)
    else:
        data, src = deb_member(get(DOOM1_DEB), "usr/share/games/doom/doom1.wad"), "Debian package"
    if md5(data) != DOOM1_MD5:
        raise VerifyError("doom1.wad checksum mismatch (expected shareware v1.9)")
    _write(target, data)
    return Result("Doom (shareware)", "installed", src)


def install_freedoom(dest: Path, get=fetch) -> Result:
    names = ("freedoom1.wad", "freedoom2.wad")
    missing = [n for n in names if not (dest / n).is_file()]
    if not missing:
        return Result("Freedoom 1 + 2", "exists")
    if all((SYSTEM_WADS / n).is_file() for n in missing):
        for n in missing:
            data = (SYSTEM_WADS / n).read_bytes()
            if not is_iwad(data):
                raise VerifyError(f"{SYSTEM_WADS / n} is not an IWAD")
            _write(dest / n, data)
        return Result("Freedoom 1 + 2", "installed", str(SYSTEM_WADS))
    z = get(FREEDOOM_ZIP)
    if sha256(z) != FREEDOOM_ZIP_SHA256:
        raise VerifyError("freedoom-0.13.0.zip checksum mismatch")
    for n in missing:
        _write(dest / n, zip_member(z, n))
    return Result("Freedoom 1 + 2", "installed", "GitHub release 0.13.0")


def install_wolf3d(dest: Path, get=fetch) -> Result:
    folder = dest / WOLF_FOLDER
    launch = folder / f"{WOLF_FOLDER}.wl1"
    if all((folder / n).is_file() for n in WOLF_WL1_MD5) and launch.exists():
        return Result("Wolfenstein 3D (shareware)", "exists")
    files = wolf_files_from_zip(get(WOLF_ZIP))
    for name, body in files.items():
        _write(folder / name, body)
    # A uniquely named launch file -> its own RetroArch save names (a full
    # Wolfenstein folder would otherwise share "VSWAP" saves with this one).
    link_or_copy(launch, "VSWAP.WL1")
    return Result("Wolfenstein 3D (shareware)", "installed", "archive.org (v1.4, verified)")


def link_or_copy(link: Path, target_name: str) -> None:
    """``link`` -> sibling file ``target_name`` (a symlink; a copy where symlinks fail)."""
    if link.is_symlink() or link.exists():
        link.unlink()
    try:
        link.symlink_to(target_name)
    except OSError:
        shutil.copyfile(link.parent / target_name, link)


def install_quake(dest: Path, get=fetch) -> Result:
    id1 = dest / QUAKE_FOLDER / "id1"
    pak, launch = id1 / "pak0.pak", id1 / f"{QUAKE_FOLDER}.pak"
    if pak.is_file() and launch.exists():
        return Result("Quake (shareware)", "exists")
    if not pak.is_file():
        body = zip_member(get(QUAKE_ZIP), "pak0.pak")
        if md5(body) != QUAKE_PAK0_MD5:
            raise VerifyError("pak0.pak checksum mismatch (expected shareware v1.06)")
        _write(pak, body)
    # "<folder>.pak" -> its own RetroArch save names (full Quake also has a pak0)
    link_or_copy(launch, "pak0.pak")
    return Result("Quake (shareware)", "installed", "libretro buildbot (v1.06, verified)")


def install_system_assets(system_dir: Path, get=fetch) -> list[Result]:
    out = []
    for name, url in SYSTEM_ASSETS.items():
        target = system_dir / name
        if target.is_file():
            out.append(Result(name, "exists"))
            continue
        _write(target, zip_member(get(url), name))
        out.append(Result(name, "installed", str(system_dir)))
    return out


def default_dirs() -> tuple[Path, Path]:
    """(Roms/pc, RetroArch system folder) from Arcadia's and RetroArch's config."""
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "src"))
    from arcadia.common import config as cfgmod
    from arcadia.common.saves import read_retroarch_cfg
    from arcadia.hw.emulator_input import default_retroarch_cfg_path
    cfg = cfgmod.load(root=root)
    ra_cfg_path = default_retroarch_cfg_path()
    raw = read_retroarch_cfg(ra_cfg_path).get("system_directory", "")
    system = (Path(raw).expanduser() if raw and raw != "default"
              else Path(ra_cfg_path).parent / "system")
    return cfg.roms_dir / "pc", system


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", help="PC games folder (default: <Roms>/pc)")
    ap.add_argument("--system-dir", help="RetroArch system folder")
    ap.add_argument("--only", nargs="*", choices=["doom", "freedoom", "wolf3d", "quake", "system"],
                    help="install just these parts")
    args = ap.parse_args(argv)
    dest, system = default_dirs()
    dest = Path(args.dest).expanduser() if args.dest else dest
    system = Path(args.system_dir).expanduser() if args.system_dir else system
    parts = args.only or ["system", "doom", "freedoom", "wolf3d", "quake"]

    steps = {"doom": lambda: [install_doom1(dest)],
             "freedoom": lambda: [install_freedoom(dest)],
             "wolf3d": lambda: [install_wolf3d(dest)],
             "quake": lambda: [install_quake(dest)],
             "system": lambda: install_system_assets(system)}
    rc = 0
    for part in parts:
        try:
            results = steps[part]()
        except Exception as exc:  # noqa: BLE001 - report and carry on
            results, rc = [Result(part, "FAILED", str(exc))], 1
        for r in results:
            extra = f"  ({r.detail})" if r.detail else ""
            print(f"  [{r.status:9}] {r.name}{extra}")
    print(f"games: {dest}\nengine files: {system}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
