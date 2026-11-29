from arcadia.common.emulators import ConsoleSpec, EmuDefaults, EmulatorConfig
from arcadia.common.models import ContentKind
from arcadia.common.overrides import Overrides
from arcadia.ui.content_scan import scan_roms, scan_games, load_weblinks, scan_all


def test_scan_roms_finds_known_extensions(cfg):
    (cfg.roms_dir / "nes").mkdir()
    (cfg.roms_dir / "nes" / "Metroid.nes").write_bytes(b"\x00")
    (cfg.roms_dir / "nes" / "notes.txt").write_text("ignore me")
    (cfg.roms_dir / "snes").mkdir()
    (cfg.roms_dir / "snes" / "Zelda.sfc").write_bytes(b"\x00")

    items = scan_roms(cfg)
    titles = {i.title for i in items}
    assert titles == {"Metroid", "Zelda"}
    assert all(i.kind == ContentKind.ROM for i in items)
    assert all(i.cost == 25 for i in items)  # default per_play cost
    consoles = {i.console for i in items}
    assert consoles == {"nes", "snes"}


def test_scan_roms_with_emulator_config_filters_and_annotates(cfg):
    (cfg.roms_dir / "nes").mkdir()
    (cfg.roms_dir / "nes" / "Metroid.nes").write_bytes(b"\x00")
    (cfg.roms_dir / "nes" / "Metroid.png").write_bytes(b"\x89PNG")  # box art
    (cfg.roms_dir / "nes" / "cheat.sfc").write_bytes(b"\x00")       # wrong ext

    emu = EmulatorConfig(
        defaults=EmuDefaults(),
        consoles={"nes": ConsoleSpec("nes", "Nintendo Entertainment System",
                                     [".nes", ".fds"], core="fceumm", enabled=True)},
    )
    items = scan_roms(cfg, emu)
    assert [i.title for i in items] == ["Metroid"]  # .sfc rejected for nes
    item = items[0]
    assert item.metadata["console_title"] == "Nintendo Entertainment System"
    assert item.metadata["enabled"] is True
    assert item.metadata["boxart"].endswith("Metroid.png")


def test_scan_roms_finds_zip_arcade_sets(cfg):
    (cfg.roms_dir / "arcade").mkdir()
    (cfg.roms_dir / "arcade" / "pacman.zip").write_bytes(b"PK\x03\x04")
    (cfg.roms_dir / "arcade" / "arkanoid.zip").write_bytes(b"PK\x03\x04")
    (cfg.roms_dir / "arcade" / "readme.txt").write_text("ignore")
    (cfg.roms_dir / "arcade" / "extracted").mkdir()  # folders are not ROMs
    emu = EmulatorConfig(
        defaults=EmuDefaults(),
        consoles={"arcade": ConsoleSpec("arcade", "Arcade (MAME)", [".zip", ".7z"],
                                        core="mame2003_plus", enabled=True)},
    )
    items = scan_roms(cfg, emu)
    assert {i.title for i in items} == {"pacman", "arkanoid"}
    assert all(i.console == "arcade" for i in items)


def test_scan_roms_marks_disabled_console(cfg):
    (cfg.roms_dir / "ps2").mkdir()
    (cfg.roms_dir / "ps2" / "Game.iso").write_bytes(b"\x00")
    emu = EmulatorConfig(
        defaults=EmuDefaults(),
        consoles={"ps2": ConsoleSpec("ps2", "PlayStation 2", [".iso"],
                                     cmd=["x", "{rom}"], enabled=False)},
    )
    items = scan_roms(cfg, emu)
    assert len(items) == 1
    assert items[0].metadata["enabled"] is False


def test_scan_roms_resolves_console_logo(cfg):
    (cfg.roms_dir / "nes").mkdir()
    (cfg.roms_dir / "nes" / "Metroid.nes").write_bytes(b"\x00")
    cfg.assets_dir = cfg.root / "assets"
    (cfg.assets_dir / "consoles").mkdir(parents=True)
    (cfg.assets_dir / "consoles" / "nes.png").write_bytes(b"\x89PNG")

    item = scan_roms(cfg)[0]
    assert item.metadata["console_art"].endswith("consoles/nes.png")


def test_scan_roms_applies_overrides(cfg):
    (cfg.roms_dir / "nes").mkdir()
    (cfg.roms_dir / "nes" / "Metroid.nes").write_bytes(b"\x00")
    art = cfg.root / "cover.png"
    art.write_bytes(b"\x89PNG")
    ov = Overrides(
        items={"rom:nes:Metroid": {"title": "METROID (USA)", "image": "cover.png"}},
        consoles={"nes": {"title": "Nintendo"}},
    )
    item = scan_roms(cfg, overrides=ov)[0]
    assert item.title == "METROID (USA)"
    assert item.metadata["boxart"].endswith("cover.png")
    assert item.metadata["console_title"] == "Nintendo"


def test_scan_games_finds_cover_and_override(cfg):
    pkg = cfg.games_dir / "slots"
    pkg.mkdir()
    (pkg / "game.toml").write_text('[game]\ntitle = "Lucky Slots"\n')
    (pkg / "cover.png").write_bytes(b"\x89PNG")
    item = scan_games(cfg)[0]
    assert item.metadata["boxart"].endswith("cover.png")

    ov = Overrides(items={"game:slots": {"title": "LUCKY 7s"}})
    assert scan_games(cfg, overrides=ov)[0].title == "LUCKY 7s"


def test_scan_games_requires_manifest(cfg):
    good = cfg.games_dir / "slots"
    good.mkdir()
    (good / "game.toml").write_text(
        '[game]\ntitle = "Lucky Slots"\ncost_policy = "wager"\n'
    )
    orphan = cfg.games_dir / "incomplete"
    orphan.mkdir()  # no manifest -> skipped

    items = scan_games(cfg)
    assert len(items) == 1
    assert items[0].title == "Lucky Slots"
    assert items[0].cost_policy == "wager"
    assert items[0].kind == ContentKind.GAME


def test_load_weblinks(cfg):
    cfg.weblinks_path.write_text(
        '[[link]]\nid = "site_one"\ntitle = "Site One"\nurl = "https://one.example.com"\n'
        'cost_policy = "free"\n\n'
        '[[link]]\nid = "site_two"\ntitle = "Site Two"\n'
        'url = "https://two.example.com/"\ncost_policy = "free"\n'
    )
    items = load_weblinks(cfg)
    assert [i.title for i in items] == ["Site One", "Site Two"]
    assert all(i.kind == ContentKind.WEB for i in items)
    assert items[0].target == "https://one.example.com"


def test_scan_all_sections(cfg):
    sections = scan_all(cfg)
    assert list(sections.keys()) == ["Roms", "Games", "Web"]
