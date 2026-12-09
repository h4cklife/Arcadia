from arcadia.hw.controls import Action
from arcadia.hw.deck import (
    DeckProfile, builtin_profiles, load_deck, save_deck,
)


def _xarcade() -> DeckProfile:
    return builtin_profiles()["xarcade"]


def test_xarcade_menu_keymap():
    p = _xarcade()
    km = p.menu_keymap()
    # P1 joystick drives navigation (arrow keystrokes).
    assert km["up"] == Action.UP and km["down"] == Action.DOWN
    assert km["left"] == Action.LEFT and km["right"] == Action.RIGHT
    # Select = P1 Button 1 (left ctrl) OR P1 Start (key "1").
    assert km["left ctrl"] == Action.SELECT and km["1"] == Action.SELECT
    # Back = P1 Button 2 (left alt); coins = coin buttons "3"/"4".
    assert km["left alt"] == Action.BACK
    assert km["3"] == Action.INSERT_COIN and km["4"] == Action.INSERT_COIN
    assert p.action_for_key("1") == Action.SELECT


def test_xarcade_emulator_input_p1_p2_trackball():
    imap = _xarcade().emulator_input()
    # P1 face buttons (RetroArch key names via pygame_to_retroarch).
    assert imap.player1["b"] == "ctrl" and imap.player1["a"] == "alt"
    assert imap.player1["y"] == "space" and imap.player1["x"] == "shift"
    assert imap.player1["start"] == "num1" and imap.player1["select"] == "num3"
    # P2 is fully populated (RetroArch has no P2 keyboard default).
    assert imap.player2["up"] == "r" and imap.player2["left"] == "d"
    assert imap.player2["start"] == "num2"
    assert imap.trackball is True


def test_calibration_changes_key_and_action():
    p = _xarcade()
    assert p.action_for_key("1") == Action.SELECT
    assert p.set_key("p1_start", "j") is True
    assert p.action_for_key("j") == Action.SELECT   # follows the new key
    assert p.action_for_key("1") is None
    assert p.set_key("nope", "k") is False          # unknown control


def test_load_missing_returns_none_profile(tmp_path):
    p = load_deck(tmp_path / "absent.toml")
    assert p.name == "none"
    assert p.menu_keymap() == {}
    assert p.uses_trackball is False


def test_save_then_load_round_trips_calibration_and_menu(tmp_path):
    p = _xarcade()
    p.set_key("p1_b1", "j")                 # calibrate a button
    p.menu_bindings[Action.SELECT.value] = ["p1_start"]  # narrow select to Start
    path = tmp_path / "deck.toml"
    save_deck(p, path)

    loaded = load_deck(path)
    assert loaded.name == "xarcade"
    assert loaded.key_of("p1_b1") == "j"                 # calibration persisted
    # Select now only on P1 Start ("1"); the menu override persisted too.
    assert loaded.action_for_key("1") == Action.SELECT
    assert loaded.menu_bindings[Action.SELECT.value] == ["p1_start"]


def test_unknown_profile_with_custom_keys(tmp_path):
    path = tmp_path / "deck.toml"
    path.write_text('profile = "mystery"\n[keys]\nboom = "b"\n'
                    '[menu]\nselect = ["boom"]\n')
    p = load_deck(path)
    assert p.name == "mystery"
    assert p.key_of("boom") == "b"
    assert p.action_for_key("b") == Action.SELECT


# -- joystick-kind profile -----------------------------------------------------------
def _joystick() -> DeckProfile:
    return builtin_profiles()["joystick"]


def test_joystick_profile_kind_and_menu_keymap():
    p = _joystick()
    assert p.kind == "joystick"
    km = p.menu_keymap()
    # Menu dispatch works exactly like a keyboard deck: it only ever sees the
    # control's virtual convention key, never the raw joystick signal.
    assert km["up"] == Action.UP and km["return"] == Action.SELECT
    assert p.action_for_key("return") == Action.SELECT


def test_joystick_control_for_joy_lookup():
    p = _joystick()
    c = p.control_for_joy("p1", "hat", "0:up")
    assert c is not None and c.id == "p1_up"
    assert p.control_for_joy("p1", "button", "0") is not None
    assert p.control_for_joy("p2", "hat", "0:up") is not None     # P2 is independent
    assert p.control_for_joy("p1", "button", "99") is None


