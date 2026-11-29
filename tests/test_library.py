"""Favorites, categories, the heart action, and the Favorites/Categories menu tabs."""

from __future__ import annotations

from arcadia.common.categories import (
    CATEGORIES, UNCATEGORIZED, CategoryMap, group_by_category, load_categories,
)
from arcadia.common.favorites import Favorites, load_favorites
from arcadia.common.models import ContentItem, ContentKind
from arcadia.hw.controls import Action, KeyboardControls
from arcadia.hw.deck import builtin_profiles
from arcadia.ui.app import build_library_sections
from arcadia.ui.menu import MenuModel


def _rom(console, title):
    return ContentItem(id=f"rom:{console}:{title}", title=title, kind=ContentKind.ROM,
                       target=f"/r/{console}/{title}", section="Roms", console=console,
                       metadata={"console_title": console.upper()})


# -- favorites -----------------------------------------------------------------
def test_favorites_toggle_and_round_trip(tmp_path):
    fav = Favorites(tmp_path / "f.toml")
    assert fav.toggle("rom:nes:Tetris") is True
    assert fav.toggle('rom:snes:Odd "Name"') is True
    assert fav.toggle("rom:nes:Tetris") is False
    fav.toggle("rom:nes:Tetris")
    fav.save()
    back = load_favorites(tmp_path / "f.toml")
    assert back.ids == ['rom:snes:Odd "Name"', "rom:nes:Tetris"]   # order kept
    assert "rom:nes:Tetris" in back


def test_favorites_missing_or_corrupt(tmp_path):
    assert len(load_favorites(tmp_path / "none.toml")) == 0
    (tmp_path / "bad.toml").write_text("ids = [unclosed")
    assert len(load_favorites(tmp_path / "bad.toml")) == 0


# -- categories ----------------------------------------------------------------
def test_category_set_cycle_and_review(tmp_path):
    cm = CategoryMap(tmp_path / "c.toml")
    cm.set("rom:nes:Tetris", "Puzzle", "db")
    cm.set("rom:nes:Hack", "Action", "guess")
    assert cm.category_of("rom:nes:Tetris") == "Puzzle"
    assert cm.category_of("rom:nes:Unknown") == UNCATEGORIZED
    assert cm.needs_review() == ["rom:nes:Hack"]
    nxt = cm.cycle("rom:nes:Hack")
    assert nxt == CATEGORIES[CATEGORIES.index("Action") + 1]
    assert cm.source_of("rom:nes:Hack") == "manual" and cm.needs_review() == []
    cm.save()
    back = load_categories(tmp_path / "c.toml")
    assert back.category_of("rom:nes:Tetris") == "Puzzle"
    assert back.source_of("rom:nes:Tetris") == "db"


def test_unknown_category_rejected():
    import pytest
    with pytest.raises(ValueError):
        CategoryMap().set("x", "Not A Genre")


def test_group_by_category_order_and_uncategorized_last():
    cm = CategoryMap()
    items = [_rom("nes", "Tetris"), _rom("snes", "Dr Mario"), _rom("nes", "Contra"),
             _rom("nes", "Mystery")]
    cm.set("rom:nes:Tetris", "Puzzle")
    cm.set("rom:snes:Dr Mario", "Puzzle")
    cm.set("rom:nes:Contra", "Shooter")
    groups = group_by_category(items, cm)
    assert [g for g, _ in groups] == ["Shooter", "Puzzle", UNCATEGORIZED]
    assert [i.title for i in groups[1][1]] == ["Dr Mario", "Tetris"]   # A-Z


# -- menu tabs -----------------------------------------------------------------
def _model(favs=("rom:nes:Tetris",)):
    roms = [_rom("nes", "Tetris"), _rom("snes", "Mario"), _rom("nes", "Contra")]
    cm = CategoryMap()
    cm.set("rom:nes:Tetris", "Puzzle")
    cm.set("rom:snes:Mario", "Platformer")
    fav = Favorites(ids=favs)
    sections = build_library_sections({"Roms": roms, "Games": [], "Web": []}, fav, cm)
    model = MenuModel(sections, grouped_sections=("Roms", "Categories"),
                      mixed_sections=("Favorites", "Categories"))
    return model, roms, fav, cm


def test_tab_order_and_kinds():
    model, *_ = _model()
    assert [s.name for s in model.sections] == [
        "Favorites", "Categories", "Roms", "Games", "Web"]
    fav, cats, roms = model.sections[:3]
    assert not fav.grouped and fav.mixed
    assert cats.grouped and cats.mixed and not cats.by_console
    assert roms.grouped and roms.by_console and not roms.mixed


def test_favorites_and_categories_point_at_the_same_items():
    model, roms, *_ = _model()
    assert model.sections[0].groups[0].items[0] is roms[0]          # no copies
    cat_names = [g.name for g in model.sections[1].groups]
    assert cat_names == ["Platformer", "Puzzle", UNCATEGORIZED]


def test_console_groups_and_find_group_ignore_category_folders():
    model, *_ = _model()
    assert [g.key for g in model.console_groups()] == ["nes", "snes"]
    assert model.find_group("Puzzle") is None
    assert model.find_group("nes") is not None


def test_replace_section_refreshes_and_clamps_cursor():
    model, roms, fav, cm = _model(favs=("rom:nes:Tetris", "rom:nes:Contra"))
    model.select_section("Favorites")
    model.handle(Action.DOWN)                    # cursor on the 2nd favorite
    fav.toggle("rom:nes:Contra")                 # unheart it
    sections = build_library_sections({"Roms": roms}, fav, cm)
    model.replace_section("Favorites", sections["Favorites"])
    assert [i.title for i in model.active_items] == ["Tetris"]
    assert model.current_item.title == "Tetris"


def test_empty_favorites_and_categories_sections_are_safe():
    model, roms, _, _ = _model(favs=())
    model.select_section("Favorites")
    assert model.active_items == [] and model.current_item is None
    model.handle(Action.DOWN)
    model.replace_section("Categories", [])
    model.select_section("Categories")
    assert model.browsing_groups() and model.current_group is None
    assert model.handle(Action.SELECT) is None


# -- heart action --------------------------------------------------------------
def test_heart_key_on_keyboard_and_deck():
    assert KeyboardControls().action_for_key("space") == Action.FAVORITE
    deck = builtin_profiles()["xarcade"]
    assert deck.action_for_key("space") == Action.FAVORITE     # P1 B3


def test_old_controls_file_gains_new_actions_without_clobbering(tmp_path):
    path = tmp_path / "controls.toml"
    path.write_text('[keyboard]\nup = "up"\nselect = "return"\nquit = "q"\n')
    kc = KeyboardControls.from_toml(path)
    assert kc.action_for_key("space") == Action.FAVORITE     # filled from defaults
    path.write_text('[keyboard]\nselect = "space"\n')         # space taken by user
    kc = KeyboardControls.from_toml(path)
    assert kc.action_for_key("space") == Action.SELECT
    assert kc.key_for_action(Action.FAVORITE) is None
