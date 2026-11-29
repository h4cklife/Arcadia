from arcadia.common.models import ContentItem, ContentKind
from arcadia.hw.controls import Action
from arcadia.ui.menu import MenuModel


def rom(title, console):
    return ContentItem(id=f"rom:{console}:{title}", title=title, kind=ContentKind.ROM,
                       target=f"/{console}/{title}", section="Roms", console=console,
                       metadata={"console_title": console.upper(), "enabled": True})


def web(title):
    return ContentItem(id=f"web:{title}", title=title, kind=ContentKind.WEB,
                       target="https://x", section="Web")


def make_model():
    return MenuModel({
        "Roms": [rom("Metroid", "nes"), rom("Zelda", "snes"), rom("Mario", "nes")],
        "Games": [],
        "Web": [web("Example Site")],
    })


# -- grouping / folders ---------------------------------------------------
def test_roms_section_is_grouped_by_console():
    m = make_model()
    assert m.current_section.name == "Roms"
    assert m.browsing_groups() is True
    names = [g.name for g in m.current_section.groups]
    assert names == ["NES", "SNES"]            # sorted by display name
    assert [i.title for i in m.current_section.groups[0].items] == ["Metroid", "Mario"]
    # While browsing folders there is no current item.
    assert m.current_item is None


def test_enter_and_exit_folder():
    m = make_model()
    assert m.handle(Action.SELECT) is None     # enter NES
    assert m.browsing_groups() is False
    assert m.current_item.title == "Metroid"
    m.handle(Action.DOWN)
    assert m.current_item.title == "Mario"
    m.handle(Action.BACK)                      # back to folder list
    assert m.browsing_groups() is True
    assert m.current_group.name == "NES"


def test_folder_navigation():
    m = make_model()
    m.handle(Action.DOWN)                      # NES -> SNES
    assert m.current_group.name == "SNES"
    m.handle(Action.SELECT)
    assert m.current_item.title == "Zelda"


def test_select_in_folder_returns_item_to_launch():
    m = make_model()
    m.handle(Action.SELECT)                    # enter NES
    launched = m.handle(Action.SELECT)
    assert launched is not None and launched.title == "Metroid"


# -- flat sections --------------------------------------------------------
def test_flat_sections_show_items_directly():
    m = make_model()
    m.handle(Action.RIGHT)                      # Games (empty, flat)
    assert m.browsing_groups() is False
    assert m.current_item is None
    m.handle(Action.RIGHT)                      # Web (flat)
    assert m.current_item.title == "Example Site"
    assert m.handle(Action.SELECT).title == "Example Site"


def test_section_change_resets_into_folder_view():
    m = make_model()
    m.handle(Action.SELECT)                     # enter NES
    m.handle(Action.RIGHT)                      # -> Games
    m.handle(Action.LEFT)                       # back to Roms
    assert m.browsing_groups() is True          # reset to folder view


# -- letter jump ----------------------------------------------------------
def test_jump_to_letter():
    m = MenuModel({"Roms": [rom("Metroid", "nes"), rom("Mario", "nes"),
                            rom("Contra", "nes"), rom("Zelda", "nes")]})
    m.handle(Action.SELECT)                     # enter the single (NES) folder
    m.jump_to_letter("z")
    assert m.current_item.title == "Zelda"
    m.jump_to_letter("c")
    assert m.current_item.title == "Contra"
    m.jump_to_letter("x")                       # no match -> unchanged
    assert m.current_item.title == "Contra"


def test_jump_ignored_while_browsing_folders():
    m = make_model()
    before = m.group_idx
    m.jump_to_letter("s")
    assert m.group_idx == before                # no effect at folder level


# -- search ---------------------------------------------------------------
def _nes_model(titles):
    return MenuModel({"Roms": [rom(t, "nes") for t in titles]})


def test_search_filters_items():
    m = _nes_model(["Metroid", "Mario", "Contra", "Castlevania"])
    m.handle(Action.SELECT)                     # enter NES
    m.start_search()
    for ch in "ma":
        m.append_query(ch)
    titles = [i.title for i in m.active_items]
    assert titles == ["Mario"]                  # substring "ma"
    assert m.current_item.title == "Mario"


def test_search_backspace_and_clear():
    m = _nes_model(["Metroid", "Mario", "Contra"])
    m.handle(Action.SELECT)
    m.start_search()
    for ch in "con":
        m.append_query(ch)
    assert [i.title for i in m.active_items] == ["Contra"]
    m.backspace(); m.backspace()                # query -> "c"
    assert {i.title for i in m.active_items} == {"Contra"}  # only Contra starts with/contains 'c'...
    m.clear_search()
    assert m.searching is False
    assert len(m.active_items) == 3


def test_search_no_match():
    m = _nes_model(["Metroid", "Mario"])
    m.handle(Action.SELECT)
    m.start_search()
    m.append_query("z")
    assert m.active_items == []
    assert m.current_item is None


def test_back_cancels_search_before_leaving_folder():
    m = _nes_model(["Metroid", "Mario"])
    m.handle(Action.SELECT)                     # in NES folder
    m.start_search()
    m.append_query("m")
    m.handle(Action.BACK)                       # cancels search, stays in folder
    assert m.searching is False
    assert m.browsing_groups() is False
    m.handle(Action.BACK)                       # now exits folder
    assert m.browsing_groups() is True


# -- scrolling viewport ---------------------------------------------------
def test_item_scroll_follows_cursor():
    m = _nes_model([f"Game{i:03d}" for i in range(100)])
    m.handle(Action.SELECT)                     # enter folder
    for _ in range(12):
        m.handle(Action.DOWN)
    start, end = m.visible_range(10)
    assert end - start == 10
    assert start <= 12 < end
    assert (start, end) == (3, 13)


def test_folder_scroll():
    many = {f"c{i:02d}": [rom("x", f"c{i:02d}")] for i in range(30)}
    items = [it for lst in many.values() for it in lst]
    m = MenuModel({"Roms": items})
    for _ in range(15):
        m.handle(Action.DOWN)                   # move through folders
    start, end = m.visible_range(10)
    assert end - start == 10
    assert start <= 15 < end
