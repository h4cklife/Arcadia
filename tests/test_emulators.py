import pytest

from arcadia.common import emulators as emumod
from arcadia.common.config import load as load_cfg
from arcadia.common.emulators import (
    ConsoleSpec,
    EmuDefaults,
    EmulatorConfig,
    UnknownConsole,
)


def test_ships_valid_emulators_config():
    cfg = load_cfg()
    emu = emumod.load(cfg.emulators_path)
    assert "nes" in emu.consoles
    assert emu.get("nes").core == "nestopia"
    # PS2 ships disabled (no mature ARM core).
    assert emu.get("ps2").enabled is False
    assert emu.get("ps2").cmd  # standalone command present
    # RetroArch launches fullscreen by default.
    assert "-f" in emu.defaults.retroarch_args


def test_shipped_config_supports_target_consoles():
    """NES, SNES, N64, Atari 2600 and Arcade are all configured and launchable."""
    cfg = load_cfg()
    emu = emumod.load(cfg.emulators_path)
    assert emu.get("snes").core == "snes9x"
    assert emu.get("n64").core == "mupen64plus_next"
    # Atari uses the current 'stella' core, not the legacy stella2014 fork.
    assert emu.get("atari2600").core == "stella"
    # Cartridge consoles accept zipped ROMs (RetroArch auto-extracts them).
    for key in ("nes", "snes", "n64", "atari2600"):
        assert ".zip" in emu.get(key).ext_set, key
    # Disc systems must NOT treat .zip as a ROM (zipping disc images is wrong).
    assert ".zip" not in emu.get("psx").ext_set
    assert ".zip" not in emu.get("ps2").ext_set


def test_arcade_console_uses_mame_on_zip():
    cfg = load_cfg()
    emu = emumod.load(cfg.emulators_path)
    arcade = emu.get("arcade")
    assert arcade is not None and arcade.enabled
    assert arcade.core == "mame2003_plus"
    assert arcade.ext_set == {".zip", ".7z"}


def test_fullscreen_kept_on_wsl_and_cabinet(tmp_path, monkeypatch):
    # Fullscreen is no longer dropped on WSL: the video overlay makes it
    # *borderless* (windowed) fullscreen, which WSLg accepts.
    core = tmp_path / "snes9x_libretro.so"
    core.write_bytes(b"\x00")
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)],
                             retroarch_args=["-f", "--verbose"]),
        consoles={"snes": ConsoleSpec("snes", "SNES", [".sfc"], core="snes9x")},
    )
    monkeypatch.setattr(emumod, "is_wsl", lambda: True)
    cmd = emu.build_command("snes", "/roms/g.sfc")
    assert "-f" in cmd and "--verbose" in cmd

    monkeypatch.setattr(emumod, "is_wsl", lambda: False)
    assert "-f" in emu.build_command("snes", "/roms/g.sfc")


def test_appendconfig_combines_video_then_input(tmp_path):
    core = tmp_path / "snes9x_libretro.so"
    core.write_bytes(b"\x00")
    video = tmp_path / "retroarch-video.cfg"
    video.write_text('video_fullscreen = "true"\n')
    inp = tmp_path / "retroarch-input.cfg"
    inp.write_text('input_player1_a = "x"\n')
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)],
                             retroarch_args=["-f"], appendconfig=str(inp),
                             video_appendconfig=str(video)),
        consoles={"snes": ConsoleSpec("snes", "SNES", [".sfc"], core="snes9x")},
    )
    cmd = emu.build_command("snes", "/roms/g.sfc")
    i = cmd.index("--appendconfig")
    # RetroArch delimits multiple appendconfig files with '|' (not a comma).
    assert cmd[i + 1] == f"{video}|{inp}"  # video first, input second


def test_appendconfig_skips_missing_overlays(tmp_path):
    core = tmp_path / "snes9x_libretro.so"
    core.write_bytes(b"\x00")
    video = tmp_path / "retroarch-video.cfg"
    video.write_text("x\n")
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)],
                             appendconfig=str(tmp_path / "nope-input.cfg"),
                             video_appendconfig=str(video)),
        consoles={"snes": ConsoleSpec("snes", "SNES", [".sfc"], core="snes9x")},
    )
    cmd = emu.build_command("snes", "/roms/g.sfc")
    i = cmd.index("--appendconfig")
    assert cmd[i + 1] == str(video)  # only the existing overlay


