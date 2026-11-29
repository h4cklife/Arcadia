"""Interface themes: palettes, contrast guarantee, live apply, custom themes, F4 rows."""

from __future__ import annotations

import pytest

from arcadia.common import config as cfgmod
from arcadia.hw.controls import Action
from arcadia.ui import bootscreen, theme, themes


@pytest.fixture(autouse=True)
def _restore_classic():
    yield
    themes.apply_theme(themes.BUILTIN["classic"])


def test_builtins_classic_first_and_default():
    assert len(themes.BUILTIN) == 22
    assert list(themes.BUILTIN)[0] == themes.DEFAULT_THEME == "classic"


@pytest.mark.parametrize("key", list(themes.BUILTIN))
def test_every_builtin_is_readable(key):
    assert themes.contrast_problems(themes.BUILTIN[key]) == []


@pytest.mark.parametrize("key", list(themes.BUILTIN))
def test_every_builtin_pairs_with_a_real_boot_style(key):
    assert themes.BUILTIN[key].boot in bootscreen.STYLES


def test_classic_matches_the_original_colours():
    c = themes.BUILTIN["classic"]
    assert (c.bg, c.accent, c.select) == ((10, 10, 22), (0, 220, 180), (255, 205, 60))


def test_apply_theme_rewrites_theme_module_live():
    themes.apply_theme(themes.BUILTIN["dos"])
    assert theme.BG == (0, 0, 170) and theme.TEXT == (255, 255, 255)
    assert theme.DANGER == themes.BUILTIN["dos"].danger
    themes.apply_theme(themes.BUILTIN["classic"])
    assert theme.BG == (10, 10, 22)


def test_contrast_math():
    assert themes.contrast((255, 255, 255), (0, 0, 0)) == pytest.approx(21.0, rel=1e-3)
    assert themes.contrast((120, 120, 120), (120, 120, 120)) == pytest.approx(1.0)


def test_parse_hex():
    assert themes.parse_hex("#0a0b0c") == (10, 11, 12)
    assert themes.parse_hex("fff") == (255, 255, 255)
    assert themes.parse_hex("#12345") is None and themes.parse_hex(7) is None
    assert themes.parse_hex("#zzzzzz") is None


def test_custom_themes_load_fallback_and_rejections(tmp_path):
    p = tmp_path / "themes.toml"
    p.write_text('''
[theme.midnight]
name = "Midnight"
bg = "#0b0f1a"
text = "#e8ecff"
select = "#ffd166"
boot = "terrain"

[theme.badhex]
bg = "#nothex"

[theme.unreadable]
bg = "#777777"
text = "#808080"
''')
    custom = themes.load_custom(p)
    assert list(custom) == ["custom:midnight"]
    m = custom["custom:midnight"]
    assert m.name == "Midnight" and m.bg == (11, 15, 26) and m.boot == "terrain"
    assert m.coin == themes.BUILTIN["classic"].coin          # missing role -> classic
    allt = themes.all_themes(custom)
    assert list(allt)[:len(themes.BUILTIN)] == list(themes.BUILTIN)
    assert list(allt)[-1] == "custom:midnight"                 # customs come last


def test_custom_themes_missing_or_broken_file(tmp_path):
    assert themes.load_custom(tmp_path / "nope.toml") == {}
    bad = tmp_path / "bad.toml"
    bad.write_text("[theme.x\n")
    assert themes.load_custom(bad) == {}


def test_shipped_example_file_has_no_active_themes():
    root = cfgmod.find_root()
    assert themes.load_custom(root / "config" / "themes.toml") == {}


def test_resolve_unknown_falls_back_to_classic():
    assert themes.resolve("nope", themes.BUILTIN).key == "classic"


def test_config_reads_theme_and_link_with_migration(tmp_path):
    (tmp_path / "config").mkdir()
    p = tmp_path / "config" / "arcadia.toml"
    p.write_text('[ui]\ntheme = "synthwave"\ntheme_link = "theme_follows_boot"\n')
    c = cfgmod.load(root=tmp_path)
    assert c.theme == "synthwave" and c.theme_link == "theme_follows_boot"
    p.write_text('[ui]\nboot_match_theme = true\n')           # older config
    assert cfgmod.load(root=tmp_path).theme_link == "boot_follows_theme"
    p.write_text('[ui]\ntheme_link = "sideways"\n')           # junk -> off
    assert cfgmod.load(root=tmp_path).theme_link == "off"
    p.write_text("[ui]\n")
    c = cfgmod.load(root=tmp_path)
    assert c.theme == "classic" and c.theme_link == "off"
    assert tuple(cfgmod.THEME_LINKS) == themes.LINKS


@pytest.mark.parametrize("style", bootscreen.STYLES)
def test_every_boot_animation_has_several_matching_themes(style):
    keys = themes.BOOT_THEMES[style]
    assert len(keys) >= 3 and all(k in themes.BUILTIN for k in keys)
    assert {t.key for t in themes.themes_for_boot(style, themes.BUILTIN)} == set(keys)


def test_every_theme_is_paired_with_some_animation():
    paired = {k for keys in themes.BOOT_THEMES.values() for k in keys}
    assert paired == set(themes.BUILTIN)


def test_theme_for_boot_is_random_among_matches():
    import random
    picks = {themes.theme_for_boot("neon", themes.BUILTIN, random.Random(i)).key
             for i in range(80)}
    assert picks == set(themes.BOOT_THEMES["neon"])     # all of them get used


def test_boot_for_theme_is_random_among_matching_animations():
    import random
    t = themes.BUILTIN["vaporwave"]
    assert set(themes.boots_for_theme(t)) == {"neon", "mix", "loader", "vhs"}
    picks = {themes.boot_for_theme(t, random.Random(i)) for i in range(60)}
    assert picks == set(themes.boots_for_theme(t))


