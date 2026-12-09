"""Per-game control layouts (pinball flippers) + the settings-leak guard."""

from __future__ import annotations

import json

from arcadia.common import layouts as L
from arcadia.common.models import ContentItem, ContentKind
from arcadia.hw.deck import builtin_profiles
from arcadia.launchers.rom import write_session_overlay

DECK = builtin_profiles()["xarcade"]


def _item(console="nes", stem="Pinball"):
    return ContentItem(id=f"rom:{console}:{stem}", title=stem, kind=ContentKind.ROM,
                       target=f"/r/{console}/{stem}.nes", section="Roms", console=console)


def _mgr(tmp_path, enabled=True, choices=None):
    on, defs = L.load_layouts(tmp_path / "missing.toml")
    return L.LayoutManager(defs, enabled and on,
                           L.GameLayouts(tmp_path / "gl.toml", choices or {}),
                           tmp_path / "remaps", lambda c: {"nes": "Nestopia",
                                                           "snes": "Snes9x"}.get(c),
                           tmp_path / "manifest.json")


# A keyboard-source layout (deck controls) still exercises the remap path.
KEY_LAYOUT = L.Layout("keys", "Key flippers", ["Pinball"], "msg",
                      {"nes": {"flippers": {"coin1": "left", "coin2": "a"}, "move": {}}})


def _key_mgr(tmp_path, choices=None):
    m = _mgr(tmp_path, choices=choices)
    m.layouts = {"keys": KEY_LAYOUT}
    return m


# -- definitions ----------------------------------------------------------------------
def test_builtin_and_shipped_layouts_match_and_use_mouse_clicks():
    on, shipped = L.load_layouts(L.Path(__file__).parent.parent / "config" / "control_layouts.toml")
    _, builtin = L.load_layouts("/nonexistent.toml")
    assert on is True
    assert shipped["pinball"].consoles == builtin["pinball"].consoles
    nes = builtin["pinball"].consoles["nes"]
    assert nes["flippers"] == {"mouse_left": "left", "mouse_right": "a"}   # pad + A
    assert nes["joy_flippers"] == {"p1_l2": "left", "p1_r2": "left", "p2_l2": "a", "p2_r2": "a"}
    assert not nes["move"]                       # coin/Select buttons are never moved


def test_load_disabled_and_bad_targets(tmp_path):
    p = tmp_path / "cl.toml"
    p.write_text('enabled = false\n[layout.x]\nname = "X"\ncategories = ["Pinball"]\n'
                 '[layout.x.console.nes]\nflippers = { coin1 = "warp", coin2 = "a" }\n')
    on, defs = L.load_layouts(p)
    assert on is False
    assert defs["x"].consoles["nes"]["flippers"] == {"coin2": "a"}  # invalid target dropped


def test_game_choices_round_trip(tmp_path):
    g = L.GameLayouts(tmp_path / "gl.toml")
    g.set("rom:nes:Pinball", "standard")
    g.set('rom:nes:Odd "x"', "pinball")
    back = L.GameLayouts.load(tmp_path / "gl.toml")
    assert back.get("rom:nes:Pinball") == "standard" and back.get('rom:nes:Odd "x"') == "pinball"
    back.set("rom:nes:Pinball", "auto")
    assert L.GameLayouts.load(tmp_path / "gl.toml").get("rom:nes:Pinball") == "auto"


# -- which layout ---------------------------------------------------------------------
def test_layout_for_auto_standard_chosen_disabled(tmp_path):
    m = _mgr(tmp_path)
    assert m.layout_for(_item(), "Pinball")[0].key == "pinball"
    assert m.layout_for(_item(), "Puzzle")[0] is None
    m.choices.set("rom:nes:Pinball", "standard")
    assert m.layout_for(_item(), "Pinball")[0] is None
    m.choices.set("rom:nes:Other", "pinball")
    assert m.layout_for(_item(stem="Other"), "Puzzle")[0].key == "pinball"
    assert _mgr(tmp_path, enabled=False).layout_for(_item(), "Pinball")[0] is None


