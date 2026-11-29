from arcadia.common.overrides import Overrides, load_overrides


def test_empty_when_missing(tmp_path):
    ov = load_overrides(tmp_path / "nope.toml")
    assert ov.items == {} and ov.consoles == {}
    assert ov.title_for("x", "default") == "default"
    assert ov.image_for("x") == ""


def test_none_path_is_empty():
    ov = load_overrides(None)
    assert isinstance(ov, Overrides)
    assert ov.item("whatever") == {}


def test_loads_item_and_console_overrides(tmp_path):
    p = tmp_path / "overrides.toml"
    p.write_text(
        '[[item]]\n'
        'id = "rom:nes:Super Mario Bros"\n'
        'title = "Super Mario Bros."\n'
        'image = "assets/art/smb.png"\n\n'
        '[[console]]\n'
        'key = "nes"\n'
        'title = "Nintendo"\n'
        'image = "assets/consoles/nes.png"\n'
    )
    ov = load_overrides(p)
    assert ov.title_for("rom:nes:Super Mario Bros", "x") == "Super Mario Bros."
    assert ov.image_for("rom:nes:Super Mario Bros").endswith("smb.png")
    assert ov.console("nes")["title"] == "Nintendo"
    assert ov.console("nes")["image"].endswith("nes.png")


def test_ignores_entries_without_id_or_fields(tmp_path):
    p = tmp_path / "overrides.toml"
    p.write_text(
        '[[item]]\ntitle = "no id -> dropped"\n\n'
        '[[item]]\nid = "keep"\n\n'                # id but no title/image -> dropped
        '[[item]]\nid = "ok"\ntitle = "Kept"\n'
    )
    ov = load_overrides(p)
    assert set(ov.items) == {"ok"}


def test_malformed_toml_is_empty(tmp_path):
    p = tmp_path / "overrides.toml"
    p.write_text("this is : not = valid [toml")
    assert load_overrides(p).items == {}
