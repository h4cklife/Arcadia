"""Control presets (config/presets/controls/): list, apply, save, detect, F4 row."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from arcadia.common import control_presets as CP
from arcadia.hw.controls import Action
from arcadia.hw.deck import builtin_profiles, load_deck, save_deck

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = ROOT / "config" / "presets" / "controls"


@pytest.fixture
def cfg(tmp_path):
    """A config dir with a copy of the shipped presets and X-Arcade files."""
    shutil.copytree(SHIPPED, tmp_path / "presets" / "controls")
    for f in CP.REQUIRED:
        shutil.copy(SHIPPED / "xarcade" / f, tmp_path / f)
    return tmp_path


def test_shipped_presets_list_with_labels():
    presets = CP.list_presets(ROOT / "config")
    assert [p.name for p in presets][:1] == ["xarcade"]
    names = {p.name: p for p in presets}
    assert {"xarcade", "dragonrise"} <= set(names)
    assert names["xarcade"].label == "X-Arcade"
    assert "DragonRise" in names["dragonrise"].label and names["dragonrise"].description


def test_xarcade_preset_is_the_stock_profile(tmp_path):
    """The X-Arcade preset is exactly what Arcadia writes for its built-in
    X-Arcade profile (so a fresh install = the stock deck)."""
    save_deck(builtin_profiles()["xarcade"], tmp_path / "deck.toml")
    assert (SHIPPED / "xarcade" / "deck.toml").read_text() == \
        (tmp_path / "deck.toml").read_text()
    deck = load_deck(SHIPPED / "xarcade" / "deck.toml")
    assert deck.name == "xarcade" and deck.kind == "keyboard"
    assert "input_player1_a" in (SHIPPED / "xarcade" / "retroarch-input.cfg").read_text()


def test_dragonrise_preset_is_a_calibrated_joystick_deck():
    deck = load_deck(SHIPPED / "dragonrise" / "deck.toml")
    assert deck.name == "joystick" and deck.kind == "joystick"
    assert set(deck.joy_pins) == {"p1", "p2"}
    assert deck.control("p1_l2").joy_code and deck.control("p2_r2").joy_code
    assert "p1_coin" in deck.menu_bindings["insert_coin"]


def test_apply_copies_and_backs_up(cfg):
    assert CP.current_preset(cfg) == "xarcade"
    assert CP.apply_preset(cfg, "xarcade") == []                 # already current
    done = CP.apply_preset(cfg, "dragonrise")
    assert "installed deck.toml" in done and "backed up deck.toml -> deck.toml.bak" in done
    assert (cfg / "deck.toml").read_bytes() == \
        (SHIPPED / "dragonrise" / "deck.toml").read_bytes()
    assert (cfg / "deck.toml.bak").read_bytes() == \
        (SHIPPED / "xarcade" / "deck.toml").read_bytes()
    assert CP.current_preset(cfg) == "dragonrise"
    (cfg / "deck.toml").write_text((cfg / "deck.toml").read_text() + "\n# tweak\n")
    assert CP.current_preset(cfg) is None                         # recalibrated = custom


def test_vpinball_buttons_travel_with_a_preset(cfg):
    vb = 'joy_keys = { p1_b3 = "left ctrl" }\n'
    (cfg / "presets" / "controls" / "dragonrise" / "vpinball_buttons.toml").write_text(vb)
    CP.apply_preset(cfg, "dragonrise")
    assert (cfg / "vpinball_buttons.toml").read_text() == vb
    assert CP.current_preset(cfg) == "dragonrise"
    done = CP.apply_preset(cfg, "xarcade")                        # preset has none
    assert not (cfg / "vpinball_buttons.toml").exists()
    assert (cfg / "vpinball_buttons.toml.bak").read_text() == vb
    assert any("removed vpinball_buttons.toml" in d for d in done)


def test_unknown_or_incomplete_preset_refused(cfg):
    with pytest.raises(CP.PresetError):
        CP.apply_preset(cfg, "nope")
    half = cfg / "presets" / "controls" / "half"
    half.mkdir()
    (half / "deck.toml").write_text('profile = "none"\n')       # no retroarch-input.cfg
    assert "half" not in [p.name for p in CP.list_presets(cfg)]
    with pytest.raises(CP.PresetError):
        CP.apply_preset(cfg, "half")


def test_save_preset_round_trips(cfg):
    CP.apply_preset(cfg, "dragonrise")
    (cfg / "vpinball_buttons.toml").write_text('joy_keys = { p1_b4 = "return" }\n')
    written = CP.save_preset(cfg, "mine", label="My cabinet")
    assert set(written) == {"deck.toml", "retroarch-input.cfg", "vpinball_buttons.toml",
                            "preset.toml"}
    assert CP.get_preset(cfg, "mine").label == "My cabinet"
    CP.apply_preset(cfg, "xarcade")
    CP.apply_preset(cfg, "mine")
    assert (cfg / "vpinball_buttons.toml").read_text() == 'joy_keys = { p1_b4 = "return" }\n'
    assert CP.current_preset(cfg) in ("mine", "dragonrise")
    # saving again keeps preset.toml and drops a file that's gone from config/
    (cfg / "vpinball_buttons.toml").unlink()
    assert "preset.toml" not in CP.save_preset(cfg, "mine")
    assert not (cfg / "presets" / "controls" / "mine" / "vpinball_buttons.toml").exists()
    (cfg / "deck.toml").unlink()
    with pytest.raises(CP.PresetError):
        CP.save_preset(cfg, "mine")


def test_cli(cfg, capsys):
    assert CP.main(["list", "--config-dir", str(cfg)]) == 0
    assert "dragonrise" in capsys.readouterr().out
    assert CP.main(["apply", "dragonrise", "--config-dir", str(cfg)]) == 0
    assert CP.main(["current", "--config-dir", str(cfg)]) == 0
    assert capsys.readouterr().out.strip().endswith("dragonrise")
    assert CP.main(["apply", "nope", "--config-dir", str(cfg)]) == 2


def test_f4_deck_profile_row_cycles_presets(tmp_path):
    from arcadia.common import saves as savesmod
    from arcadia.common.categories import CategoryMap
    from arcadia.ui.options_screen import ConfigScreen
    paths = savesmod.RetroArchPaths(tmp_path / "s", tmp_path / "v", info_dirs=[])
    mgr = savesmod.SaveManager(savesmod.SaveSettings(),
                               savesmod.SaveStore(paths, lambda c: ""), tmp_path / "o.cfg")
    choices = [("preset:xarcade", "X-Arcade"),
               ("preset:dragonrise", "DragonRise joysticks (Arcadia cabinet)"),
               ("joystick", "Joystick (calibrate in F3)"), ("none", "None")]
    state = {"key": "custom:joystick"}
    scr = ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                       deck_profile_get=lambda: state["key"],
                       deck_profile_set=lambda k: state.update(key=k),
                       deck_profile_choices=lambda: choices)
    scr.open()
    kinds = [r[0] for r in scr.rows]
    scr.idx = kinds.index("deck_profile")
    assert scr._row_text(scr.rows[scr.idx]) == ("Deck profile", "joystick (custom)")
    scr.handle(Action.RIGHT)                                      # custom -> first + 1
    assert state["key"] == "preset:dragonrise"
    assert scr._row_text(scr.rows[scr.idx]) == ("Deck profile",
                                                "DragonRise joysticks (Arcadia cabinet)")
    assert "restart" in scr.status
    scr.handle(Action.LEFT)
    assert state["key"] == "preset:xarcade"
    scr.handle(Action.LEFT)
    assert state["key"] == "none"