# -- plan -----------------------------------------------------------------------------
def test_pinball_plan_adds_mouse_bindings_and_touches_nothing_else():
    lay = L.load_layouts("/none")[1]["pinball"]
    nes = L.build_plan(lay, "nes", DECK)
    assert nes.overlay == ['input_player1_left_mbtn = "1"', 'input_player1_a_mbtn = "2"']
    assert nes.remap == {}
    assert not any("select" in line or "num3" in line or "num4" in line for line in nes.overlay)
    snes = L.build_plan(lay, "snes", DECK)
    assert snes.overlay == ['input_player1_l_mbtn = "1"', 'input_player1_r_mbtn = "2"']
    assert L.build_plan(lay, "n64", DECK) is None


JOY_DECK = builtin_profiles()["joystick"]


def test_joy_flippers_plan_bridges_each_board_to_its_own_flipper():
    lay = L.load_layouts("/none")[1]["pinball"]
    nes = L.build_plan(lay, "nes", JOY_DECK)
    assert nes.overlay == ['input_player1_left = "insert"', 'input_player1_a = "home"']
    assert nes.remap == {}
    assert nes.bridge == {"p1_l2": "insert", "p1_r2": "insert", "p2_l2": "home", "p2_r2": "home"}
    snes = L.build_plan(lay, "snes", JOY_DECK)
    assert snes.overlay == ['input_player1_l = "insert"', 'input_player1_r = "home"']
    assert snes.bridge == {"p1_l2": "insert", "p1_r2": "insert", "p2_l2": "home", "p2_r2": "home"}
    assert L.build_plan(lay, "n64", JOY_DECK) is None


def test_joy_flippers_prepare_writes_overlay_and_bridge_no_remap(tmp_path):
    m = _mgr(tmp_path)
    lines, msg, bridge = m.prepare(_item(), "Pinball", JOY_DECK)
    assert lines == ['input_player1_left = "insert"', 'input_player1_a = "home"']
    assert bridge == {"p1_l2": "insert", "p1_r2": "insert", "p2_l2": "home", "p2_r2": "home"}
    rmp = tmp_path / "remaps" / "Nestopia" / "Pinball.rmp"
    assert not rmp.exists()


def test_joy_flippers_non_pinball_game_gets_nothing(tmp_path):
    assert _mgr(tmp_path).prepare(_item(stem="Tetris"), "Puzzle", JOY_DECK) == ([], None, {})


def test_key_source_plan_uses_carriers_or_direct_binding():
    plan = L.build_plan(KEY_LAYOUT, "nes", DECK)
    assert plan.overlay == ['input_player1_l2 = "num3"', 'input_player1_r2 = "num4"']
    assert plan.remap == {"l2": L.RETRO_IDS["left"], "r2": L.RETRO_IDS["a"]}
    direct = L.build_plan(KEY_LAYOUT, "nes", DECK, use_remap=False)
    assert direct.overlay == ['input_player1_left = "num3"', 'input_player1_a = "num4"']


# -- remap files (ownership is the safety rule) ----------------------------------------
def test_pinball_creates_no_remap_files_and_cleans_old_ones(tmp_path):
    m = _key_mgr(tmp_path)
    m.prepare(_item(), "Pinball", DECK)                       # old keyboard layout
    rmp = tmp_path / "remaps" / "Nestopia" / "Pinball.rmp"
    assert rmp.is_file()
    m.layouts = L.load_layouts("/none")[1]                    # switch to mouse layout
    lines, msg, bridge = m.prepare(_item(), "Pinball", DECK)
    assert lines == ['input_player1_left_mbtn = "1"', 'input_player1_a_mbtn = "2"']
    assert not rmp.exists() and "click" in msg                # old remap removed
    assert bridge == {}


