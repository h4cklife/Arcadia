from arcadia.common.emulators import ConsoleSpec, EmuDefaults, EmulatorConfig
from arcadia.hw.emulator_input import (
    EmulatorInputMap,
    JoypadInputMap,
    RETROARCH_DEFAULTS,
    hotkeys_to_disable,
    load_emulator_input,
    parse_retroarch_cfg,
    pygame_to_retroarch,
    to_retroarch_cfg,
    to_retroarch_joypad_cfg,
    to_toml,
    write_joypad_overlay,
    write_overlay,
)


def test_hotkeys_to_disable_detects_deck_collisions():
    # X-Arcade default keys that double as RetroArch hotkeys.
    disabled = hotkeys_to_disable(["f", "r", "space", "e", "z", "x"])
    assert "input_toggle_fullscreen" in disabled   # f (P2 Down)
    assert "input_rewind" in disabled              # r (P2 Up)
    assert "input_toggle_fast_forward" in disabled  # space (P1 B3)
    assert "input_hold_fast_forward" in disabled    # space
    assert "input_toggle_slowmotion" in disabled   # e (P2 B5)


def test_hotkeys_to_disable_always_kills_fullscreen():
    # Even with no colliding keys, fullscreen is off (we force borderless).
    assert hotkeys_to_disable([]) == ["input_toggle_fullscreen"]
    assert hotkeys_to_disable(["z", "x", "a", "s"]) == ["input_toggle_fullscreen"]


def test_hotkeys_to_disable_is_stable_and_deduped():
    out = hotkeys_to_disable(["f", "f", "r"])
    assert out == list(dict.fromkeys(out))          # no duplicates
    assert out.count("input_toggle_fullscreen") == 1


def test_hotkeys_to_disable_scans_real_cfg(tmp_path):
    # The installed RetroArch binds "e" to input_hold_slowmotion, not the toggle.
    cfg = tmp_path / "retroarch.cfg"
    cfg.write_text(
        'input_hold_slowmotion = "e"\n'
        'input_hold_slowmotion_btn = "nul"\n'   # joypad sibling -> marks a bind family
        'input_hold_slowmotion_axis = "nul"\n'
        'input_player2_b = "e"\n'               # player bind -> never disabled
        'input_driver = "x"\n'                  # NOT a bind family -> must be left alone
        'input_exit_emulator = "q"\n'
    )
    out = hotkeys_to_disable(["e", "x"], cfg)
    assert "input_hold_slowmotion" in out        # caught from the real cfg
    assert "input_hold_slowmotion_btn" not in out
    assert "input_player2_b" not in out          # player binds are left alone
    assert "input_driver" not in out             # value "x" collides but not a bind


def test_hotkeys_scan_ignores_unused_and_missing_cfg(tmp_path):
    cfg = tmp_path / "retroarch.cfg"
    cfg.write_text('input_exit_emulator = "q"\n')   # q not a deck key here
    assert hotkeys_to_disable(["z", "x"], cfg) == ["input_toggle_fullscreen"]
    # Missing cfg path must not raise.
    hotkeys_to_disable(["z"], tmp_path / "nope.cfg")


def test_player2_and_trackball_overlay():
    imap = EmulatorInputMap(
        player1=dict(RETROARCH_DEFAULTS),
        player2={"up": "r", "down": "f", "a": "s"},
        trackball=True,
    )
    text = to_retroarch_cfg(imap)
    # P1 unchanged from defaults -> no P1 lines emitted.
    assert "input_player1_up" not in text
    # P2 has no RetroArch default, so every set button is emitted.
    assert 'input_player2_up = "r"' in text
    assert 'input_player2_a = "s"' in text
    # Trackball -> mouse index lines for both players.
    assert 'input_player1_mouse_index = "0"' in text
    assert 'input_player2_mouse_index = "0"' in text


def test_source_toml_round_trips_player2_and_trackball(tmp_path):
    imap = EmulatorInputMap(player2={"up": "r", "left": "d"}, trackball=True)
    p = tmp_path / "emulator_input.toml"
    p.write_text(to_toml(imap))
    back = load_emulator_input(p)
    assert back.player2["up"] == "r" and back.player2["left"] == "d"
    assert back.trackball is True


