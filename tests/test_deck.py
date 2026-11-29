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