def test_key_layout_writes_owned_remap_and_cleans_up(tmp_path):
    m = _key_mgr(tmp_path)
    m.prepare(_item(), "Pinball", DECK)
    rmp = tmp_path / "remaps" / "Nestopia" / "Pinball.rmp"
    assert 'input_player1_btn_l2 = "6"' in rmp.read_text()
    assert str(rmp) in json.loads((tmp_path / "manifest.json").read_text())
    m.choices.set("rom:nes:Pinball", "standard")
    assert m.prepare(_item(), "Pinball", DECK) == ([], None, {})
    assert not rmp.exists()


def test_users_own_remap_is_never_touched(tmp_path):
    m = _key_mgr(tmp_path)
    rmp = tmp_path / "remaps" / "Nestopia" / "Pinball.rmp"
    rmp.parent.mkdir(parents=True)
    rmp.write_text("mine\n")
    lines, _, _ = m.prepare(_item(), "Pinball", DECK)
    assert rmp.read_text() == "mine\n" and lines[0] == 'input_player1_left = "num3"'
    m.choices.set("rom:nes:Pinball", "standard")
    m.prepare(_item(), "Pinball", DECK)
    m.layouts = L.load_layouts("/none")[1]
    m.choices.set("rom:nes:Pinball", "auto")
    m.prepare(_item(), "Pinball", DECK)
    assert rmp.read_text() == "mine\n"                        # never deleted, ever


def test_remove_all_remaps(tmp_path):
    m = _key_mgr(tmp_path)
    m.prepare(_item(), "Pinball", DECK)
    m.prepare(_item(stem="Pinball_quest"), "Pinball", DECK)
    assert m.remove_all_remaps() == 2
    assert not list((tmp_path / "remaps").rglob("*.rmp"))


def test_non_pinball_game_gets_nothing(tmp_path):
    assert _mgr(tmp_path).prepare(_item(stem="Tetris"), "Puzzle", DECK) == ([], None, {})


# -- settings-leak guard --------------------------------------------------------------
def test_session_overlay_always_blocks_saving_back_to_retroarch_cfg(tmp_path):
    text = write_session_overlay(tmp_path / "s.cfg", stdin=False,
                                 extra=['input_player1_l2 = "num3"']).read_text()
    assert 'config_save_on_exit = "false"' in text
    assert 'remap_save_on_exit = "false"' in text
    assert "stdin_cmd_enable" not in text and 'input_player1_l2 = "num3"' in text


# -- F5 row ---------------------------------------------------------------------------
def test_f5_layout_row(tmp_path):
    from arcadia.common import saves
    from arcadia.common.categories import CategoryMap
    from arcadia.common.favorites import Favorites
    from arcadia.hw.controls import Action
    from arcadia.ui.options_screen import GameOptionsScreen
    m = _mgr(tmp_path)
    cats = CategoryMap()
    cats.set("rom:nes:Pinball", "Pinball")
    paths = saves.RetroArchPaths(tmp_path / "st", tmp_path / "sv", info_dirs=[])
    mgr = saves.SaveManager(saves.SaveSettings(), saves.SaveStore(paths, lambda c: ""),
                            tmp_path / "o.cfg")
    scr = GameOptionsScreen(mgr, Favorites(), cats, layouts=m)
    scr.open(_item())
    scr.idx = next(i for i, r in enumerate(scr.rows) if r[0] == "layout")
    assert scr._row_text(scr.rows[scr.idx])[1] == "Auto → Pinball flippers"
    scr.handle(Action.RIGHT)                                  # auto -> standard
    assert m.choices.get("rom:nes:Pinball") == "standard"
    scr.handle(Action.RIGHT)                                  # -> pinball
    assert scr._row_text(scr.rows[scr.idx])[1] == "Pinball flippers"


# -- PC Games: B4 fire, B7/B8 weapons (per engine) ------------------------------------
def _pc_item(name, ext):
    return ContentItem(id=f"rom:pc:{name}", title=name, kind=ContentKind.ROM,
                       target=f"/r/pc/{name}{ext}", section="Roms", console="pc")


