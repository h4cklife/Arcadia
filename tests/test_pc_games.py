"""PC Games: per-file-type engines, folder games, per-game saves, game-data fetch."""

from __future__ import annotations

import importlib.util
import io
import lzma
import sys
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from arcadia.common import emulators, gameinfo, saves
from arcadia.common.config import Config
from arcadia.ui.content_scan import folder_launch_file, scan_roms

ROOT = Path(__file__).resolve().parent.parent
_SPEC = importlib.util.spec_from_file_location("fetch_pc_games",
                                               ROOT / "scripts" / "fetch_pc_games.py")
fpg = importlib.util.module_from_spec(_SPEC)
sys.modules["fetch_pc_games"] = fpg          # dataclasses need the module registered
_SPEC.loader.exec_module(fpg)

PC_TOML = '''
[defaults]
libretro_dirs = ["{cores}"]
[console.pc]
title = "PC Games"
extensions = [".wad", ".wl1", ".wl6", ".zip"]
core = "dosbox_pure"
cores = {{ ".wad" = "prboom", "wl1" = "ecwolf", ".WL6" = "ecwolf" }}
folder_launch = ["vswap.wl6", "vswap.wl1", "*.zip"]
[console.nes]
title = "NES"
extensions = [".nes"]
core = "nestopia"
'''


@pytest.fixture
def emu(tmp_path):
    cores = tmp_path / "cores"
    cores.mkdir()
    for c in ("prboom", "ecwolf", "dosbox_pure", "nestopia"):
        (cores / f"{c}_libretro.so").write_bytes(b"")
    p = tmp_path / "emulators.toml"
    p.write_text(PC_TOML.format(cores=cores))
    return emulators.load(p)


# -- engines by file type ---------------------------------------------------------
def test_core_chosen_by_extension(emu):
    spec = emu.get("pc")
    assert spec.core_for("/r/pc/doom1.wad") == "prboom"
    assert spec.core_for("/r/pc/W/VSWAP.WL1") == "ecwolf"      # case-insensitive
    assert spec.core_for("/r/pc/keen.zip") == "dosbox_pure"     # fallback core
    assert emu.core_for("pc") == "dosbox_pure"
    assert emu.core_for("nes", "/r/nes/x.nes") == "nestopia"
    assert emu.core_for("nope") == ""
    assert {".wad", ".wl1", ".wl6", ".zip"} <= spec.ext_set


def test_build_command_uses_the_games_engine(emu):
    cmd = emu.build_command("pc", "/r/pc/doom1.wad")
    assert cmd[cmd.index("-L") + 1].endswith("prboom_libretro.so")
    cmd = emu.build_command("pc", "/r/pc/Wolf/Wolf.wl1")
    assert cmd[cmd.index("-L") + 1].endswith("ecwolf_libretro.so")
    assert emu.core_available(emu.get("pc"), "/r/pc/x.wad")


def test_missing_engine_reported_per_game(emu, tmp_path):
    (tmp_path / "cores" / "ecwolf_libretro.so").unlink()
    spec = emu.get("pc")
    assert emu.core_available(spec, "/r/pc/doom1.wad")
    assert not emu.core_available(spec, "/r/pc/W/W.wl1")


def test_shipped_pc_console():
    emu = emulators.load(ROOT / "config" / "emulators.toml")
    spec = emu.get("pc")
    assert spec.title == "PC Games" and spec.enabled
    assert spec.core_for("doom1.wad") == "prboom"
    assert spec.core_for("x.wl6") == "ecwolf" and spec.core_for("x.wl1") == "ecwolf"
    assert spec.core_for("game.zip") == "dosbox_pure"
    assert spec.folder_launch


# -- folder games -----------------------------------------------------------------
def _cfg(tmp_path):
    return Config(root=tmp_path, roms_dir=tmp_path / "Roms", assets_dir=tmp_path / "assets")


def test_scan_files_and_folder_games(emu, tmp_path):
    pc = tmp_path / "Roms" / "pc"
    (pc / "Wolfenstein 3D").mkdir(parents=True)
    for n in ("VSWAP.WL1", "AUDIOT.WL1", "Wolfenstein 3D.wl1"):
        (pc / "Wolfenstein 3D" / n).write_bytes(b"x")
    (pc / "Spear").mkdir()
    (pc / "Spear" / "VSWAP.WL6").write_bytes(b"x")       # no named file -> pattern
    (pc / "Empty").mkdir()                                # nothing launchable
    (pc / "boxart").mkdir()                               # art folder, not a game
    (pc / "boxart" / "doom1.png").write_bytes(b"p")
    (pc / "doom1.wad").write_bytes(b"IWAD")
    (pc / "readme.txt").write_text("no")
    items = {it.id: it for it in scan_roms(_cfg(tmp_path), emu)}
    assert set(items) == {"rom:pc:Wolfenstein 3D", "rom:pc:Spear", "rom:pc:doom1"}
    wolf = items["rom:pc:Wolfenstein 3D"]
    assert wolf.title == "Wolfenstein 3D"
    assert wolf.target.endswith("Wolfenstein 3D/Wolfenstein 3D.wl1")
    assert items["rom:pc:Spear"].target.endswith("Spear/VSWAP.WL6")
    assert items["rom:pc:doom1"].metadata["boxart"].endswith("boxart/doom1.png")


