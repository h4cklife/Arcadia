"""Attract-mode game demos: config loading, the any-key exit watcher, and
RomLauncher.play_demo's launch/quit flow (never touches saves/credits)."""

from __future__ import annotations

import threading
import types

from arcadia.common.attract_demos import (
    DemoConfig, DemoGame, add_game, load_demo_games, remove_game, set_default_seconds,
)
from arcadia.common.emulators import ConsoleSpec, EmuDefaults, EmulatorConfig
from arcadia.common.models import ContentItem, ContentKind
from arcadia.hw import exit_combo as ec
from arcadia.launchers.rom import RomLauncher, write_demo_overlay


# -- config loading -----------------------------------------------------------------
def test_load_demo_games_parses_games_and_overrides(tmp_path):
    p = tmp_path / "attract_demos.toml"
    p.write_text(
        'seconds = 30\n'
        '[[game]]\nid = "rom:nes:Super Mario Bros"\n'
        '[[game]]\nid = "rom:arcade:galaga"\nseconds = 40\n'
    )
    cfg = load_demo_games(p)
    assert cfg.default_seconds == 30
    assert [g.id for g in cfg.games] == ["rom:nes:Super Mario Bros", "rom:arcade:galaga"]
    assert cfg.seconds_for(cfg.games[0]) == 30       # default
    assert cfg.seconds_for(cfg.games[1]) == 40       # per-game override


def test_load_demo_games_missing_or_malformed_file_is_empty(tmp_path):
    assert load_demo_games(tmp_path / "missing.toml") == DemoConfig()
    bad = tmp_path / "bad.toml"
    bad.write_text("not valid toml [[[")
    assert load_demo_games(bad) == DemoConfig()


def test_load_demo_games_skips_entries_without_an_id(tmp_path):
    p = tmp_path / "attract_demos.toml"
    p.write_text('[[game]]\nseconds = 10\n[[game]]\nid = "rom:nes:Tetris"\n')
    cfg = load_demo_games(p)
    assert [g.id for g in cfg.games] == ["rom:nes:Tetris"]


def test_set_default_seconds_preserves_games_and_comments(tmp_path):
    p = tmp_path / "attract_demos.toml"
    p.write_text(
        "# a comment\n"
        'seconds = 25\n'
        '[[game]]\nid = "rom:nes:Pacman"\nseconds = 40\n'
    )
    set_default_seconds(p, 60)
    text = p.read_text()
    assert "seconds = 60" in text.splitlines()[1]
    assert "# a comment" in text
    cfg = load_demo_games(p)
    assert cfg.default_seconds == 60
    assert cfg.games == [DemoGame("rom:nes:Pacman", 40)]   # per-game override kept


def test_set_default_seconds_creates_file_and_key_if_missing(tmp_path):
    p = tmp_path / "new" / "attract_demos.toml"
    set_default_seconds(p, 15)
    assert load_demo_games(p).default_seconds == 15


# -- F5 add/remove (DemoConfig.toggle + add_game/remove_game) -----------------------
def test_demo_config_toggle_adds_then_removes():
    cfg = DemoConfig()
    assert cfg.toggle("rom:nes:Tetris") is True
    assert [g.id for g in cfg.games] == ["rom:nes:Tetris"]
    assert cfg.toggle("rom:nes:Tetris") is False
    assert cfg.games == []


def test_add_game_creates_file_then_is_idempotent(tmp_path):
    p = tmp_path / "attract_demos.toml"
    assert add_game(p, "rom:nes:Tetris") is True
    assert add_game(p, "rom:nes:Tetris") is False      # already there: no-op
    cfg = load_demo_games(p)
    assert [g.id for g in cfg.games] == ["rom:nes:Tetris"]
    assert "# Arcadia attract-mode demos" in p.read_text()


def test_add_game_preserves_existing_games_and_comments(tmp_path):
    p = tmp_path / "attract_demos.toml"
    p.write_text(
        "# a hand comment\n"
        'seconds = 25\n'
        '[[game]]\nid = "rom:nes:Pacman"\nseconds = 40\n'
    )
    add_game(p, "rom:nes:Tetris")
    text = p.read_text()
    assert "# a hand comment" in text
    cfg = load_demo_games(p)
    assert cfg.default_seconds == 25
    assert set(g.id for g in cfg.games) == {"rom:nes:Pacman", "rom:nes:Tetris"}
    assert cfg.games[0] == DemoGame("rom:nes:Pacman", 40)   # untouched


