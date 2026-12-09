"""Deck exit-game combo: hold logic, device filtering, deck config, ROM quit flow."""

from __future__ import annotations

import threading
import types

from arcadia.common.emulators import ConsoleSpec, EmuDefaults, EmulatorConfig
from arcadia.common.models import ContentItem, ContentKind
from arcadia.hw import exit_combo as ec
from arcadia.hw.deck import builtin_profiles, load_deck, save_deck
from arcadia.launchers.rom import RomLauncher


# -- key names ----------------------------------------------------------------------
def test_evdev_key_names_match_deck_profile_names():
    assert ec.evdev_key_name("KEY_1") == "1"
    assert ec.evdev_key_name("KEY_A") == "a"
    assert ec.evdev_key_name("KEY_LEFTCTRL") == "left ctrl"
    assert ec.evdev_key_name("KEY_SPACE") == "space"
    assert ec.evdev_key_name("KEY_LEFTBRACE") == "["
    assert ec.evdev_key_name("KEY_UP") == "up"


# -- hold state machine -------------------------------------------------------------
def test_quick_press_together_never_fires():
    t = ec.ComboTracker({"1", "2"}, hold=1.5)
    assert t.key("1", True, 0.0) is None
    assert t.key("2", True, 0.1) == "arm"
    assert t.tick(0.9) is None
    assert t.key("2", False, 1.0) == "cancel"          # 2-player start: safe
    assert t.tick(5.0) is None


def test_hold_fires_once_then_rearms_after_release():
    t = ec.ComboTracker({"1", "2"}, hold=1.5)
    t.key("1", True, 0.0)
    assert t.key("2", True, 0.0) == "arm"
    assert t.tick(1.4) is None
    assert t.tick(1.5) == "fire"
    assert t.tick(3.0) is None                          # only once per hold
    assert t.key("1", False, 3.1) is None               # no "cancel" after firing
    t.key("1", True, 4.0)
    assert t.tick(5.6) == "fire"                        # a fresh hold works again


def test_single_key_or_other_keys_do_nothing():
    t = ec.ComboTracker({"1", "2"}, hold=1.0)
    assert t.key("1", True, 0) is None and t.tick(10) is None
    assert t.key("a", True, 0) is None


def test_watcher_callbacks_and_autorepeat():
    now = {"t": 0.0}
    seen = []
    w = ec.DeckExitWatcher({"1", "2"}, 1.0, on_arm=lambda: seen.append("arm"),
                           on_cancel=lambda: seen.append("cancel"),
                           on_fire=lambda: seen.append("fire"), clock=lambda: now["t"])
    w.handle_key("KEY_1", 1)
    w.handle_key("KEY_2", 1)
    w.handle_key("KEY_2", 2)                            # autorepeat ignored
    now["t"] = 1.2
    w.poll()
    assert seen == ["arm", "fire"]


def test_callback_errors_never_escape():
    def boom():
        raise RuntimeError("x")
    w = ec.DeckExitWatcher({"1"}, 0.5, on_arm=boom, clock=lambda: 0.0)
    w.handle_key("KEY_1", 1)                            # no exception


# -- devices / availability ---------------------------------------------------------
def _fake_evdev(devices):
    class Dev:
        def __init__(self, path):
            self.path, self.fd = path, 99
            self.closed = False

        def capabilities(self):
            return {1: devices[self.path]}

        def close(self):
            self.closed = True

    return types.SimpleNamespace(
        list_devices=lambda: list(devices),
        InputDevice=Dev,
        ecodes=types.SimpleNamespace(EV_KEY=1, KEY={2: "KEY_1", 3: "KEY_2", 30: "KEY_A"}))


def test_open_devices_picks_only_devices_with_combo_keys():
    ev = _fake_evdev({"/dev/input/event19": [2, 3, 30], "/dev/input/event3": [30]})
    w = ec.DeckExitWatcher({"1", "2"}, 1.0, evdev_mod=ev)
    assert [d.path for d in w._open_devices()] == ["/dev/input/event19"]