def test_write_video_overlay(tmp_path):
    p = tmp_path / "retroarch-video.cfg"
    emumod.write_video_overlay(p, monitor_index=2)
    text = p.read_text()
    assert 'video_fullscreen = "true"' in text
    assert 'video_windowed_fullscreen = "true"' in text
    assert 'video_monitor_index = "2"' in text


def test_write_video_overlay_disables_hotkeys(tmp_path):
    p = tmp_path / "retroarch-video.cfg"
    emumod.write_video_overlay(
        p, monitor_index=1,
        disable_hotkeys=["input_toggle_fullscreen", "input_rewind"])
    text = p.read_text()
    assert 'input_toggle_fullscreen = "nul"' in text
    assert 'input_rewind = "nul"' in text


def test_arcade_build_command(tmp_path, monkeypatch):
    monkeypatch.setattr(emumod, "is_wsl", lambda: False)  # cabinet path
    core = tmp_path / "mame2003_plus_libretro.so"
    core.write_bytes(b"\x00")
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)],
                             retroarch_args=["-f"]),
        consoles={"arcade": ConsoleSpec("arcade", "Arcade (MAME)", [".zip"],
                                        core="mame2003_plus")},
    )
    cmd = emu.build_command("arcade", "/roms/arcade/pacman.zip")
    assert cmd == ["retroarch", "-f", "-L", str(core), "/roms/arcade/pacman.zip"]


def test_build_command_includes_retroarch_args(tmp_path, monkeypatch):
    monkeypatch.setattr(emumod, "is_wsl", lambda: False)  # cabinet path
    core = tmp_path / "nestopia_libretro.so"
    core.write_bytes(b"\x00")
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)],
                             retroarch_args=["-f"]),
        consoles={"nes": ConsoleSpec("nes", "NES", [".nes"], core="nestopia")},
    )
    cmd = emu.build_command("nes", "/roms/g.nes")
    assert cmd == ["retroarch", "-f", "-L", str(core), "/roms/g.nes"]


def test_libretro_command_uses_found_core(tmp_path):
    core = tmp_path / "fceumm_libretro.so"
    core.write_bytes(b"\x00")
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)]),
        consoles={"nes": ConsoleSpec("nes", "NES", [".nes"], core="fceumm")},
    )
    cmd = emu.build_command("nes", "/roms/game.nes")
    assert cmd == ["retroarch", "-L", str(core), "/roms/game.nes"]
    assert emu.core_available(emu.get("nes")) is True


def test_libretro_command_falls_back_when_core_missing(tmp_path):
    emu = EmulatorConfig(
        defaults=EmuDefaults(libretro_dirs=[str(tmp_path)]),
        consoles={"nes": ConsoleSpec("nes", "NES", [".nes"], core="fceumm")},
    )
    cmd = emu.build_command("nes", "/roms/g.nes")
    assert cmd[0] == "retroarch"
    assert cmd[2].endswith("fceumm_libretro.so")
    assert emu.core_available(emu.get("nes")) is False


def test_finds_core_nested_one_level(tmp_path):
    nested = tmp_path / "lr-fceumm"
    nested.mkdir()
    core = nested / "fceumm_libretro.so"
    core.write_bytes(b"\x00")
    emu = EmulatorConfig(
        defaults=EmuDefaults(libretro_dirs=[str(tmp_path)]),
        consoles={"nes": ConsoleSpec("nes", "NES", [".nes"], core="fceumm")},
    )
    assert emu.resolve_core(emu.get("nes")) == str(core)


def test_standalone_command_substitutes_rom():
    emu = EmulatorConfig(
        defaults=EmuDefaults(),
        consoles={"ps2": ConsoleSpec("ps2", "PS2", [".iso"],
                                     cmd=["PCSX2-Qt", "{rom}"])},
    )
    assert emu.build_command("ps2", "/roms/x.iso") == ["PCSX2-Qt", "/roms/x.iso"]


def test_unknown_console_raises():
    emu = EmulatorConfig(defaults=EmuDefaults(), consoles={})
    with pytest.raises(UnknownConsole):
        emu.build_command("dreamcast", "/x.cdi")
