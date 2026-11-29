"""CPU / GPU / SSD temperature readout: sensors, monitor, placement, F4 rows."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from arcadia.common import config as cfgmod
from arcadia.common import saves
from arcadia.common.categories import CategoryMap
from arcadia.hw import temps as T
from arcadia.hw.controls import Action


def _chip(root: Path, n: int, name: str, sensors: dict[str, float]) -> None:
    d = root / f"hwmon{n}"
    d.mkdir(parents=True)
    (d / "name").write_text(name + "\n")
    for i, (label, c) in enumerate(sensors.items(), start=1):
        (d / f"temp{i}_input").write_text(f"{int(c * 1000)}\n")
        if label:
            (d / f"temp{i}_label").write_text(label + "\n")


@pytest.fixture
def hwmon(tmp_path):
    root = tmp_path / "hwmon"
    _chip(root, 0, "BAT1", {})
    _chip(root, 1, "nvme", {"Composite": 48, "Sensor 1": 47})
    _chip(root, 2, "nvme", {"Composite": 74.85})
    _chip(root, 3, "coretemp", {"Package id 0": 50, "Core 0": 49, "Core 1": 46})
    _chip(root, 4, "pch_skylake", {"": 45})
    return root


def test_reads_cpu_package_and_hottest_ssd(hwmon):
    got = T.read_all(hwmon, nvidia=lambda: None, suspended=lambda: False)
    assert got["cpu"].celsius == 50 and got["cpu"].source == "coretemp"
    assert got["ssd"].celsius == pytest.approx(74.85) and got["ssd"].source == "2 drives"
    assert "gpu" not in got


def test_amd_cpu_and_gpu(tmp_path):
    root = tmp_path / "hwmon"
    _chip(root, 0, "k10temp", {"Tctl": 61})
    _chip(root, 1, "amdgpu", {"edge": 55})
    _chip(root, 2, "drivetemp", {"": 38})
    called = []
    got = T.read_all(root, nvidia=lambda: called.append(1), suspended=lambda: False)
    assert got["cpu"].celsius == 61 and got["gpu"].source == "amdgpu"
    assert got["ssd"].celsius == 38 and not called        # AMD found: no nvidia-smi


def test_nvidia_is_not_queried_while_suspended(hwmon):
    called = []
    T.read_all(hwmon, nvidia=lambda: called.append(1), suspended=lambda: True)
    assert not called


def test_read_nvidia_parses_and_handles_failure():
    ok = lambda *a, **k: SimpleNamespace(returncode=0, stdout="41\n57\n")
    assert T.read_nvidia(run=ok, smi="/x/nvidia-smi").celsius == 57      # hottest GPU
    bad = lambda *a, **k: SimpleNamespace(returncode=9, stdout="")
    assert T.read_nvidia(run=bad, smi="/x/nvidia-smi") is None

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("nvidia-smi", 5)
    assert T.read_nvidia(run=boom, smi="/x/nvidia-smi") is None


def test_nvidia_suspended_checks_display_devices_only(tmp_path):
    def dev(name, vendor, cls, status):
        d = tmp_path / name
        (d / "power").mkdir(parents=True)
        (d / "vendor").write_text(vendor)
        (d / "class").write_text(cls)
        (d / "power" / "runtime_status").write_text(status)
    dev("0000:00:02.0", "0x8086", "0x030000", "active")     # Intel iGPU
    dev("0000:01:00.0", "0x10de", "0x030000", "suspended")  # NVIDIA GPU
    dev("0000:01:00.1", "0x10de", "0x040300", "active")     # its HDMI audio
    assert T.nvidia_suspended(tmp_path) is True
    (tmp_path / "0000:01:00.0" / "power" / "runtime_status").write_text("active")
    assert T.nvidia_suspended(tmp_path) is False
    assert T.nvidia_suspended(tmp_path / "missing") is False


def test_levels_units_and_format():
    r = T.Reading("ssd", 74.85)
    assert r.level() == "warm" and T.Reading("ssd", 75).level() == "hot"
    assert T.Reading("cpu", 50).level() == "ok"
    assert T.format_reading(T.Reading("cpu", 50), "F") == "CPU 122°F"
    assert T.format_reading(T.Reading("gpu", 38.4), "C") == "GPU 38°C"


def test_monitor_logs_once_and_on_changes(caplog):
    seq = iter([{"cpu": T.Reading("cpu", 50, "coretemp")},
                {"cpu": T.Reading("cpu", 51, "coretemp")},
                {},
                {}])
    mon = T.TempMonitor(reader=lambda: next(seq))
    caplog.set_level(logging.INFO, logger="arcadia")
    for _ in range(4):
        mon.poll_once()
    msgs = [r.getMessage() for r in caplog.records]
    assert sum("temperatures:" in m for m in msgs) == 1            # startup summary
    assert any("not available: GPU, SSD" in m for m in msgs)
    assert sum("stopped reporting" in m for m in msgs) == 1        # once, not per poll
    assert mon.latest() == {}


def test_monitor_survives_reader_errors_and_pauses():
    def bad():
        raise RuntimeError("sensor glitch")
    mon = T.TempMonitor(reader=bad)
    assert mon.poll_once() == {}
    calls = []
    mon2 = T.TempMonitor(interval=0.01, reader=lambda: calls.append(1) or {})
    mon2.pause()
    mon2.start()
    import time
    time.sleep(0.05)
    assert not calls                     # paused (a game is running)
    mon2.resume()
    time.sleep(0.05)
    mon2.stop()
    assert calls


# -- placement ---------------------------------------------------------------------------
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
pygame = pytest.importorskip("pygame")
from arcadia.ui import temps_view as TV  # noqa: E402


@pytest.fixture(scope="module")
def font():
    pygame.init()
    return pygame.font.SysFont("dejavusansmono", 20)


def test_resolve_auto_prefers_footer_when_it_fits():
    assert TV.resolve("auto", 900, 300, 1920) == "footer"
    assert TV.resolve("auto", 1536, 330, 1920) == "top"      # menu help line too long
    assert TV.resolve("credits", 1536, 330, 1920) == "credits"
    assert TV.resolve("off", 0, 10, 1920) is None
    assert TV.resolve("nonsense", 0, 10, 1920) == "top"


def test_segments_colour_by_level():
    segs = TV.segments({"ssd": T.Reading("ssd", 80), "cpu": T.Reading("cpu", 50),
                        "gpu": T.Reading("gpu", 78)}, "C")
    assert [t for t, _c in segs] == ["CPU 50°C", "GPU 78°C", "SSD 80°C"]   # fixed order
    ok, warm, hot = (c for _t, c in segs)
    assert len({ok, warm, hot}) == 3
    assert TV.segments({}, "F") == []


def test_draw_positions(font):
    screen = pygame.Surface((1920, 1080))
    segs = TV.segments({"cpu": T.Reading("cpu", 50)}, "F")
    kw = dict(top_left_end=240, top_right_start=1750, credits_bottom=92)
    assert TV.draw(screen, font, segs, "top", footer_w=1536, **kw) == "top"
    assert TV.draw(screen, font, segs, "credits", footer_w=1536, **kw) == "credits"
    assert TV.draw(screen, font, segs, "footer", footer_w=900, **kw) == "footer"
    assert TV.draw(screen, font, segs, "footer", footer_w=1800, **kw) == "top"   # no room
    assert TV.draw(screen, font, segs, "top", footer_w=900) == "top-right"      # F4 / F5
    assert TV.draw(screen, font, [], "top") is None
    assert TV.draw(screen, font, segs, None) is None


# -- settings + F4 ------------------------------------------------------------------------
def test_config_defaults_and_validation(tmp_path):
    (tmp_path / "config").mkdir()
    p = tmp_path / "config" / "arcadia.toml"
    p.write_text("[ui]\n")
    c = cfgmod.load(root=tmp_path)
    assert (c.temps_position, c.temps_units) == ("auto", "F")
    p.write_text('[ui]\ntemps_position = "FOOTER"\ntemps_units = "c"\n')
    c = cfgmod.load(root=tmp_path)
    assert (c.temps_position, c.temps_units) == ("footer", "C")
    p.write_text('[ui]\ntemps_position = "sideways"\ntemps_units = "K"\n')
    c = cfgmod.load(root=tmp_path)
    assert (c.temps_position, c.temps_units) == ("auto", "F")


def test_f4_temperature_rows(tmp_path):
    from arcadia.ui.options_screen import ConfigScreen
    paths = saves.RetroArchPaths(tmp_path / "s", tmp_path / "v", info_dirs=[])
    mgr = saves.SaveManager(saves.SaveSettings(), saves.SaveStore(paths, lambda c: ""),
                            tmp_path / "o.cfg")
    st = {"pos": "auto", "units": "F"}
    scr = ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                       temps_get=lambda: st["pos"], temps_set=lambda v: st.update(pos=v),
                       units_get=lambda: st["units"], units_set=lambda v: st.update(units=v))
    scr.open()
    kinds = [r[0] for r in scr.rows]
    scr.idx = kinds.index("temps_pos")
    assert scr._row_text(scr.rows[scr.idx])[1] == "Auto (bottom right / top bar)"
    for want in ("top", "credits", "footer", "off", "auto"):
        scr.handle(Action.RIGHT)
        assert st["pos"] == want
    scr.idx = kinds.index("temps_units")
    scr.handle(Action.RIGHT)
    assert st["units"] == "C" and "saved" in scr.status