def test_start_off_without_evdev_or_devices(monkeypatch):
    monkeypatch.setattr(ec, "_import_evdev", lambda: None)
    assert ec.DeckExitWatcher({"1", "2"}, 1.0).start() is False
    assert ec.availability()[0] is False
    no_devs = _fake_evdev({})
    assert ec.DeckExitWatcher({"1", "2"}, 1.0, evdev_mod=no_devs).start() is False
    ok, why = ec.availability(no_devs)
    assert not ok and "input" in why
    assert ec.availability(_fake_evdev({"/dev/input/event19": [2]}))[0] is True


# -- deck profile config ------------------------------------------------------------
def test_deck_exit_defaults_and_round_trip(tmp_path):
    deck = builtin_profiles()["xarcade"]
    assert deck.exit_keys() == {"1", "2"} and deck.exit_hold == 1.5 and deck.exit_enabled
    assert deck.exit_label() == "P1 Start + P2 Start"
    deck.exit_hold, deck.exit_enabled = 2.0, False
    path = tmp_path / "deck.toml"
    save_deck(deck, path)
    back = load_deck(path)
    assert back.exit_hold == 2.0 and back.exit_enabled is False
    assert back.exit_combo == ["p1_start", "p2_start"]


def test_old_deck_file_gets_exit_defaults_and_bad_values_clamp(tmp_path):
    p = tmp_path / "deck.toml"
    p.write_text('profile = "xarcade"\n')
    assert load_deck(p).exit_enabled is True
    p.write_text('profile = "xarcade"\n[exit]\nhold = 99\n')
    assert load_deck(p).exit_hold == 5.0
    assert builtin_profiles()["none"].exit_keys() == set()     # no deck -> no combo


# -- ROM launcher quit flow ---------------------------------------------------------
class FakeStdin:
    def __init__(self, proc):
        self.proc, self.lines = proc, []

    def write(self, s):
        self.lines.append(s.strip())
        if self.lines.count("QUIT") >= 2 and self.proc.honours_quit:
            self.proc.done.set()

    def flush(self):
        pass

    def close(self):
        pass


class FakeProc:
    def __init__(self, honours_quit=True):
        self.honours_quit = honours_quit
        self.done = threading.Event()
        self.stdin = FakeStdin(self)
        self.returncode = 0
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


def _setup(tmp_path, proc):
    core = tmp_path / "nestopia_libretro.so"
    core.write_bytes(b"\x00")
    emu = EmulatorConfig(EmuDefaults(libretro_dirs=[str(tmp_path)]),
                         {"nes": ConsoleSpec("nes", "NES", [".nes"], core="nestopia")})
    rom = tmp_path / "Tetris.nes"
    rom.write_bytes(b"\x00")
    item = ContentItem(id="rom:nes:Tetris", title="Tetris", kind=ContentKind.ROM,
                       target=str(rom), section="Roms", console="nes")
    calls = {}

    def popen(cmd, **kw):
        calls["cmd"], calls["kw"] = cmd, kw
        return proc

    def watch(on_arm, on_cancel, on_fire):
        class W:
            def start(self):
                threading.Thread(target=lambda: (on_arm(), on_fire()), daemon=True).start()
                return True

            def stop(self):
                calls["stopped"] = True
        return W()

    launcher = RomLauncher(emu, exit_watch=watch, popen=popen,
                           session_overlay=tmp_path / "session.cfg",
                           quit_grace=0.3, quit_gap=0.01)
    return launcher, item, calls


def test_combo_sends_quit_twice_over_stdin(tmp_path):
    proc = FakeProc()
    launcher, item, calls = _setup(tmp_path, proc)
    assert launcher.launch(item).ok
    assert proc.stdin.lines == ["SHOW_MSG Hold to exit...", "SHOW_MSG Exiting...",
                                "QUIT", "QUIT"]
    assert launcher.exited_by_combo and calls["stopped"]
    cmd = calls["cmd"]
    assert str(tmp_path / "session.cfg") in cmd[cmd.index("--appendconfig") + 1]
    assert 'stdin_cmd_enable = "true"' in (tmp_path / "session.cfg").read_text()
    assert calls["kw"]["stdin"] is not None


def test_combo_falls_back_to_terminate_if_quit_ignored(tmp_path):
    proc = FakeProc(honours_quit=False)
    launcher, item, _ = _setup(tmp_path, proc)
    launcher.launch(item)
    assert proc.terminated


