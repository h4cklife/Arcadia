import importlib.util
from pathlib import Path

import pytest

# Load the standalone installer helper script as a module.
_SPEC = importlib.util.spec_from_file_location(
    "fetch_cores",
    Path(__file__).resolve().parent.parent / "scripts" / "fetch_cores.py",
)
fetch_cores = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fetch_cores)


def test_arch_slug_maps_known_machines():
    assert fetch_cores.arch_slug("x86_64") == "x86_64"
    assert fetch_cores.arch_slug("amd64") == "x86_64"
    assert fetch_cores.arch_slug("aarch64") == "arm64"
    assert fetch_cores.arch_slug("arm64") == "arm64"


def test_arch_slug_rejects_unknown():
    with pytest.raises(ValueError):
        fetch_cores.arch_slug("mips")


def test_buildbot_url_shape():
    url = fetch_cores.buildbot_url("stella", "x86_64")
    assert url == ("https://buildbot.libretro.com/nightly/linux/x86_64/latest/"
                   "stella_libretro.so.zip")


def test_fetch_core_skips_existing(tmp_path):
    (tmp_path / "stella_libretro.so").write_bytes(b"\x00")
    # Should return 'exists' without any network access.
    assert fetch_cores.fetch_core("stella", "x86_64", tmp_path) == "exists"


def test_default_cores_are_the_non_apt_ones():
    assert set(fetch_cores.DEFAULT_CORES) == {
        "mupen64plus_next", "stella", "mame2003_plus",
        "prboom", "ecwolf", "dosbox_pure",          # PC Games engines
        "tyrquake",                                 # Quake (PC Games)
        "nxengine", "dinothawr", "xrick", "mrboom"}  # Freeware Games
