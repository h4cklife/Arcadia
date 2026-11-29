"""Tests for the save system (modes, slot filing, pruning, overlay, launcher glue)."""

from __future__ import annotations

import os

from arcadia.common import saves
from arcadia.common.emulators import ConsoleSpec, EmuDefaults, EmulatorConfig
from arcadia.common.models import ContentItem, ContentKind
from arcadia.launchers.rom import RomLauncher


# -- settings -------------------------------------------------------------------
def test_defaults_single_for_consoles_off_for_arcade():
    s = saves.SaveSettings()
    assert s.policy_for("rom:nes:Tetris", "nes") == saves.Policy("single", 5, False)
    assert s.policy_for("rom:arcade:pacman", "arcade").mode == "off"


def test_game_override_beats_console_default_and_default_removes_it():
    s = saves.SaveSettings()
    s.set_console("nes", mode="multi", keep=3)
    s.set_game("rom:nes:Zelda", mode="single", initials=True)
    p = s.policy_for("rom:nes:Zelda", "nes")
    assert (p.mode, p.keep, p.initials) == ("single", 3, True)
    assert s.policy_for("rom:nes:Other", "nes").mode == "multi"
    s.set_game("rom:nes:Zelda", mode="default", initials="default")
    assert "rom:nes:Zelda" not in s.games
    assert s.policy_for("rom:nes:Zelda", "nes").mode == "multi"


def test_bad_values_fall_back_safely():
    s = saves.SaveSettings(consoles={"nes": {"mode": "bogus", "keep": "x"}},
                           games={"g": {"keep": 999}})
    assert s.policy_for("g", "nes") == saves.Policy("single", saves.MAX_KEEP, False)


def test_settings_round_trip(tmp_path):
    path = tmp_path / "saves.toml"
    s = saves.SaveSettings(path=path)
    s.set_console("snes", mode="multi", keep=7, initials=True)
    s.set_game('rom:nes:Weird "Name" [!]', mode="off")
    s.save()
    back = saves.load_settings(path)
    assert back.policy_for("x", "snes") == saves.Policy("multi", 7, True)
    assert back.policy_for('rom:nes:Weird "Name" [!]', "nes").mode == "off"


def test_load_missing_or_corrupt_file_gives_defaults(tmp_path):
    assert saves.load_settings(tmp_path / "nope.toml").games == {}
    bad = tmp_path / "bad.toml"
    bad.write_text("this is = = not toml")
    assert saves.load_settings(bad).consoles == {}


# -- store --------------------------------------------------------------------
def _store(tmp_path, sort=True):
    paths = saves.RetroArchPaths(tmp_path / "states", tmp_path / "saves",
                                 sort_states=sort, sort_saves=sort, info_dirs=[])
    return saves.SaveStore(paths, lambda console: {"nes": "nestopia",
                                                   "arcade": "mame2003_plus"}.get(console, ""))


def _auto(store, stem="Tetris", mtime=None, png=True):
    d = store.state_dir("nes")
    d.mkdir(parents=True, exist_ok=True)
    auto = d / f"{stem}.state.auto"
    auto.write_bytes(b"STATE")
    if png:
        (d / f"{stem}.state.auto.png").write_bytes(b"PNG")
    if mtime is not None:
        os.utime(auto, (mtime, mtime))
    return auto


def test_state_dir_uses_core_name_and_sorting(tmp_path):
    assert _store(tmp_path).state_dir("nes") == tmp_path / "states" / "Nestopia"
    assert _store(tmp_path, sort=False).state_dir("nes") == tmp_path / "states"
    assert _store(tmp_path).state_dir("web") is None


def test_core_name_read_from_info_file(tmp_path):
    (tmp_path / "foo_libretro.info").write_text('corename = "Foo Core"\n')
    assert saves.core_display_name("foo", [tmp_path]) == "Foo Core"
    assert saves.core_display_name("snes9x", [tmp_path]) == "Snes9x"  # fallback


def test_slots_lists_only_this_games_numbered_states(tmp_path):
    store = _store(tmp_path)
    d = store.state_dir("nes")
    d.mkdir(parents=True)
    for name in ("Tetris.state", "Tetris.state2", "Tetris.state2.png",
                 "Tetris.state.auto", "Tetris-t.state1", "Tetris2.state",
                 "Tetris.state2.arcadia.json"):
        (d / name).write_text("{}")
    assert sorted(s.slot for s in store.slots("nes", "/r/Tetris.nes")) == [0, 2]


def test_single_mode_overwrites_slot_zero_and_accumulates_playtime(tmp_path):
    store = _store(tmp_path)
    pol = saves.Policy("single")
    _auto(store)
    first = store.finish("nes", "/r/Tetris.nes", pol, None, started_at=0, ended_at=600)
    assert first.slot == 0 and first.path.name == "Tetris.state"
    assert first.thumb is not None and first.playtime == 600
    assert not (store.state_dir("nes") / "Tetris.state.auto").exists()

    _auto(store, png=False)
    second = store.finish("nes", "/r/Tetris.nes", pol, first,
                          started_at=1000, ended_at=1300)
    assert second.slot == 0 and second.playtime == 900
    assert second.thumb is None                       # old screenshot removed
    assert [s.slot for s in store.slots("nes", "/r/Tetris.nes")] == [0]


def test_multi_mode_new_slot_each_time_and_prunes_oldest(tmp_path):
    store = _store(tmp_path)
    pol = saves.Policy("multi", keep=2)
    for i in range(3):
        _auto(store)
        store.finish("nes", "/r/Tetris.nes", pol, None,
                     started_at=0, ended_at=100 + i)
    slots = store.slots("nes", "/r/Tetris.nes")
    assert [s.slot for s in slots] == [3, 2]          # newest first; slot 1 pruned
    assert not (store.state_dir("nes") / "Tetris.state1.png").exists()


