"""Free games: arcade ROMs from mamedev.org, the Freeware Games console, Quake."""

from __future__ import annotations

import importlib.util
import io
import sys
import tomllib
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from arcadia.common import emulators, gameinfo
from arcadia.common.config import Config
from arcadia.ui.content_scan import folder_launch_file, scan_roms

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod                  # dataclasses need the module registered
    spec.loader.exec_module(mod)
    return mod


fpg = _load("fetch_pc_games")
ffg = _load("fetch_free_games")


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


# -- shipped config -------------------------------------------------------------------
def test_shipped_freeware_console_and_quake():
    emu = emulators.load(ROOT / "config" / "emulators.toml")
    fw = emu.get("freeware")
    assert fw.title == "Freeware Games" and fw.enabled
    assert fw.core_for("Cave Story/Doukutsu.exe") == "nxengine"
    assert fw.core_for("Dinothawr/dinothawr.game") == "dinothawr"
    assert fw.core_for("Rick Dangerous/Rick Dangerous.zip") == "xrick"
    assert fw.core_for("Mr. Boom.desktop") == "mrboom"
    assert emu.get("pc").core_for("Quake/id1/pak0.pak") == "tyrquake"


def test_engines_in_default_core_list():
    fc = _load("fetch_cores")
    assert {"tyrquake", "nxengine", "dinothawr", "xrick", "mrboom"} <= set(fc.DEFAULT_CORES)


# -- folder games one level down (Quake's id1) -------------------------------------------
def test_folder_launch_file_looks_one_level_down(tmp_path):
    q = tmp_path / "Quake (Shareware)"
    (q / "id1").mkdir(parents=True)
    (q / "id1" / "pak0.pak").write_bytes(b"p")
    assert folder_launch_file(q, ["id1/pak0.pak"], {".pak"}) == q / "id1" / "pak0.pak"
    (q / "id1" / "Quake (Shareware).pak").write_bytes(b"p")       # named = unique saves
    assert folder_launch_file(q, ["id1/pak0.pak"], {".pak"}).name == "Quake (Shareware).pak"
    # plain patterns still only match top-level files; art folders are skipped
    w = tmp_path / "W"
    (w / "boxart").mkdir(parents=True)
    (w / "boxart" / "x.zip").write_bytes(b"z")
    (w / "sub").mkdir()
    (w / "sub" / "y.zip").write_bytes(b"z")
    assert folder_launch_file(w, ["*.zip"], {".zip"}) is None


def test_scan_freeware_folder_and_placeholder_games(tmp_path):
    emu = emulators.load(ROOT / "config" / "emulators.toml")
    fw = tmp_path / "Roms" / "freeware"
    (fw / "Cave Story" / "data").mkdir(parents=True)
    for n in ("Doukutsu.exe", "DoConfig.exe", "OrgView.exe"):
        (fw / "Cave Story" / n).write_bytes(b"x")
    (fw / "Dinothawr").mkdir()
    (fw / "Dinothawr" / "dinothawr.game").write_text("x")
    (fw / "Rick Dangerous").mkdir()
    (fw / "Rick Dangerous" / "Rick Dangerous.zip").write_bytes(b"z")
    (fw / "Mr. Boom.desktop").write_text(ffg.MRBOOM_TEXT)
    cfg = Config(root=tmp_path, roms_dir=tmp_path / "Roms", assets_dir=tmp_path / "assets")
    items = {i.title: Path(i.target) for i in scan_roms(cfg, emu) if i.console == "freeware"}
    assert items["Cave Story"].name == "Doukutsu.exe"
    assert items["Dinothawr"].name == "dinothawr.game"
    assert items["Rick Dangerous"].name == "Rick Dangerous.zip"
    assert items["Mr. Boom"].name == "Mr. Boom.desktop"
    assert len(items) == 4


# -- arcade ROMs (mamedev.org) -------------------------------------------------------------
def test_arcade_sets_verified_and_idempotent(tmp_path, monkeypatch):
    data = {"robby": b"robby-zip", "gridlee": b"gridlee-zip"}
    monkeypatch.setattr(ffg, "ARCADE_SETS",
                        {k: (k.title(), fpg.sha256(v)) for k, v in data.items()})
    urls = []

    def get(url):
        urls.append(url)
        return data[url.rsplit("/", 1)[1][:-4]]

    out = ffg.install_arcade(tmp_path, get=get)
    assert [r.status for r in out] == ["installed", "installed"]
    assert (tmp_path / "robby.zip").read_bytes() == b"robby-zip"
    assert urls[0] == "https://www.mamedev.org/roms/robby/robby.zip"
    assert [r.status for r in ffg.install_arcade(tmp_path, get=None)] == ["exists", "exists"]


def test_arcade_checksum_mismatch_not_written(tmp_path):
    out = ffg.install_arcade(tmp_path, sets=["robby"], get=lambda url: b"tampered")
    assert out[0].status == "FAILED" and "checksum" in out[0].detail
    assert not (tmp_path / "robby.zip").exists()