def test_unknown_boot_falls_back_and_custom_theme_uses_its_own_boot():
    assert themes.theme_for_boot("nope", themes.BUILTIN).key == "classic"
    from dataclasses import replace
    custom = replace(themes.BUILTIN["classic"], key="custom:x", boot="vhs")
    assert themes.boots_for_theme(custom) == ["vhs"]


def test_play_boot_reports_each_style_shown(monkeypatch):
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    pygame.init()
    clock = {"ms": 0}
    calls = {"n": 0}

    def ticks():
        clock["ms"] += 500
        return clock["ms"]

    def get(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 35:
            return [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)]
        return []

    class _Clock:
        def tick(self, fps=0):
            return 0

    monkeypatch.setattr(pygame.time, "get_ticks", ticks)
    monkeypatch.setattr(pygame.event, "get", get)
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    monkeypatch.setattr(pygame.time, "Clock", _Clock)
    shown = []
    styles = iter(["neon", "bios", "vhs"])
    assert bootscreen.play_boot(pygame, pygame.Surface((160, 90)), "hacker", loop=True,
                                next_style=lambda: next(styles), on_style=shown.append)
    assert shown[:3] == ["hacker", "neon", "bios"]
    # The theme that follows is one matching the LAST style shown.
    assert themes.theme_for_boot(shown[-1], themes.BUILTIN).key in \
        themes.BOOT_THEMES[shown[-1]]


# -- F4 Config rows -----------------------------------------------------------------
def _config_screen(state):
    from arcadia.common import saves
    from arcadia.common.categories import CategoryMap
    from arcadia.ui.options_screen import ConfigScreen
    paths = saves.RetroArchPaths(cfgmod.Path("/nonexistent/s"), cfgmod.Path("/nonexistent/v"),
                                 info_dirs=[])
    mgr = saves.SaveManager(saves.SaveSettings(), saves.SaveStore(paths, lambda c: ""),
                            "/nonexistent/o.cfg")

    def set_theme(k):
        state["theme"] = state["active"] = k
        themes.apply_theme(themes.BUILTIN[k])

    return ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                        boot_get=lambda: state["boot"],
                        boot_set=lambda v: state.update(boot=v),
                        loop_get=lambda: True, loop_set=lambda v: None,
                        themes=themes.BUILTIN, theme_get=lambda: state["theme"],
                        theme_set=set_theme, link_get=lambda: state["link"],
                        link_set=lambda v: state.update(link=v),
                        active_theme_get=lambda: state["active"])


def _go(scr, kind):
    scr.idx = next(i for i, r in enumerate(scr.rows) if r[0] == kind)


def test_f4_theme_row_cycles_and_applies_live():
    state = {"theme": "classic", "active": "classic", "boot": "random", "link": "off"}
    scr = _config_screen(state)
    scr.open()
    assert scr.rows[:3] == [("header", "APPEARANCE"), ("theme",), ("link",)]
    _go(scr, "theme")
    scr.handle(Action.RIGHT)
    assert state["theme"] == "terminal" and theme.BG == themes.BUILTIN["terminal"].bg
    scr.handle(Action.LEFT)
    scr.handle(Action.LEFT)
    assert state["theme"] == list(themes.BUILTIN)[-1]      # wraps around


def test_f4_link_row_cycles_three_modes():
    state = {"theme": "classic", "active": "classic", "boot": "random", "link": "off"}
    scr = _config_screen(state)
    scr.open()
    _go(scr, "link")
    scr.handle(Action.RIGHT)
    assert state["link"] == "theme_follows_boot"
    scr.handle(Action.RIGHT)
    assert state["link"] == "boot_follows_theme"
    scr.handle(Action.RIGHT)
    assert state["link"] == "off"


def test_f4_theme_follows_boot_shows_the_theme_on_screen():
    state = {"theme": "classic", "active": "synthwave", "boot": "random",
             "link": "theme_follows_boot"}
    scr = _config_screen(state)
    scr.open()
    _go(scr, "theme")
    label = scr._row_text(scr.rows[scr.idx])[1]
    assert label.startswith("Synthwave") and "following the boot animation" in label


def test_f4_boot_follows_theme():
    state = {"theme": "synthwave", "active": "synthwave", "boot": "random",
             "link": "boot_follows_theme"}
    scr = _config_screen(state)
    scr.open()
    _go(scr, "boot")
    assert "Neon synthwave" in scr._row_text(scr.rows[scr.idx])[1]
    _go(scr, "boot_preview")
    kind, style = scr.handle(Action.SELECT)
    assert kind == "preview_boot" and style in themes.boots_for_theme(themes.BUILTIN["synthwave"])
    state["link"] = "off"
    assert scr.handle(Action.SELECT) == ("preview_boot", "random")


def test_theme_for_boot_never_repeats_last_when_it_can(tmp_path):
    import random
    for i in range(40):
        t = themes.theme_for_boot("neon", themes.BUILTIN, random.Random(i), avoid="synthwave")
        assert t.key != "synthwave" and t.key in themes.BOOT_THEMES["neon"]
    only = {"classic": themes.BUILTIN["classic"]}      # nothing else to choose from
    assert themes.theme_for_boot("neon", only, avoid="classic").key == "classic"


def test_last_theme_file_round_trip(tmp_path):
    f = tmp_path / "state" / "last_theme"
    assert themes.read_last_theme(f) is None
    themes.write_last_theme("miami", f)
    assert themes.read_last_theme(f) == "miami"