def test_prune_never_touches_slot_zero(tmp_path):
    store = _store(tmp_path)
    _auto(store)
    store.finish("nes", "/r/T.nes", saves.Policy("single"), None, 0, 10)  # wrong stem
    _auto(store)
    store.finish("nes", "/r/Tetris.nes", saves.Policy("single"), None, 0, 10)
    _auto(store)
    store.finish("nes", "/r/Tetris.nes", saves.Policy("multi", keep=1), None, 0, 20)
    assert sorted(s.slot for s in store.slots("nes", "/r/Tetris.nes")) == [0, 1]


def test_stale_or_missing_auto_and_off_mode_save_nothing(tmp_path):
    store = _store(tmp_path)
    assert store.finish("nes", "/r/Tetris.nes", saves.Policy("single"),
                        None, 100, 200) is None           # no auto file
    _auto(store, mtime=50)
    assert store.finish("nes", "/r/Tetris.nes", saves.Policy("single"),
                        None, started_at=1000, ended_at=1100) is None   # stale
    _auto(store)
    assert store.finish("nes", "/r/Tetris.nes", saves.Policy("off"),
                        None, 0, 10) is None


def test_initials_and_delete(tmp_path):
    store = _store(tmp_path)
    _auto(store)
    slot = store.finish("nes", "/r/Tetris.nes", saves.Policy("multi"), None, 0, 5)
    store.set_initials(slot, "dmbx")
    again = store.get_slot("nes", "/r/Tetris.nes", slot.slot)
    assert again.initials == "DMB"
    store.delete_slot(again)
    assert store.slots("nes", "/r/Tetris.nes") == []
    assert not again.meta_path.exists()


def test_other_saves_battery_and_mame_hiscores(tmp_path):
    store = _store(tmp_path)
    nes = tmp_path / "saves" / "Nestopia"
    nes.mkdir(parents=True)
    (nes / "Zelda.srm").write_bytes(b"x")
    hi = tmp_path / "saves" / "MAME 2003-Plus" / "mame2003-plus" / "hi"
    hi.mkdir(parents=True)
    (hi / "pacman.hi").write_bytes(b"x")
    assert [o.label for o in store.other_saves("nes", "/r/Zelda.nes")] == [
        "Battery save (in-game progress)"]
    assert [o.path.name for o in store.other_saves("arcade", "/r/pacman.zip")] == [
        "pacman.hi"]


def test_format_helpers():
    assert saves.format_playtime(5400) == "1h 30m"
    assert saves.format_playtime(75) == "1m 15s"
    assert saves.format_age(1000, now=1030) == "just now"
    assert saves.format_age(0, now=86400 * 3) == "3 days ago"


# -- overlay + manager ------------------------------------------------------------
def test_overlay_forces_arcadia_control(tmp_path):
    text = saves.write_save_overlay(tmp_path / "o.cfg", saves.Policy("multi"), 4).read_text()
    assert 'savestate_auto_save = "true"' in text
    assert 'savestate_auto_load = "false"' in text
    assert 'savestate_auto_index = "false"' in text
    assert 'state_slot = "4"' in text
    off = saves.write_save_overlay(tmp_path / "o.cfg", saves.Policy("off")).read_text()
    assert 'savestate_auto_save = "false"' in off


def _item(tmp_path, console="nes", name="Tetris.nes"):
    rom = tmp_path / name
    rom.write_bytes(b"\x00")
    return ContentItem(id=f"rom:{console}:{rom.stem}", title=rom.stem,
                       kind=ContentKind.ROM, target=str(rom), section="Roms",
                       console=console)


def test_manager_prepare_entryslot_only_when_resuming(tmp_path):
    mgr = saves.SaveManager(saves.SaveSettings(), _store(tmp_path), tmp_path / "s.cfg")
    item = _item(tmp_path)
    _, args = mgr.prepare(item, None)
    assert args == []
    slot = saves.SaveSlot(3, tmp_path / "x", 0)
    _, args = mgr.prepare(item, slot)
    assert args == ["--entryslot", "3"]


def test_rom_launcher_applies_overlay_entryslot_and_files_save(tmp_path):
    core = tmp_path / "nestopia_libretro.so"
    core.write_bytes(b"\x00")
    emu = EmulatorConfig(EmuDefaults(libretro_dirs=[str(tmp_path)]),
                         {"nes": ConsoleSpec("nes", "NES", [".nes"], core="nestopia")})
    store = _store(tmp_path)
    mgr = saves.SaveManager(saves.SaveSettings(), store, tmp_path / "saves.cfg")
    item = _item(tmp_path)
    calls = []

    def runner(cmd):
        calls.append(cmd)
        _auto(store)          # RetroArch writes the auto state on quit
        return type("P", (), {"returncode": 0})()

    ticks = iter([100.0, 400.0])
    launcher = RomLauncher(emu, runner=runner, saves=mgr, clock=lambda: next(ticks))
    resume = saves.SaveSlot(0, tmp_path / "prev", 0, playtime=60)
    assert launcher.launch(item, resume=resume).ok
    cmd = calls[0]
    assert str(tmp_path / "saves.cfg") in cmd[cmd.index("--appendconfig") + 1]
    assert cmd[cmd.index("--entryslot") + 1] == "0"
    assert cmd.index("--entryslot") < cmd.index("-L")
    assert launcher.last_save.slot == 0 and launcher.last_save.playtime == 360