def test_joystick_calibration_changes_joy_and_action():
    p = _joystick()
    assert p.set_joy("p1_start", "p1", "button", "11") is True
    c = p.control_for_joy("p1", "button", "11")
    assert c is not None and c.id == "p1_start"
    assert p.control_for_joy("p1", "button", "9") is None          # old code no longer matches
    assert p.set_joy("nope", "p1", "button", "1") is False         # unknown control


def test_joystick_emulator_input_is_joypad_map():
    imap = _joystick().emulator_input(p1_joypad_index=0, p2_joypad_index=1)
    assert imap.player1["up"] == ("btn", "h0up")
    assert imap.player1["a"] == ("btn", "1")           # P1 Button 2 (index 1)
    assert imap.player2["left"] == ("btn", "h0left")
    assert imap.p1_joypad_index == 0 and imap.p2_joypad_index == 1


def test_joystick_save_then_load_round_trips_joy_and_pins(tmp_path):
    p = _joystick()
    p.set_joy("p1_b1", "p1", "button", "11")
    p.joy_pins["p1"] = "usb-0000:00:14.0-1/input0"
    p.joy_pins["p2"] = "usb-0000:00:14.0-5/input0"
    path = tmp_path / "deck.toml"
    save_deck(p, path)

    loaded = load_deck(path)
    assert loaded.name == "joystick" and loaded.kind == "joystick"
    assert loaded.control_for_joy("p1", "button", "11").id == "p1_b1"
    assert loaded.joy_pins == {"p1": "usb-0000:00:14.0-1/input0",
                               "p2": "usb-0000:00:14.0-5/input0"}


def test_joystick_l2_r2_controls_exist_and_round_trip(tmp_path):
    p = _joystick()
    assert p.control("p1_l2") is not None and p.control("p1_r2") is not None
    assert p.control("p2_l2") is not None and p.control("p2_r2") is not None
    assert p.control_for_joy("p1", "button", "10").id == "p1_l2"
    assert p.control_for_joy("p1", "button", "11").id == "p1_r2"

    p.set_joy("p1_l2", "p1", "button", "20")
    path = tmp_path / "deck.toml"
    save_deck(p, path)
    loaded = load_deck(path)
    assert loaded.control_for_joy("p1", "button", "20").id == "p1_l2"


def test_joystick_emulator_input_includes_l2_r2():
    imap = _joystick().emulator_input(p1_joypad_index=0, p2_joypad_index=1)
    assert imap.player1["l2"] == ("btn", "10") and imap.player1["r2"] == ("btn", "11")
    assert imap.player2["l2"] == ("btn", "10") and imap.player2["r2"] == ("btn", "11")


def test_keyboard_profile_unaffected_by_joystick_fields():
    # A plain keyboard deck's emulator_input() keeps returning EmulatorInputMap.
    from arcadia.hw.emulator_input import EmulatorInputMap
    assert isinstance(_xarcade().emulator_input(), EmulatorInputMap)
    assert _xarcade().kind == "keyboard" and _xarcade().joy_pins == {}


# -- F4 "Deck profile" picker (ConfigScreen) ------------------------------------------
def test_config_screen_deck_profile_row_cycles_builtins(tmp_path):
    from arcadia.common import saves as savesmod
    from arcadia.common.categories import CategoryMap
    from arcadia.ui.options_screen import ConfigScreen
    paths = savesmod.RetroArchPaths(tmp_path / "s", tmp_path / "v", info_dirs=[])
    mgr = savesmod.SaveManager(savesmod.SaveSettings(),
                               savesmod.SaveStore(paths, lambda c: ""), tmp_path / "o.cfg")
    state = {"name": "xarcade"}

    def get():
        return state["name"]

    def set_(name):
        state["name"] = name

    scr = ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                       deck_profile_get=get, deck_profile_set=set_)
    scr.open()
    kinds = [r[0] for r in scr.rows]
    assert "deck_profile" in kinds
    scr.idx = kinds.index("deck_profile")
    assert scr._row_text(scr.rows[scr.idx]) == ("Deck profile", "xarcade")
    scr.handle(Action.RIGHT)
    assert state["name"] == "joystick"
    assert "restart" in scr.status
    scr.handle(Action.RIGHT)
    assert state["name"] == "none"
    scr.handle(Action.LEFT)
    assert state["name"] == "joystick"


def test_config_screen_without_deck_profile_hooks_has_no_row():
    from arcadia.common.categories import CategoryMap
    from arcadia.ui.options_screen import ConfigScreen
    scr = ConfigScreen(None, CategoryMap(), [], items_provider=lambda: [])
    scr.open()
    assert "deck_profile" not in [r[0] for r in scr.rows]