def test_other_consoles_ignore_subfolders(emu, tmp_path):
    nes = tmp_path / "Roms" / "nes"
    (nes / "Sub").mkdir(parents=True)
    (nes / "Sub" / "x.nes").write_bytes(b"x")
    (nes / "y.nes").write_bytes(b"x")
    assert [it.id for it in scan_roms(_cfg(tmp_path), emu)] == ["rom:nes:y"]


def test_folder_launch_file_order(tmp_path):
    d = tmp_path / "G"
    d.mkdir()
    for n in ("VSWAP.WL1", "VSWAP.WL6", "game.zip"):
        (d / n).write_bytes(b"x")
    allowed = {".wl1", ".wl6", ".zip"}
    assert folder_launch_file(d, ["vswap.wl6", "vswap.wl1"], allowed).name == "VSWAP.WL6"
    assert folder_launch_file(d, ["*.zip"], allowed).name == "game.zip"
    assert folder_launch_file(d, ["*.exe"], allowed) is None


# -- saves follow the game's engine -------------------------------------------------
def test_saves_use_the_games_engine_folder(emu, tmp_path):
    info = tmp_path / "info"
    info.mkdir()
    for core, name in (("prboom", "PrBoom"), ("ecwolf", "ECWolf"),
                       ("dosbox_pure", "DOSBox-pure")):
        (info / f"{core}_libretro.info").write_text(f'corename = "{name}"\n')
    states = tmp_path / "states"
    (states / "ecwolf").mkdir(parents=True)       # newer core writes lower-case
    paths = saves.RetroArchPaths(states, tmp_path / "saves", info_dirs=[info])
    store = saves.SaveStore(paths, emu.core_for)
    assert store.state_dir("pc", "/r/pc/doom1.wad") == states / "PrBoom"
    assert store.state_dir("pc", "/r/pc/W/W.wl1") == states / "ecwolf"   # case-insensitive
    assert store.state_dir("pc", "/r/pc/k.zip") == states / "DOSBox-pure"
    (states / "ecwolf" / "W.state1").write_bytes(b"s")
    assert [s.slot for s in store.slots("pc", "/r/pc/W/W.wl1")] == [1]
    # One-argument lookups (older callers) still work.
    assert saves.SaveStore(paths, lambda c: "prboom").state_dir("pc") == states / "PrBoom"


def test_core_dir_prefers_exact_case(tmp_path):
    (tmp_path / "ECWolf").mkdir()
    (tmp_path / "ecwolf").mkdir()
    assert saves.core_dir(tmp_path, "ECWolf") == tmp_path / "ECWolf"
    assert saves.core_dir(tmp_path, "Missing") == tmp_path / "Missing"
    assert saves.core_dir(tmp_path / "nope", "X") == tmp_path / "nope" / "X"


# -- game details -----------------------------------------------------------------
def test_pc_info():
    gi = gameinfo.pc_info(SimpleNamespace(id="rom:pc:doom1"))
    assert gi.year == "1993" and gi.publisher == "id Software" and gi.description
    wolf = gameinfo.pc_info(SimpleNamespace(id="rom:pc:Wolfenstein 3D (Shareware)"))
    assert wolf.developer == "id Software" and wolf.publisher == "Apogee Software"
    assert gameinfo.pc_info(SimpleNamespace(id="rom:pc:unknown")).is_empty()


# -- fetch_pc_games ---------------------------------------------------------------
def _deb(member: str, body: bytes) -> bytes:
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w") as tar:
        ti = tarfile.TarInfo("./" + member)
        ti.size = len(body)
        tar.addfile(ti, io.BytesIO(body))
    data = lzma.compress(tar_buf.getvalue())

    def entry(name: str, payload: bytes) -> bytes:
        hdr = f"{name:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(payload):<10}`\n".encode()
        return hdr + payload + (b"\n" if len(payload) & 1 else b"")
    return (b"!<arch>\n" + entry("debian-binary", b"2.0\n")
            + entry("control.tar.xz", b"") + entry("data.tar.xz", data))


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