def _pc_mgr(tmp_path, choices=None):
    on, defs = L.load_layouts(L.Path(__file__).parent.parent / "config" / "control_layouts.toml")
    cores = {".wad": "prboom", ".wl1": "ecwolf", ".wl6": "ecwolf", ".pak": "tyrquake"}
    return L.LayoutManager(defs, on, L.GameLayouts(tmp_path / "gl.toml", choices or {}),
                           tmp_path / "remaps", lambda c, t=None: "x",
                           tmp_path / "manifest.json",
                           core_id=lambda c, t=None: cores.get(L.Path(t or "").suffix,
                                                               "dosbox_pure"))


def test_pc_layout_shipped_matches_builtin():
    _, shipped = L.load_layouts(L.Path(__file__).parent.parent / "config" / "control_layouts.toml")
    _, builtin = L.load_layouts("/nonexistent.toml")
    for defs in (shipped, builtin):
        pc = defs["pc"]
        assert pc.auto_consoles == ["pc"] and pc.direct
    assert shipped["pc"].consoles == builtin["pc"].consoles


def test_pc_doom_gets_weapon_buttons_only(tmp_path):
    lines, msg, _ = _pc_mgr(tmp_path).prepare(_pc_item("doom1", ".wad"), "Shooter", DECK)
    assert lines == ['input_player1_l2 = "c"', 'input_player1_r2 = "num5"']
    assert "B4 = fire" in msg


def test_pc_wolfenstein_fires_on_b4_and_switches_weapons(tmp_path):
    lines, _, _ = _pc_mgr(tmp_path).prepare(_pc_item("Wolf", ".wl1"), "Shooter", DECK)
    assert lines == ['input_player1_a = "shift"',     # B4 -> fire (ECWolf A)
                     'input_player1_x = "alt"',       # B2 -> run  (ECWolf X)
                     'input_player1_l2 = "c"',        # B7 -> previous weapon
                     'input_player1_r2 = "num5"']     # B8 -> next weapon
    assert not (tmp_path / "remaps").exists()         # direct: no remap files


def test_pc_quake_fires_on_b4(tmp_path):
    lines, msg, _ = _pc_mgr(tmp_path).prepare(_pc_item("Quake", ".pak"), "Shooter", DECK)
    assert lines == ['input_player1_y = "shift"',     # B4 -> fire (TyrQuake Y)
                     'input_player1_x = "space"',     # B3 -> B4's old button
                     'input_player1_a = "num5"']      # B8 -> next weapon (TyrQuake A)
    assert "B4 = fire" in msg


def test_pc_layout_leaves_dos_and_other_consoles_alone(tmp_path):
    m = _pc_mgr(tmp_path)
    assert m.prepare(_pc_item("keen", ".zip"), "Platformer", DECK) == ([], None, {})
    assert m.prepare(_item(stem="Tetris"), "Puzzle", DECK) == ([], None, {})
    assert m.layout_for(_item(), "Pinball")[0].key == "pinball"   # category still wins


def test_pc_layout_can_be_switched_off_per_game(tmp_path):
    m = _pc_mgr(tmp_path, choices={"rom:pc:doom1": "standard"})
    assert m.prepare(_pc_item("doom1", ".wad"), "Shooter", DECK) == ([], None, {})
    lay, why = m.layout_for(_pc_item("Wolf", ".wl1"), "Shooter")
    assert lay.key == "pc" and "pc console" in why


def test_direct_layout_binds_more_than_two_buttons():
    lay = L.Layout("d", "D", [], "", {"nes": {"flippers": {"p1_b1": "a", "p1_b2": "b",
                                                           "p1_b3": "x", "p1_b4": "y"}}},
                   direct=True)
    assert len(L.build_plan(lay, "nes", DECK).overlay) == 4