def test_pygame_to_retroarch_translation():
    assert pygame_to_retroarch("return") == "enter"
    assert pygame_to_retroarch("right shift") == "rshift"
    assert pygame_to_retroarch("5") == "num5"
    assert pygame_to_retroarch("a") == "a"          # letters pass through
    assert pygame_to_retroarch("UP") == "up"


def test_defaults_present():
    imap = EmulatorInputMap()
    assert imap.key_for("a") == "x"
    assert imap.key_for("b") == "z"
    assert imap.key_for("start") == "enter"


def test_parse_retroarch_cfg(tmp_path):
    cfg = tmp_path / "retroarch.cfg"
    cfg.write_text(
        'input_player1_a = "n"\n'
        'input_player1_b = "m"\n'
        'video_fullscreen = "true"\n'       # unrelated line ignored
        'input_player2_a = "k"\n'           # player 2 ignored
    )
    got = parse_retroarch_cfg(cfg)
    assert got["a"] == "n" and got["b"] == "m"
    assert "video" not in str(got)


def test_parse_missing_file_is_empty(tmp_path):
    assert parse_retroarch_cfg(tmp_path / "nope.cfg") == {}


def test_load_overlay_source_overrides_defaults(tmp_path):
    src = tmp_path / "emulator_input.toml"
    src.write_text('[player1]\na = "k"\nnonsense = "zz"\n')
    imap = load_emulator_input(src)
    assert imap.key_for("a") == "k"              # overridden
    assert imap.key_for("b") == RETROARCH_DEFAULTS["b"]   # default kept
    assert "nonsense" not in imap.player1        # unknown button dropped


def test_to_retroarch_cfg_only_emits_changed_buttons():
    imap = EmulatorInputMap()
    # Unchanged (all defaults) -> no input lines, just comments.
    assert "input_player1_" not in to_retroarch_cfg(imap)
    # Change one button -> only that line appears.
    imap.rebind("a", "n")
    text = to_retroarch_cfg(imap)
    assert 'input_player1_a = "n"' in text
    assert 'input_player1_b' not in text          # still default -> omitted


def test_build_command_adds_appendconfig_when_overlay_exists(tmp_path):
    overlay = tmp_path / "retroarch-input.cfg"
    write_overlay(EmulatorInputMap(), overlay)
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)],
                             retroarch_args=["-f"], appendconfig=str(overlay)),
        consoles={"nes": ConsoleSpec("nes", "NES", [".nes"], core="fceumm")},
    )
    cmd = emu.build_command("nes", "/roms/x.nes")
    assert "--appendconfig" in cmd
    assert str(overlay) in cmd


def test_to_retroarch_joypad_cfg_renders_btn_hat_axis_and_index():
    jmap = JoypadInputMap(
        player1={"up": ("btn", "h0up"), "a": ("btn", "1"), "l": ("axis", "+0")},
        player2={"down": ("btn", "h0down")},
        p1_joypad_index=0, p2_joypad_index=1,
    )
    text = to_retroarch_joypad_cfg(jmap)
    assert 'input_player1_joypad_index = "0"' in text
    assert 'input_player2_joypad_index = "1"' in text
    assert 'input_player1_up_btn = "h0up"' in text
    assert 'input_player1_a_btn = "1"' in text
    assert 'input_player1_l_axis = "+0"' in text
    assert 'input_player2_down_btn = "h0down"' in text


def test_to_retroarch_joypad_cfg_omits_index_when_unset():
    text = to_retroarch_joypad_cfg(JoypadInputMap(player1={"a": ("btn", "0")}))
    assert "joypad_index" not in text


def test_write_joypad_overlay(tmp_path):
    path = tmp_path / "retroarch-joy.cfg"
    write_joypad_overlay(JoypadInputMap(player1={"a": ("btn", "0")}), path)
    assert 'input_player1_a_btn = "0"' in path.read_text()


def test_build_command_skips_appendconfig_when_missing(tmp_path):
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)],
                             appendconfig=str(tmp_path / "absent.cfg")),
        consoles={"nes": ConsoleSpec("nes", "NES", [".nes"], core="fceumm")},
    )
    cmd = emu.build_command("nes", "/roms/x.nes")
    assert "--appendconfig" not in cmd
