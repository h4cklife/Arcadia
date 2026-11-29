from arcadia.common.models import ContentItem, ContentKind
from arcadia.ui.menu import MenuModel


def _rom(console, stem, art=""):
    return ContentItem(
        id=f"rom:{console}:{stem}", title=stem, kind=ContentKind.ROM,
        target="/x", section="Roms", console=console,
        metadata={"console_title": console.upper(), "console_art": art,
                  "boxart": ""},
    )


def _model():
    return MenuModel({
        "Roms": [_rom("nes", "Metroid", art="assets/consoles/nes.png"),
                 _rom("snes", "Zelda")],
        "Games": [],
        "Web": [],
    })


def test_find_item():
    m = _model()
    assert m.find_item("rom:nes:Metroid").title == "Metroid"
    assert m.find_item("rom:none:none") is None


def test_find_group_and_console_groups():
    m = _model()
    g = m.find_group("nes")
    assert g is not None and g.art.endswith("nes.png")
    assert m.find_group("missing") is None
    keys = {g.key for g in m.console_groups()}
    assert keys == {"nes", "snes"}


def test_live_patch_item_art_is_mutable():
    # ContentItem is frozen, but its metadata dict is not — live updates rely on this.
    m = _model()
    item = m.find_item("rom:nes:Metroid")
    item.metadata["boxart"] = "/new/art.png"
    assert m.find_item("rom:nes:Metroid").metadata["boxart"] == "/new/art.png"