def test_arcade_titles_shipped_as_overrides():
    raw = tomllib.loads((ROOT / "config" / "overrides.toml").read_text())
    titles = {i["id"]: i.get("title") for i in raw.get("item", [])}
    for romset, (title, digest) in ffg.ARCADE_SETS.items():
        assert titles[f"rom:arcade:{romset}"] == title
        assert len(digest) == 64
    assert not {"looping", "alienar", "topgunnr"} & set(ffg.ARCADE_SETS)   # don't run


def test_mame_terms_must_be_accepted(monkeypatch):
    assert ffg.accepted(True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    assert not ffg.accepted(False)                     # no terminal -> not accepted
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    assert ffg.accepted(False, ask=lambda q: "y")
    assert not ffg.accepted(False, ask=lambda q: "")


# -- freeware games ------------------------------------------------------------------------
def test_folder_files_refuses_unsafe_paths():
    assert ffg.folder_files(_zip({"G/a.txt": b"a", "G/d/b": b"b", "other/c": b"c"}), "g") == \
        {"a.txt": b"a", "d/b": b"b"}
    with pytest.raises(ffg.VerifyError):
        ffg.folder_files(_zip({"G/../evil": b"x"}), "G")
    with pytest.raises(ffg.VerifyError):
        ffg.folder_files(_zip({"x/a": b"a"}), "G")


def test_freeware_game_verified_and_launch_renamed(tmp_path, monkeypatch):
    z = _zip({"Rick Dangerous/data.zip": b"rick-data", "Rick Dangerous/readme": b"r"})
    url, prefix, key, _, launch = ffg.FREEWARE["Rick Dangerous"]
    monkeypatch.setitem(ffg.FREEWARE, "Rick Dangerous",
                        (url, prefix, key, fpg.md5(b"rick-data"), launch))
    r = ffg.install_freeware_game(tmp_path, "Rick Dangerous", get=lambda u: z)
    folder = tmp_path / "Rick Dangerous"
    assert r.status == "installed"
    assert (folder / "Rick Dangerous.zip").read_bytes() == b"rick-data"
    assert not (folder / "data.zip").exists() and (folder / "readme").exists()
    assert ffg.install_freeware_game(tmp_path, "Rick Dangerous", get=None).status == "exists"


def test_freeware_wrong_checksum_rejected(tmp_path):
    z = _zip({"dinothawr/dinothawr.game": b"not it"})
    with pytest.raises(ffg.VerifyError):
        ffg.install_freeware_game(tmp_path, "Dinothawr", get=lambda u: z)
    assert not (tmp_path / "Dinothawr").exists()


def test_mrboom_placeholder(tmp_path):
    assert ffg.install_mrboom(tmp_path).status == "installed"
    assert "Mr. Boom" in (tmp_path / ffg.MRBOOM_FILE).read_text()
    assert ffg.install_mrboom(tmp_path).status == "exists"


# -- Quake (PC Games) ------------------------------------------------------------------------
def test_quake_into_id1_with_named_launch(tmp_path, monkeypatch):
    monkeypatch.setattr(fpg, "QUAKE_PAK0_MD5", fpg.md5(b"PACK"))
    z = _zip({"Quake/PAK0.PAK": b"PACK"})
    r = fpg.install_quake(tmp_path, get=lambda u: z)
    id1 = tmp_path / fpg.QUAKE_FOLDER / "id1"
    assert r.status == "installed" and (id1 / "pak0.pak").read_bytes() == b"PACK"
    assert (id1 / f"{fpg.QUAKE_FOLDER}.pak").read_bytes() == b"PACK"
    assert fpg.install_quake(tmp_path, get=None).status == "exists"
    monkeypatch.setattr(fpg, "QUAKE_PAK0_MD5", "0" * 32)
    with pytest.raises(fpg.VerifyError):
        fpg.install_quake(tmp_path / "other", get=lambda u: z)


# -- details + categories -------------------------------------------------------------------
def test_builtin_details_for_freeware_and_quake():
    for item_id in ("rom:freeware:Cave Story", "rom:freeware:Mr. Boom",
                    "rom:freeware:Dinothawr", "rom:freeware:Rick Dangerous",
                    "rom:pc:Quake (Shareware)"):
        info = gameinfo.pc_info(SimpleNamespace(id=item_id))
        assert info.year and info.description, item_id
    assert gameinfo.pc_info(SimpleNamespace(id="rom:freeware:Mr. Boom")).players == 8


def test_bundled_categories_cover_installed_games():
    cat = _load("categorize")
    from arcadia.common.categories import CATEGORIES
    assert all(v in CATEGORIES for v in cat.BUNDLED.values())
    want = {f"rom:freeware:{n}" for n in (*ffg.FREEWARE, "Mr. Boom")}
    want |= {f"rom:pc:{fpg.QUAKE_FOLDER}", f"rom:pc:{fpg.WOLF_FOLDER}"}
    assert want <= set(cat.BUNDLED)
