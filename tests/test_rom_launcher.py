from arcadia.common.emulators import ConsoleSpec, EmuDefaults, EmulatorConfig
from arcadia.common.models import ContentItem, ContentKind
from arcadia.launchers.rom import RomLauncher


class FakeProc:
    def __init__(self, returncode=0):
        self.returncode = returncode


def make_emu(tmp_path, enabled=True):
    core = tmp_path / "fceumm_libretro.so"
    core.write_bytes(b"\x00")
    return EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)]),
        consoles={
            "nes": ConsoleSpec("nes", "NES", [".nes"], core="fceumm", enabled=enabled),
            "ps2": ConsoleSpec("ps2", "PS2", [".iso"], cmd=["PCSX2-Qt", "{rom}"],
                               enabled=False, notes="experimental"),
        },
    )


def _rom(tmp_path, console="nes", name="game.nes"):
    rom = tmp_path / name
    rom.write_bytes(b"\x00")
    return ContentItem(id=f"rom:{console}:{name}", title=name, kind=ContentKind.ROM,
                       target=str(rom), section="Roms", console=console)


def test_launches_and_builds_command(tmp_path):
    emu = make_emu(tmp_path)
    calls = []
    launcher = RomLauncher(emu, runner=lambda cmd: calls.append(cmd) or FakeProc(0))
    res = launcher.launch(_rom(tmp_path))
    assert res.ok
    assert calls[0][0] == "retroarch"
    assert calls[0][-1].endswith("game.nes")


def test_disabled_console_not_launched(tmp_path):
    emu = make_emu(tmp_path)
    rom = tmp_path / "x.iso"
    rom.write_bytes(b"\x00")
    item = ContentItem(id="rom:ps2:x", title="x", kind=ContentKind.ROM,
                       target=str(rom), section="Roms", console="ps2")
    calls = []
    launcher = RomLauncher(emu, runner=lambda cmd: calls.append(cmd) or FakeProc(0))
    res = launcher.launch(item)
    assert not res.ok
    assert "disabled" in res.detail
    assert calls == []  # never ran


def test_unknown_console(tmp_path):
    emu = make_emu(tmp_path)
    item = ContentItem(id="rom:x:y", title="y", kind=ContentKind.ROM,
                       target=str(tmp_path / "y.nes"), section="Roms", console="saturn")
    (tmp_path / "y.nes").write_bytes(b"\x00")
    launcher = RomLauncher(emu, runner=lambda cmd: FakeProc(0))
    res = launcher.launch(item)
    assert not res.ok
    assert "no emulator configured" in res.detail


def test_missing_rom_file(tmp_path):
    emu = make_emu(tmp_path)
    item = ContentItem(id="rom:nes:z", title="z", kind=ContentKind.ROM,
                       target=str(tmp_path / "missing.nes"), section="Roms", console="nes")
    launcher = RomLauncher(emu, runner=lambda cmd: FakeProc(0))
    res = launcher.launch(item)
    assert not res.ok
    assert "not found" in res.detail


def test_emulator_binary_missing(tmp_path):
    emu = make_emu(tmp_path)

    def boom(cmd):
        raise FileNotFoundError(cmd[0])

    launcher = RomLauncher(emu, runner=boom)
    res = launcher.launch(_rom(tmp_path))
    assert not res.ok
    assert "not installed" in res.detail


def test_nonzero_exit_reported(tmp_path):
    emu = make_emu(tmp_path)
    launcher = RomLauncher(emu, runner=lambda cmd: FakeProc(1))
    res = launcher.launch(_rom(tmp_path))
    assert not res.ok
    assert "code 1" in res.detail


def test_missing_core_refuses_before_launch(tmp_path):
    # Emu config points at a core file that does not exist -> must not launch.
    emu = EmulatorConfig(
        defaults=EmuDefaults(retroarch="retroarch", libretro_dirs=[str(tmp_path)]),
        consoles={"nes": ConsoleSpec("nes", "NES", [".nes"], core="nestopia",
                                     enabled=True)},
    )
    calls = []
    launcher = RomLauncher(emu, runner=lambda cmd: calls.append(cmd) or FakeProc(0))
    res = launcher.launch(_rom(tmp_path))
    assert not res.ok
    assert "not installed" in res.detail
    assert "nestopia" in res.detail
    assert calls == []  # never invoked RetroArch