def test_remove_game_drops_only_the_matching_block(tmp_path):
    p = tmp_path / "attract_demos.toml"
    p.write_text(
        '[[game]]\nid = "rom:nes:Pacman"\nseconds = 40\n'
        '\n[[game]]\nid = "rom:nes:Tetris"\n'
    )
    assert remove_game(p, "rom:nes:Pacman") is True
    cfg = load_demo_games(p)
    assert [g.id for g in cfg.games] == ["rom:nes:Tetris"]
    assert remove_game(p, "rom:nes:Pacman") is False       # already gone: no-op


def test_remove_game_missing_file_is_a_noop(tmp_path):
    assert remove_game(tmp_path / "missing.toml", "rom:nes:Tetris") is False


# -- F5 "Attract demo" row ------------------------------------------------------------
def test_game_options_f5_demo_row_toggles_and_persists(tmp_path):
    from arcadia.common import saves
    from arcadia.common.categories import CategoryMap
    from arcadia.common.favorites import Favorites
    from arcadia.hw.controls import Action
    from arcadia.ui.options_screen import GameOptionsScreen

    paths = saves.RetroArchPaths(tmp_path / "states", tmp_path / "saves", info_dirs=[])
    mgr = saves.SaveManager(saves.SaveSettings(path=tmp_path / "saves.toml"),
                            saves.SaveStore(paths, lambda c: "nestopia"),
                            tmp_path / "o.cfg")
    rom = tmp_path / "Tetris.nes"
    rom.write_bytes(b"\x00")
    item = ContentItem(id="rom:nes:Tetris", title="Tetris", kind=ContentKind.ROM,
                       target=str(rom), section="Roms", console="nes")
    demo_path = tmp_path / "attract_demos.toml"
    demo_cfg = DemoConfig()
    changes = []
    scr = GameOptionsScreen(mgr, Favorites(tmp_path / "f.toml"), CategoryMap(tmp_path / "c.toml"),
                            demo_cfg=demo_cfg, demo_path=demo_path,
                            on_demo_change=lambda: changes.append(1))
    scr.open(item)
    scr.idx = next(i for i, r in enumerate(scr.rows) if r[0] == "demo")
    scr.handle(Action.SELECT)
    assert demo_cfg.games == [DemoGame("rom:nes:Tetris")]
    assert load_demo_games(demo_path).games == [DemoGame("rom:nes:Tetris")]
    assert changes == [1]

    scr.handle(Action.SELECT)
    assert demo_cfg.games == []
    assert load_demo_games(demo_path).games == []
    assert changes == [1, 1]


# -- any-key exit watcher -------------------------------------------------------------
def test_any_key_tracker_fires_once_then_quiet():
    t = ec.AnyKeyTracker()
    assert t.key(False) is None            # a release never fires
    assert t.key(True) == "fire"
    assert t.key(True) is None             # only once


def _fake_evdev(devices):
    class Dev:
        def __init__(self, path):
            self.path, self.fd = path, 99

        def capabilities(self):
            return {1: devices[self.path]}

        def close(self):
            pass

    return types.SimpleNamespace(
        list_devices=lambda: list(devices),
        InputDevice=Dev,
        ecodes=types.SimpleNamespace(EV_KEY=1, KEY={2: "KEY_1", 30: "KEY_A"}))


def test_any_key_watcher_opens_every_key_capable_device():
    ev = _fake_evdev({"/dev/input/event0": [2], "/dev/input/event1": [30]})
    w = ec.AnyKeyWatcher(evdev_mod=ev)
    assert {d.path for d in w._open_devices()} == {"/dev/input/event0", "/dev/input/event1"}


def test_any_key_watcher_off_without_evdev(monkeypatch):
    monkeypatch.setattr(ec, "_import_evdev", lambda: None)
    assert ec.AnyKeyWatcher().start() is False


# -- write_demo_overlay ---------------------------------------------------------------
def test_write_demo_overlay_redirects_saves_to_scratch(tmp_path):
    overlay = tmp_path / "demo.cfg"
    scratch = tmp_path / ".scratch"
    write_demo_overlay(overlay, scratch)
    text = overlay.read_text()
    assert scratch.is_dir()
    assert f'savefile_directory = "{scratch}"' in text
    assert f'savestate_directory = "{scratch}"' in text
    assert 'config_save_on_exit = "false"' in text