def test_no_watcher_means_plain_run(tmp_path):
    proc = FakeProc()
    launcher, item, calls = _setup(tmp_path, proc)
    launcher.exit_watch = None
    ran = []
    launcher._runner = lambda cmd: ran.append(cmd) or types.SimpleNamespace(returncode=0)
    assert launcher.launch(item).ok and ran and "cmd" not in calls


# -- F3 deck screen row -------------------------------------------------------------
def test_deck_screen_exit_row(tmp_path):
    from arcadia.hw.emulator_input import EmulatorInputMap
    from arcadia.ui.deck_screen import DeckScreen
    deck = builtin_profiles()["xarcade"]
    scr = DeckScreen(deck, tmp_path / "deck.toml", EmulatorInputMap(),
                     tmp_path / "src.toml", tmp_path / "ov.cfg")
    scr.idx = scr.rows.index(("exit", None))
    scr.handle_keydown("right")
    assert deck.exit_hold == 2.0
    scr.handle_keydown("left")
    scr.handle_keydown("left")
    assert deck.exit_hold == 1.0
    scr.handle_keydown("return")
    assert deck.exit_enabled is False and not scr.capturing
    assert load_deck(tmp_path / "deck.toml").exit_enabled is False


# -- F3 deck screen: joystick-kind profile -------------------------------------------
def test_deck_screen_joystick_device_assignment_and_calibration(tmp_path):
    from arcadia.hw.emulator_input import EmulatorInputMap
    from arcadia.ui.deck_screen import DeckScreen
    deck = builtin_profiles()["joystick"]
    clock = [0.0]
    scr = DeckScreen(deck, tmp_path / "deck.toml", EmulatorInputMap(),
                     tmp_path / "src.toml", tmp_path / "ov.cfg",
                     clock=lambda: clock[0])
    assert scr.rows[2] == ("device", "p1") and scr.rows[3] == ("device", "p2")

    scr.idx = scr.rows.index(("device", "p1"))
    scr.handle_keydown("return")
    assert scr.assigning == "p1"
    scr.handle_device_identify("usb-0000:00:14.0-1/input0", "DragonRise Generic USB Joystick")
    assert scr.assigning is None
    assert deck.joy_pins["p1"] == "usb-0000:00:14.0-1/input0"
    assert load_deck(tmp_path / "deck.toml").joy_pins["p1"] == "usb-0000:00:14.0-1/input0"

    # A stray keyboard press while assigning must not be mistaken for a press.
    scr.idx = scr.rows.index(("device", "p2"))
    scr.handle_keydown("return")
    scr.handle_keydown("a")
    assert scr.assigning == "p2"          # unaffected by the keyboard key
    scr.handle_keydown("escape")
    assert scr.assigning is None and "cancelled" in scr.status

    # Per-control calibration: select P1 Button 1, press Enter, then a raw
    # joystick signal (not a keyboard key) completes it.
    ctrl = deck.control("p1_b1")
    scr.idx = scr.rows.index(("control", ctrl))
    scr.handle_keydown("return")
    assert scr.capturing is True
    scr.handle_keydown("x")               # ignored: this profile is joystick-kind
    assert scr.capturing is True
    scr.handle_joy_identify("p1", "button", "11")
    clock[0] = 10.0            # past the debounce window (see DeckScreen.tick)
    scr.tick()
    assert scr.capturing is False
    assert deck.control_for_joy("p1", "button", "11") is ctrl


def test_deck_screen_joystick_apply_writes_joypad_overlay(tmp_path):
    from arcadia.hw.emulator_input import EmulatorInputMap
    from arcadia.ui.deck_screen import DeckScreen
    deck = builtin_profiles()["joystick"]
    overlay = tmp_path / "ov.cfg"
    scr = DeckScreen(deck, tmp_path / "deck.toml", EmulatorInputMap(),
                     tmp_path / "src.toml", overlay)
    scr.idx = scr.rows.index(("apply", None))
    scr.handle_keydown("return")
    text = overlay.read_text()
    assert 'input_player1_up_btn = "h0up"' in text
    assert "applied" in scr.status
