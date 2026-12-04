"""State logic of the save prompt/picker, initials entry, F5 options and F4 config."""

from __future__ import annotations

from arcadia.common import saves
from arcadia.common.categories import CategoryMap
from arcadia.common.favorites import Favorites
from arcadia.common.models import ContentItem, ContentKind
from arcadia.hw.controls import Action
from arcadia.ui.options_screen import ConfigScreen, GameOptionsScreen
from arcadia.ui.save_screens import InitialsEntry, SaveChooser


def _slot(n, when=0, initials=""):
    return saves.SaveSlot(n, saves.Path(f"/x/T.state{n}"), when, 60, initials)


# -- chooser --------------------------------------------------------------------
def test_single_prompt_continue_or_fresh():
    ch = SaveChooser()
    ch.open("item", "single", [_slot(0)])
    assert ch.handle(Action.SELECT) == ("play", ch.rows[0][1])   # Continue default
    ch.open("item", "single", [_slot(0)])
    ch.handle(Action.DOWN)
    assert ch.handle(Action.SELECT) == ("play", None)            # Start fresh
    assert not ch.active


def test_multi_picker_defaults_to_newest_save_and_back_cancels():
    ch = SaveChooser()
    newest, older = _slot(3, when=200), _slot(2, when=100)
    ch.open("item", "multi", [newest, older])
    assert ch.rows[0] == ("fresh", None)
    assert ch.selected_slot is newest
    ch.handle(Action.DOWN)
    assert ch.handle(Action.SELECT) == ("play", older)
    ch.open("item", "multi", [newest])
    assert ch.handle(Action.BACK) == ("cancel", None)


def test_chooser_wraps():
    ch = SaveChooser()
    ch.open("item", "multi", [_slot(1)])
    ch.handle(Action.DOWN)
    assert ch.idx == 0
    ch.handle(Action.UP)
    assert ch.idx == 1


# -- initials -------------------------------------------------------------------
def test_initials_entry_stick_and_buttons():
    ie = InitialsEntry()
    ie.open(_slot(1))
    ie.handle(Action.UP)               # A -> B
    ie.handle(Action.SELECT)           # next letter
    ie.handle(Action.DOWN)             # A -> space (wraps backwards)
    ie.handle(Action.DOWN)             # -> 9
    ie.handle(Action.RIGHT)
    assert ie.handle(Action.SELECT) == ("done", "B9A")


def test_initials_skip_and_prefill():
    ie = InitialsEntry()
    ie.open(_slot(1, initials="DMB"))
    assert ie.chars == ["D", "M", "B"]
    assert ie.handle(Action.BACK) == ("skip", None)


# -- F5 game options --------------------------------------------------------------
def _setup(tmp_path):
    paths = saves.RetroArchPaths(tmp_path / "states", tmp_path / "saves", info_dirs=[])
    store = saves.SaveStore(paths, lambda c: "nestopia")
    settings = saves.SaveSettings(path=tmp_path / "saves.toml")
    mgr = saves.SaveManager(settings, store, tmp_path / "o.cfg")
    rom = tmp_path / "Tetris.nes"
    rom.write_bytes(b"\x00")
    item = ContentItem(id="rom:nes:Tetris", title="Tetris", kind=ContentKind.ROM,
                       target=str(rom), section="Roms", console="nes")
    d = store.state_dir("nes")
    d.mkdir(parents=True)
    for n in (1, 2):
        (d / f"Tetris.state{n}").write_bytes(b"S")
    fav = Favorites(tmp_path / "f.toml")
    cats = CategoryMap(tmp_path / "c.toml")
    return mgr, item, fav, cats


def _go(screen, kind):
    screen.idx = next(i for i, r in enumerate(screen.rows) if r[0] == kind)


def test_game_options_heart_category_and_mode(tmp_path):
    mgr, item, fav, cats = _setup(tmp_path)
    changes = []
    scr = GameOptionsScreen(mgr, fav, cats, on_library_change=lambda: changes.append(1))
    scr.open(item)
    _go(scr, "favorite")
    scr.handle(Action.SELECT)
    assert "rom:nes:Tetris" in fav and (tmp_path / "f.toml").exists()
    _go(scr, "category")
    scr.handle(Action.RIGHT)
    assert cats.category_of(item.id) == "Action" and cats.source_of(item.id) == "manual"
    assert len(changes) == 2
    _go(scr, "mode")
    scr.handle(Action.RIGHT)          # default -> off
    scr.handle(Action.RIGHT)          # -> single
    scr.handle(Action.RIGHT)          # -> multi: "keep" row appears
    assert mgr.policy_for(item).mode == "multi"
    assert any(r[0] == "keep" for r in scr.rows)
    _go(scr, "keep")
    scr.handle(Action.LEFT)
    assert mgr.policy_for(item).keep == saves.DEFAULT_KEEP - 1
    assert saves.load_settings(tmp_path / "saves.toml").policy_for(
        item.id, "nes").mode == "multi"