def test_deb_member_extracts_and_reports_missing():
    deb = _deb("usr/share/games/doom/doom1.wad", b"IWAD-data")
    assert fpg.deb_member(deb, "usr/share/games/doom/doom1.wad") == b"IWAD-data"
    with pytest.raises(fpg.VerifyError):
        fpg.deb_member(deb, "usr/share/other")
    with pytest.raises(fpg.VerifyError):
        fpg.deb_member(b"not a deb", "x")


def test_doom1_verified_from_package(tmp_path, monkeypatch):
    monkeypatch.setattr(fpg, "SYSTEM_WADS", tmp_path / "none")
    body = b"IWAD fake shareware"
    monkeypatch.setattr(fpg, "DOOM1_MD5", fpg.md5(body))
    deb = _deb("usr/share/games/doom/doom1.wad", body)
    r = fpg.install_doom1(tmp_path / "pc", get=lambda url: deb)
    assert r.status == "installed" and (tmp_path / "pc" / "doom1.wad").read_bytes() == body
    assert fpg.install_doom1(tmp_path / "pc", get=None).status == "exists"


def test_doom1_wrong_checksum_is_not_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(fpg, "SYSTEM_WADS", tmp_path / "none")
    deb = _deb("usr/share/games/doom/doom1.wad", b"tampered")
    with pytest.raises(fpg.VerifyError):
        fpg.install_doom1(tmp_path / "pc", get=lambda url: deb)
    assert not (tmp_path / "pc" / "doom1.wad").exists()


def test_freedoom_prefers_system_package_then_release(tmp_path, monkeypatch):
    sysw = tmp_path / "sys"
    sysw.mkdir()
    for n in ("freedoom1.wad", "freedoom2.wad"):
        (sysw / n).write_bytes(b"IWAD" + n.encode())
    monkeypatch.setattr(fpg, "SYSTEM_WADS", sysw)
    r = fpg.install_freedoom(tmp_path / "a", get=None)
    assert r.status == "installed" and r.detail == str(sysw)
    monkeypatch.setattr(fpg, "SYSTEM_WADS", tmp_path / "none")
    z = _zip({"freedoom-0.13.0/freedoom1.wad": b"IWAD1", "freedoom-0.13.0/freedoom2.wad": b"IWAD2"})
    with pytest.raises(fpg.VerifyError):                       # pinned checksum
        fpg.install_freedoom(tmp_path / "b", get=lambda url: z)
    monkeypatch.setattr(fpg, "FREEDOOM_ZIP_SHA256", fpg.sha256(z))
    assert fpg.install_freedoom(tmp_path / "b", get=lambda url: z).status == "installed"
    assert (tmp_path / "b" / "freedoom2.wad").read_bytes() == b"IWAD2"


def test_wolf3d_verified_folder_with_named_launch_file(tmp_path, monkeypatch):
    files = {n: n.encode() * 3 for n in fpg.WOLF_WL1_MD5}
    monkeypatch.setattr(fpg, "WOLF_WL1_MD5", {n: fpg.md5(b) for n, b in files.items()})
    z = _zip({**files, "WOLF3D.EXE": b"exe", "file_id.diz": b"d"})
    r = fpg.install_wolf3d(tmp_path, get=lambda url: z)
    folder = tmp_path / fpg.WOLF_FOLDER
    launch = folder / f"{fpg.WOLF_FOLDER}.wl1"
    assert r.status == "installed" and launch.read_bytes() == files["VSWAP.WL1"]
    assert not (folder / "WOLF3D.EXE").exists()               # data files only
    assert fpg.install_wolf3d(tmp_path, get=None).status == "exists"


def test_wolf3d_rejects_wrong_version(tmp_path):
    z = _zip({n: b"other version" for n in fpg.WOLF_WL1_MD5})
    with pytest.raises(fpg.VerifyError):
        fpg.install_wolf3d(tmp_path, get=lambda url: z)
    assert not (tmp_path / fpg.WOLF_FOLDER).exists()


def test_system_assets(tmp_path):
    z = {"prboom.wad": _zip({"prboom.wad": b"P"}), "ecwolf.pk3": _zip({"ecwolf.pk3": b"E"})}
    urls = {u: z[n] for n, u in fpg.SYSTEM_ASSETS.items()}
    res = fpg.install_system_assets(tmp_path, get=urls.__getitem__)
    assert [r.status for r in res] == ["installed", "installed"]
    assert (tmp_path / "ecwolf.pk3").read_bytes() == b"E"
    assert all(r.status == "exists" for r in fpg.install_system_assets(tmp_path, get=None))


def test_details_fall_back_to_builtin_pc_table():
    prov = gameinfo.InfoProvider({})
    lines, desc = prov.details(SimpleNamespace(id="rom:pc:doom2", console="pc", title="d",
                                               target="/r/pc/doom2.wad", kind=None))
    assert "Hell on Earth" in desc and any("1994" in ln for ln in lines)