# -- RomLauncher.play_demo -------------------------------------------------------------
class FakeStdin:
    def __init__(self, proc):
        self.proc, self.lines = proc, []

    def write(self, s):
        self.lines.append(s.strip())
        if self.lines.count("QUIT") >= 2:
            self.proc.done.set()

    def flush(self):
        pass

    def close(self):
        pass


class FakeProc:
    def __init__(self):
        self.done = threading.Event()
        self.stdin = FakeStdin(self)
        self.terminated = False

    def wait(self, timeout=None):
        import subprocess
        if not self.done.wait(timeout if timeout is not None else 5):
            if timeout is not None:
                raise subprocess.TimeoutExpired("retroarch", timeout)
        return 0

    def terminate(self):
        self.terminated = True
        self.done.set()

    def kill(self):
        self.done.set()


class FakeSaves:
    """Raises if RomLauncher.play_demo ever touches it — it must not."""

    def prepare(self, *a, **kw):
        raise AssertionError("play_demo must never touch saves")

    def finish(self, *a, **kw):
        raise AssertionError("play_demo must never touch saves")


def _setup(tmp_path, enabled=True, with_cmd=False):
    core = tmp_path / "fceumm_libretro.so"
    core.write_bytes(b"\x00")
    consoles = {"nes": ConsoleSpec("nes", "NES", [".nes"], core="fceumm", enabled=enabled)}
    if with_cmd:
        consoles["ps2"] = ConsoleSpec("ps2", "PS2", [".iso"], cmd=["x", "{rom}"])
    emu = EmulatorConfig(EmuDefaults(libretro_dirs=[str(tmp_path)]), consoles)
    rom = tmp_path / "game.nes"
    rom.write_bytes(b"\x00")
    item = ContentItem(id="rom:nes:game", title="game", kind=ContentKind.ROM,
                       target=str(rom), section="Roms", console="nes")
    calls = {}

    def popen(cmd, **kw):
        calls["cmd"], calls["kw"] = cmd, kw
        return FakeProc()

    launcher = RomLauncher(emu, popen=popen, saves=FakeSaves(),
                           demo_overlay=tmp_path / "demo.cfg",
                           demo_scratch_dir=tmp_path / ".scratch",
                           quit_grace=0.3, quit_gap=0.01)
    return launcher, item, calls


def test_play_demo_times_out_and_quits(tmp_path):
    launcher, item, calls = _setup(tmp_path)
    why = launcher.play_demo(item, seconds=0.02)
    assert why == "timeout"
    assert calls["cmd"][calls["cmd"].index("--appendconfig") + 1].endswith("demo.cfg")


def test_play_demo_any_key_wins_over_timeout(tmp_path):
    launcher, item, _ = _setup(tmp_path)

    class ImmediateWatcher:
        def __init__(self, on_fire):
            self.on_fire = on_fire

        def start(self):
            threading.Thread(target=self.on_fire, daemon=True).start()
            return True

        def stop(self):
            pass

    why = launcher.play_demo(item, seconds=5, any_key_factory=ImmediateWatcher)
    assert why == "key"


def test_play_demo_skips_disabled_or_cmd_console(tmp_path):
    launcher, item, calls = _setup(tmp_path, enabled=False)
    assert launcher.play_demo(item, seconds=1) == "error"
    assert calls == {}

    launcher, _, calls = _setup(tmp_path, with_cmd=True)
    item2 = ContentItem(id="rom:ps2:x", title="x", kind=ContentKind.ROM,
                       target=str(tmp_path / "x.iso"), section="Roms", console="ps2")
    (tmp_path / "x.iso").write_bytes(b"\x00")
    assert launcher.play_demo(item2, seconds=1) == "error"
    assert calls == {}


def test_play_demo_without_configured_overlay_is_a_noop():
    emu = EmulatorConfig(EmuDefaults(), {})
    launcher = RomLauncher(emu)
    item = ContentItem(id="rom:nes:x", title="x", kind=ContentKind.ROM,
                       target="/no/such/file", section="Roms", console="nes")
    assert launcher.play_demo(item, seconds=1) == "error"