def test_delete_needs_two_presses_and_anything_else_cancels(tmp_path):
    mgr, item, fav, cats = _setup(tmp_path)
    scr = GameOptionsScreen(mgr, fav, cats)
    scr.open(item)
    _go(scr, "slot")
    scr.handle(Action.SELECT)                       # ask
    scr.handle(Action.DOWN)                         # cancels, does not move-delete
    assert len(mgr.slots_for(item)) == 2 and scr.confirm is None
    _go(scr, "slot")
    scr.handle(Action.SELECT)
    scr.handle(Action.SELECT)                       # confirm
    assert len(mgr.slots_for(item)) == 1
    _go(scr, "clear_all")
    scr.handle(Action.SELECT)
    scr.handle(Action.SELECT)
    assert mgr.slots_for(item) == []
    assert not any(r[0] in ("slot", "clear_all") for r in scr.rows)


def test_game_options_close_and_games_have_no_save_rows(tmp_path):
    mgr, item, fav, cats = _setup(tmp_path)
    scr = GameOptionsScreen(mgr, fav, cats)
    game = ContentItem(id="game:slots", title="Slots", kind=ContentKind.GAME,
                       target="/g", section="Games")
    scr.open(game)
    assert {r[0] for r in scr.rows} == {"header", "favorite", "category"}
    assert scr.handle(None, "f5") == ("closed", None) and not scr.active


# -- F4 config --------------------------------------------------------------------
def test_config_screen_console_defaults_and_game_list(tmp_path):
    mgr, item, fav, cats = _setup(tmp_path)
    cats.set("rom:nes:Tetris", "Puzzle", "guess")
    scr = ConfigScreen(mgr, cats, [("nes", "NES")], items_provider=lambda: [item])
    scr.open()
    assert scr.rows[scr.idx][0] == "cmode"
    scr.handle(Action.RIGHT)                        # single -> multi
    assert mgr.settings.console_policy("nes").mode == "multi"
    _go(scr, "cinit")
    scr.handle(Action.SELECT)
    assert mgr.settings.console_policy("nes").initials is True
    _go(scr, "game")
    assert scr.handle(Action.SELECT) == ("open_game", item)
    _go(scr, "review")
    assert scr.handle(Action.SELECT) == ("open_game", item)
    assert scr.handle(Action.BACK) == ("closed", None)


def test_config_screen_boot_rows(tmp_path):
    mgr, item, fav, cats = _setup(tmp_path)
    state = {"style": "hacker", "loop": True}
    scr = ConfigScreen(mgr, cats, [("nes", "NES")], items_provider=lambda: [item],
                       boot_get=lambda: state["style"],
                       boot_set=lambda v: state.update(style=v),
                       loop_get=lambda: state["loop"],
                       loop_set=lambda v: state.update(loop=v))
    scr.open()
    assert [r[0] for r in scr.rows[:4]] == ["header", "boot", "boot_loop", "boot_preview"]
    _go(scr, "boot")
    scr.handle(Action.RIGHT)
    assert state["style"] == "neon"
    _go(scr, "boot_loop")
    scr.handle(Action.SELECT)
    assert state["loop"] is False
    _go(scr, "boot_preview")
    assert scr.handle(Action.SELECT) == ("preview_boot", "neon")


def test_initials_player_two_prompt(tmp_path):
    e = InitialsEntry()
    e.open(_slot(0, initials="ACE"), player=1, two_players=True)
    assert e.chars == list("ACE") and e.player == 1 and e.two_players
    e.open(_slot(0, initials="ACE"), player=2, two_players=True)
    assert e.chars == list("AAA") and e.player == 2      # not prefilled with P1's
    for _ in range(3):
        done = e.handle(Action.SELECT)
    assert done == ("done", "AAA")
    e.open(_slot(0), player=2, two_players=True, start="KIM")
    assert e.chars == list("KIM")


def test_initials_title_names_the_player(tmp_path):
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    import pygame
    pygame.init()
    screen = pygame.Surface((800, 600))
    f = pygame.font.Font(None, 30)
    fonts = {"big": f, "font": f, "small": f}
    seen = []
    real = f.render

    class Spy:
        def render(self, text, *a, **k):
            seen.append(text)
            return real(text, *a, **k)
    spy = Spy()
    fonts = {"big": spy, "font": spy, "small": spy}
    e = InitialsEntry()
    e.open(_slot(0), player=2, two_players=True)
    e.render(screen, fonts)
    assert "PLAYER 2 — ENTER YOUR INITIALS" in seen
    seen.clear()
    e.open(_slot(0))                              # one player: unchanged text
    e.render(screen, fonts)
    assert "GAME SAVED — ENTER YOUR INITIALS" in seen
