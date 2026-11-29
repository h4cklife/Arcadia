"""Idle return to the boot screen (attract mode): timer, setting, F4 row."""

from __future__ import annotations

from pathlib import Path

from arcadia.common import config as cfgmod
from arcadia.common import saves
from arcadia.common.categories import CategoryMap
from arcadia.hw.controls import Action
from arcadia.ui import idle


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_timer_expires_after_minutes_and_poke_resets():
    clock, minutes = FakeClock(), {"m": 3}
    t = idle.IdleTimer(lambda: minutes["m"], clock=clock)
    clock.t += 179
    assert not t.expired()
    clock.t += 1
    assert t.expired()
    t.poke()
    assert not t.expired() and t.idle_seconds() == 0
    clock.t += 60
    minutes["m"] = 1                      # an F4 change applies immediately
    assert t.expired()


def test_zero_minutes_is_off():
    clock = FakeClock()
    t = idle.IdleTimer(lambda: 0, clock=clock)
    clock.t += 10 ** 6
    assert not t.expired()


def test_choices_cycle_and_labels():
    assert idle.next_choice(3, 1) == 5 and idle.next_choice(3, -1) == 2
    assert idle.next_choice(30, 1) == 0 and idle.next_choice(0, -1) == 30
    assert idle.next_choice(4, 1) in idle.IDLE_CHOICES   # off-list value snaps
    assert idle.idle_label(0) == "never (off)"
    assert idle.idle_label(1) == "after 1 minute idle"
    assert idle.idle_label(3) == "after 3 minutes idle"


def test_config_default_parse_and_bare_int_written(tmp_path):
    (tmp_path / "config").mkdir()
    p = tmp_path / "config" / "arcadia.toml"
    p.write_text("[ui]\nboot_loop = true\n")
    assert cfgmod.load(root=tmp_path).idle_boot_minutes == 3      # default on
    cfgmod.set_ui_value(p, "idle_boot_minutes", 10)
    assert "idle_boot_minutes = 10\n" in p.read_text()
    assert cfgmod.load(root=tmp_path).idle_boot_minutes == 10
    cfgmod.set_ui_value(p, "idle_boot_minutes", 0)
    assert cfgmod.load(root=tmp_path).idle_boot_minutes == 0
    p.write_text('[ui]\nidle_boot_minutes = "soon"\n')
    assert cfgmod.load(root=tmp_path).idle_boot_minutes == 3      # bad value -> default


def test_shipped_config_has_the_setting():
    # The operator may change the value in F4 (it's their live config), so only
    # check the key is there and parses.
    root = Path(__file__).parent.parent
    assert "idle_boot_minutes" in (root / "config" / "arcadia.toml").read_text()
    assert cfgmod.load(root=root).idle_boot_minutes >= 0


def test_f4_idle_row(tmp_path):
    from arcadia.ui.options_screen import ConfigScreen
    paths = saves.RetroArchPaths(tmp_path / "s", tmp_path / "v", info_dirs=[])
    mgr = saves.SaveManager(saves.SaveSettings(), saves.SaveStore(paths, lambda c: ""),
                            tmp_path / "o.cfg")
    state = {"idle": 3}
    scr = ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                       boot_get=lambda: "hacker", boot_set=lambda v: None,
                       loop_get=lambda: True, loop_set=lambda v: None,
                       idle_get=lambda: state["idle"],
                       idle_set=lambda v: state.update(idle=v))
    scr.open()
    kinds = [r[0] for r in scr.rows]
    assert kinds.index("boot_loop") < kinds.index("idle_boot") < kinds.index("boot_preview")
    scr.idx = kinds.index("idle_boot")
    assert scr._row_text(scr.rows[scr.idx]) == ("Return to boot screen",
                                                "after 3 minutes idle")
    scr.handle(Action.RIGHT)
    assert state["idle"] == 5
    scr.handle(Action.LEFT)
    scr.handle(Action.LEFT)
    assert state["idle"] == 2 and "saved" in scr.status
    # Without the callbacks (older callers) the row is simply absent.
    plain = ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                         boot_get=lambda: "hacker", boot_set=lambda v: None)
    plain.open()
    assert "idle_boot" not in [r[0] for r in plain.rows]
