"""Visual Pinball X system: install script, settings patcher, launch path,
button mapping (layouts / key bridge / F3), category and table artwork."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import sys
import tarfile
import threading
import types
from pathlib import Path

import pytest

from arcadia.common import emulators, layouts
from arcadia.common.categories import CategoryMap
from arcadia.common.emulators import ConsoleSpec, EmuDefaults, EmulatorConfig
from arcadia.common.models import ContentItem, ContentKind
from arcadia.hw.deck import builtin_profiles
from arcadia.hw.key_bridge import KeyBridge, evdev_key_name
from arcadia.launchers.rom import RomLauncher
from arcadia.launchers.vpinball import ini_from_cmd, patch_ini, prepare_vpx, program_path

ROOT = Path(__file__).resolve().parent.parent


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


fpg = _load_script("fetch_pc_games")
fvp = _load_script("fetch_vpinball")


# -- settings patcher -------------------------------------------------------------
INI = """[Version]
VPinballX = 10.8.1

[Player]
; Cache Mode
CacheMode = 1
PlayfieldFullScreen =
BGSet = 2

[Input]
Device.SDLJoy_0300abc_1.Type =
Device.SDLJoy_0300abc_1.NoAutoLayout =
Device.SDLJoy_0300abc_2.NoAutoLayout = 0
Mapping.LeftFlipper =
"""


def test_patch_ini_sets_cabinet_keys_and_keeps_the_rest():
    out = patch_ini(INI)
    assert "CacheMode = 0" in out and "CacheMode = 1" not in out
    assert "PlayfieldFullScreen = 1" in out
    assert "BGSet = 2" in out and "VPinballX = 10.8.1" in out and "; Cache Mode" in out
    assert "Device.SDLJoy_0300abc_1.NoAutoLayout = 1" in out
    assert "Device.SDLJoy_0300abc_2.NoAutoLayout = 1" in out
    assert "Device.SDLJoy_0300abc_1.Type =" in out and "Mapping.LeftFlipper =" in out
    assert patch_ini(out) == out                        # idempotent


def test_patch_ini_adds_missing_section_and_keys():
    out = patch_ini("[Version]\nVPinballX = 10.8.1\n")
    assert "[Player]\nCacheMode = 0\nPlayfieldFullScreen = 1" in out
    assert patch_ini("").startswith("[Player]")


def test_prepare_vpx_creates_ini_and_clears_table_cache(tmp_path):
    table = tmp_path / "Roms" / "vpx" / "T" / "T.vpx"
    (table.parent / "cache" / "sub").mkdir(parents=True)
    table.write_bytes(b"x")
    ini = tmp_path / "config" / "vpinball.ini"
    prepare_vpx(ini, table)
    assert "CacheMode = 0" in ini.read_text()
    assert not (table.parent / "cache").exists() and table.exists()


def test_ini_from_cmd():
    assert ini_from_cmd(["vpx", "-Ini", "/c/v.ini", "-Play", "t.vpx"]) == "/c/v.ini"
    assert ini_from_cmd(["vpx", "-Play", "t.vpx"]) is None


# -- emulators.toml: placeholders + installed check --------------------------------
def test_cmd_placeholders_resolved(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "emulators.toml").write_text(
        '[console.vpx]\ntitle = "Visual Pinball"\nextensions = [".vpx"]\n'
        'cmd = ["{vpinball}", "-Ini", '
        '"{config}/vpinball.ini", "-Play", "{rom}"]\nfolder_launch = ["*.vpx"]\n')
    emu = emulators.load(cfg / "emulators.toml")
    root = cfg.resolve().parent
    emu.placeholders["vpinball"] = str(program_path(root, "gl"))
    cmd = emu.build_command("vpx", "/t/{odd} name.vpx")
    assert cmd == [f"{root}/Emulators/vpinball-gl/VPinballX_GL", "-Ini",
                   f"{cfg.resolve()}/vpinball.ini", "-Play", "/t/{odd} name.vpx"]
    spec = emu.get("vpx")
    assert emu.core_available(spec) is False
    prog = Path(cmd[0])
    prog.parent.mkdir(parents=True)
    prog.write_bytes(b"")
    assert emu.core_available(spec) is True
    # switching the renderer (F4) changes the program at once
    emu.placeholders["vpinball"] = str(program_path(root, "bgfx"))
    assert emu.build_command("vpx", "t.vpx")[0].endswith("vpinball-bgfx/VPinballX_BGFX")
    assert emu.core_available(spec) is False
    assert program_path(root, "nonsense") == program_path(root, "bgfx")


def test_shipped_config_has_vpx_console():
    emu = emulators.load(ROOT / "config" / "emulators.toml")
    spec = emu.get("vpx")
    assert spec.title == "Visual Pinball" and spec.folder_launch == ["*.vpx"]
    assert spec.cmd[0] == "{vpinball}"


# -- launcher ---------------------------------------------------------------------
class TermProc:
    """A standalone program: no stdin channel; exits on terminate()."""

    def __init__(self, ignores_terminate=False):
        self.done = threading.Event()
        self.returncode = None
        self.ignores_terminate = ignores_terminate
        self.killed = self.terminated = False

    def wait(self, timeout=None):
        import subprocess
        if not self.done.wait(timeout if timeout is not None else 5):
            if timeout is not None:
                raise subprocess.TimeoutExpired("vpx", timeout)
        return self.returncode

    def terminate(self):
        self.terminated = True
        if not self.ignores_terminate:
            self.returncode = -15
            self.done.set()

    def kill(self):
        self.killed = True
        self.returncode = -9
        self.done.set()


def _vpx_setup(tmp_path, proc, fire=True):
    prog = tmp_path / "VPinballX_GL"
    prog.write_bytes(b"")
    ini = tmp_path / "vpinball.ini"
    emu = EmulatorConfig(EmuDefaults(), {"vpx": ConsoleSpec(
        "vpx", "Visual Pinball", [".vpx"],
        cmd=[str(prog), "-Ini", str(ini), "-Play", "{rom}"], folder_launch=["*.vpx"])})
    table = tmp_path / "Roms" / "vpx" / "T" / "T.vpx"
    table.parent.mkdir(parents=True)
    table.write_bytes(b"x")
    item = ContentItem(id="rom:vpx:T", title="T", kind=ContentKind.ROM,
                       target=str(table), section="Roms", console="vpx")
    calls = {"bridge": []}

    def popen(cmd, **kw):
        calls["cmd"], calls["kw"] = cmd, kw
        return proc

    def watch(on_arm, on_cancel, on_fire):
        class W:
            def start(self):
                if fire:
                    threading.Thread(target=lambda: (on_arm(), on_fire()),
                                     daemon=True).start()
                return True

            def stop(self):
                calls["stopped"] = True
        return W()

    launcher = RomLauncher(
        emu, exit_watch=watch, popen=popen, session_overlay=tmp_path / "session.cfg",
        layout_hook=lambda it: ([], None, {"p1_l2": "left shift"}),
        bridge_set=lambda m: calls["bridge"].append(dict(m)),
        bridge_clear=lambda: calls["bridge"].append("clear"), quit_grace=0.3)
    return launcher, item, calls, ini


def test_vpx_combo_terminates_and_counts_as_played(tmp_path):
    proc = TermProc()
    launcher, item, calls, ini = _vpx_setup(tmp_path, proc)
    res = launcher.launch(item)
    assert res.ok, res.detail                      # no refund for a combo exit
    assert proc.terminated and launcher.exited_by_combo and calls["stopped"]
    assert calls["kw"] == {}                       # no stdin channel
    assert calls["bridge"] == [{"p1_l2": "left shift"}, "clear"]
    assert "CacheMode = 0" in ini.read_text()      # settings prepared
    assert not (tmp_path / "session.cfg").exists()  # no RetroArch overlay


def test_vpx_killed_if_it_ignores_terminate(tmp_path):
    proc = TermProc(ignores_terminate=True)
    launcher, item, _, _ = _vpx_setup(tmp_path, proc)
    assert launcher.launch(item).ok and proc.killed


def test_vpx_crash_is_still_a_failure(tmp_path):
    launcher, item, _, _ = _vpx_setup(tmp_path, TermProc(), fire=False)
    launcher.exit_watch = None
    launcher._runner = lambda cmd: types.SimpleNamespace(returncode=1)
    assert not launcher.launch(item).ok


def test_vpx_not_installed_message(tmp_path):
    launcher, item, _, _ = _vpx_setup(tmp_path, TermProc())
    (tmp_path / "VPinballX_GL").unlink()
    res = launcher.launch(item)
    assert not res.ok and "fetch_vpinball.py --renderer gl" in res.detail


# -- layouts / key bridge ---------------------------------------------------------
def test_vpx_plan_bridges_controls_to_vpx_keys():
    lay = layouts._layouts_from_raw(layouts.DEFAULT_LAYOUTS)["pinball"]
    plan = layouts.build_plan(lay, "vpx", builtin_profiles()["joystick"])
    assert plan.overlay == [] and plan.remap == {}
    assert plan.bridge["p1_l2"] == "left shift"
    assert plan.bridge["p2_l2"] == "right shift"
    assert plan.bridge["p1_r2"] == plan.bridge["p1_left"] == "z"        # nudge left
    assert plan.bridge["p2_r2"] == plan.bridge["p2_right"] == "/"       # nudge right
    assert plan.bridge["p1_up"] == plan.bridge["p2_up"] == "space"      # nudge forward
    assert plan.bridge["p1_b1"] == plan.bridge["p2_b1"] == "return"
    assert plan.bridge["p1_b2"] == plan.bridge["p2_b2"] == "left alt"
    assert plan.bridge["p1_start"] == "1"
    assert plan.bridge["p1_coin"] == plan.bridge["p2_coin"] == "5"
    # a keyboard deck (X-Arcade) gets no VPX plan
    assert layouts.build_plan(lay, "vpx", builtin_profiles()["xarcade"]) is None


def test_bridge_key_names_cover_retroarch_and_vpx():
    names = layouts.bridge_key_names(layouts._layouts_from_raw(layouts.DEFAULT_LAYOUTS))
    assert {"insert", "home", "left shift", "right shift", "return", "left alt",
            "1", "5", "z", "/", "space"} <= set(names)


def test_evdev_key_names():
    assert evdev_key_name("left shift") == "KEY_LEFTSHIFT"
    assert evdev_key_name("right shift") == "KEY_RIGHTSHIFT"
    assert evdev_key_name("left alt") == "KEY_LEFTALT"
    assert evdev_key_name("return") == "KEY_ENTER"
    assert evdev_key_name("1") == "KEY_1"
    assert evdev_key_name("insert") == "KEY_INSERT"
    assert evdev_key_name("/") == "KEY_SLASH"
    assert evdev_key_name("space") == "KEY_SPACE"
    assert evdev_key_name("z") == "KEY_Z"


def test_key_bridge_skips_unknown_keys():
    codes = {"KEY_LEFTSHIFT": 42, "KEY_ENTER": 28}
    made = {}

    class UI:
        def __init__(self, caps, name):
            made["caps"] = caps

        def write(self, *a):
            made.setdefault("w", []).append(a)

        def syn(self):
            pass

    ev = types.SimpleNamespace(ecodes=types.SimpleNamespace(EV_KEY=1, ecodes=codes),
                               UInput=UI)
    kb = KeyBridge(["left shift", "return", "nosuchkey"], evdev_mod=ev)
    assert sorted(made["caps"][1]) == [28, 42]
    kb.press("left shift", True)
    assert made["w"] == [(1, 42, 1)]


def _vpx_editor(tmp_path):
    lays = layouts._layouts_from_raw(layouts.DEFAULT_LAYOUTS)
    return lays, layouts.VpxButtons.attach(tmp_path / "vpinball_buttons.toml", lays)


def test_vpx_buttons_toggle_moves_saves_and_reloads(tmp_path):
    lays, ed = _vpx_editor(tmp_path)
    assert ed.controls_for("launch") == ["p1_b1", "p2_b1"]
    assert ed.toggle("launch", "p1_b3") is True
    assert ed.toggle("fire", "p1_b1") is True              # moved from launch
    assert ed.controls_for("launch") == ["p1_b3", "p2_b1"]
    assert ed.toggle("fire", "p1_b1") is False             # toggled off
    # the live layout uses the change at once
    assert lays["pinball"].consoles["vpx"]["joy_keys"]["p1_b3"] == "return"
    lays2, ed2 = _vpx_editor(tmp_path)                     # reload from file
    assert ed2.controls_for("launch") == ["p1_b3", "p2_b1"]
    assert "p1_b1" not in ed2.joy_keys
    ed2.reset("launch")
    assert ed2.controls_for("launch") == ["p1_b1", "p2_b1"]


def test_shipped_vpx_layout_matches_vpx_actions():
    _, lays = layouts.load_layouts(ROOT / "config" / "control_layouts.toml")
    keys = set(lays["pinball"].consoles["vpx"]["joy_keys"].values())
    assert keys == layouts.VPX_KEYS


# -- deck: coin buttons + F3 section ----------------------------------------------
def test_joystick_deck_has_coin_buttons_on_raw_8():
    deck = builtin_profiles()["joystick"]
    for p in ("p1", "p2"):
        c = deck.control(f"{p}_coin")
        assert (c.source, c.joy_player, c.joy_code) == ("button", p, "8")
    assert deck.menu_bindings["insert_coin"][:2] == ["p1_coin", "p2_coin"]


def test_deck_screen_vpx_capture(tmp_path):
    from arcadia.hw.emulator_input import EmulatorInputMap
    from arcadia.ui.deck_screen import DeckScreen
    now = [0.0]
    deck = builtin_profiles()["joystick"]
    scr = DeckScreen(deck, tmp_path / "deck.toml", EmulatorInputMap(),
                     tmp_path / "src.toml", tmp_path / "ov.cfg", clock=lambda: now[0])
    _, ed = _vpx_editor(tmp_path)
    scr.set_vpx_buttons(ed)
    scr.open()
    scr.idx = scr.rows.index(("vpx", "fire"))
    scr.handle_keydown("return")
    assert scr.vpx_capturing == "fire"
    scr.handle_joy_identify("p1", "button", "2")          # P1 Button 3
    assert scr.vpx_capturing is None and "p1_b3" in ed.controls_for("fire")
    scr.handle_keydown("escape")                          # same press, as a menu key
    assert scr.active                                     # swallowed, not "close"
    assert scr.status.startswith("Fire / lockbar: added P1 Button 3")
    now[0] = 1.0
    scr.idx = scr.rows.index(("vpx", "fire"))
    scr.handle_keydown("r")
    assert ed.controls_for("fire") == ["p1_b2", "p2_b2"]


def test_deck_screen_has_no_vpx_rows_for_keyboard_deck(tmp_path):
    from arcadia.hw.emulator_input import EmulatorInputMap
    from arcadia.ui.deck_screen import DeckScreen
    scr = DeckScreen(builtin_profiles()["xarcade"], tmp_path / "deck.toml",
                     EmulatorInputMap(), tmp_path / "s.toml", tmp_path / "o.cfg")
    scr.set_vpx_buttons(_vpx_editor(tmp_path)[1])
    assert not any(kind == "vpx" for kind, _ in scr.rows)


# -- category + artwork -----------------------------------------------------------
def test_vpx_tables_default_to_pinball():
    cmap = CategoryMap()
    assert cmap.category_of("rom:vpx:Some Table") == "Pinball"
    cmap.set("rom:vpx:Some Table", "Sports")
    assert cmap.category_of("rom:vpx:Some Table") == "Sports"


def test_table_art_prefers_wheel_image(tmp_path):
    from arcadia.ui.content_scan import _find_table_art
    t = tmp_path / "T"
    (t / "media").mkdir(parents=True)
    (t / "shot.jpg").write_bytes(b"")
    (t / "media" / "backglass.png").write_bytes(b"")
    assert _find_table_art(t).endswith("backglass.png")
    (t / "media" / "wheelart.png").write_bytes(b"")
    assert _find_table_art(t).endswith("wheelart.png")
    (t / "media" / "wheelart.png").unlink()
    (t / "media" / "backglass.png").unlink()
    assert _find_table_art(t).endswith("shot.jpg")


# -- installer --------------------------------------------------------------------
def _tarball(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.fixture
def x86(monkeypatch):
    monkeypatch.setattr(fvp.platform, "machine", lambda: "x86_64")


def _pin(monkeypatch, renderer, data):
    label, folder, program, url, _ = fvp.BUILDS[renderer]
    monkeypatch.setitem(fvp.BUILDS, renderer,
                        (label, folder, program, url, hashlib.sha256(data).hexdigest()))


@pytest.mark.parametrize("renderer,program", [("bgfx", "VPinballX_BGFX"),
                                               ("gl", "VPinballX_GL")])
def test_install_build(tmp_path, monkeypatch, x86, renderer, program):
    data = _tarball({f"./{program}": b"elf", "./assets/a.txt": b"a"})
    _pin(monkeypatch, renderer, data)
    emus = tmp_path / "Emulators"
    r = fvp.install_build(renderer, emus, get=lambda url: data)
    dest = program_path(tmp_path, renderer).parent      # where Arcadia looks for it
    assert r.status == "installed" and r.detail == str(dest)
    assert (dest / program).stat().st_mode & 0o111
    assert (dest / "assets" / "a.txt").read_bytes() == b"a"
    assert not dest.with_name(dest.name + ".part").exists()
    r2 = fvp.install_build(renderer, emus, get=lambda url: pytest.fail("downloaded again"))
    assert r2.status == "exists"


def test_builds_match_launcher_renderers():
    from arcadia.launchers.vpinball import RENDERERS
    assert {k: (v[1], v[2]) for k, v in fvp.BUILDS.items()} == \
        {k: (v[1], v[2]) for k, v in RENDERERS.items()}


def test_install_build_rejects_bad_checksum(tmp_path, x86):
    with pytest.raises(fvp.VerifyError):
        fvp.install_build("bgfx", tmp_path, get=lambda url: b"not it")
    assert not (tmp_path / "vpinball-bgfx").exists()


def test_install_build_rejects_unsafe_archive(tmp_path, monkeypatch, x86):
    data = _tarball({"../evil": b"x", "VPinballX_BGFX": b"elf"})
    _pin(monkeypatch, "bgfx", data)
    with pytest.raises(fvp.VerifyError):
        fvp.install_build("bgfx", tmp_path / "E", get=lambda url: data)
    assert not (tmp_path / "evil").exists() and not (tmp_path / "E" / "vpinball-bgfx").exists()


def test_install_build_skips_other_cpus(tmp_path, monkeypatch):
    monkeypatch.setattr(fvp.platform, "machine", lambda: "aarch64")
    r = fvp.install_build("gl", tmp_path, get=lambda url: pytest.fail("no download"))
    assert r.status == "FAILED" and "x86_64" in r.detail


# -- F4 renderer row ---------------------------------------------------------------
def test_f4_renderer_row_cycles_and_flags_missing_build():
    from arcadia.common import saves
    from arcadia.ui.options_screen import ConfigScreen
    paths = saves.RetroArchPaths(Path("/nonexistent/s"), Path("/nonexistent/v"), info_dirs=[])
    mgr = saves.SaveManager(saves.SaveSettings(), saves.SaveStore(paths, lambda c: ""),
                            "/nonexistent/o.cfg")
    state = {"r": "bgfx"}
    scr = ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                       vpx_renderer_get=lambda: state["r"],
                       vpx_renderer_set=lambda r: state.update(r=r),
                       vpx_renderer_installed=lambda r: r == "bgfx")
    scr.open()
    assert ("vpx_renderer",) in scr.rows
    assert scr._row_text(("vpx_renderer",))[1].startswith("BGFX")
    scr._activate(("vpx_renderer",), 1, False)
    assert state["r"] == "gl" and "fetch_vpinball.py --renderer gl" in scr.status
    assert "(not installed)" in scr._row_text(("vpx_renderer",))[1]


def test_config_vpinball_renderer(tmp_path):
    from arcadia.common import config
    (tmp_path / "config").mkdir()
    f = tmp_path / "config" / "arcadia.toml"
    f.write_text('[ui]\nvpinball_renderer = "GL"\n')
    assert config.load(f, root=tmp_path).vpinball_renderer == "gl"
    f.write_text('[ui]\nvpinball_renderer = "vulkan"\n')
    assert config.load(f, root=tmp_path).vpinball_renderer == "bgfx"


def test_vpx_magna_saves_and_p2_start_mapped():
    """Magna saves (tables' "action" button, e.g. Pirates Life's bounty choice)
    sit on K3 of each board, and P2 Start starts / adds players too."""
    from arcadia.common import layouts
    from arcadia.hw.key_bridge import evdev_key_name
    keys = layouts.DEFAULT_LAYOUTS["pinball"]["console"]["vpx"]["joy_keys"]
    assert keys["p1_b3"] == "left ctrl" and keys["p2_b3"] == "right ctrl"
    assert keys["p1_start"] == keys["p2_start"] == "1"
    actions = {aid: key for aid, _, key in layouts.VPX_ACTIONS}
    assert actions["left_magna"] == "left ctrl" and actions["right_magna"] == "right ctrl"
    names = layouts.bridge_key_names(layouts._layouts_from_raw(layouts.DEFAULT_LAYOUTS))
    assert {"left ctrl", "right ctrl"} <= set(names)
    assert evdev_key_name("right ctrl") == "KEY_RIGHTCTRL"
