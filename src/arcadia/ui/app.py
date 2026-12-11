"""Arcadia front-end shell (Phase 1 + Phase 2 launch).

Full-screen menu over Roms / Games / Web sections with a live credit balance.
ROM items launch their configured emulator (Phase 2); Game items are Phase 3.
Requires the optional ``ui`` extra (pygame). If no credit daemon is running it
starts an embedded one so ``arcadia-ui`` works as a single-command dev demo.
"""

from __future__ import annotations

import argparse
import logging
import queue
import threading
from pathlib import Path

from ..common import config as cfgmod
from ..common import control_presets
from ..common import emulators as emumod
from ..common import saves as savemod
from ..common.attract_demos import load_demo_games, set_default_seconds
from ..common.categories import group_by_category, load_categories
from ..common.favorites import load_favorites
from ..common import layouts as layoutmod
from ..common import gameinfo as infomod
from ..common.logging import setup
from ..common.models import ContentKind
from ..creditd.client import CreditClient, CreditDaemonError
from ..hw.controls import Action, KeyboardControls
from ..hw.deck import builtin_profiles, load_deck, save_deck
from ..hw import exit_combo as exitmod
from ..hw import joystick_device as joydev
from ..hw.joystick_input import JoystickDeckWatcher
from ..hw.key_bridge import KeyBridge
from ..launchers import vpinball as vpxmod
from ..hw.emulator_input import (
    default_retroarch_cfg_path, hotkeys_to_disable, load_emulator_input,
    pygame_to_retroarch,
)
from ..launchers import GameLauncher, LaunchResult, RomLauncher, WebLauncher
from ..sdk import GameContext, GameError, load_entry
from . import theme
from .artwork_screen import ArtworkScreen
from .content_scan import scan_all
from .controls_screen import ControlsScreen
from .deck_screen import DeckScreen
from .images import ImageCache
from .menu import Group, MenuModel
from .options_screen import ConfigScreen, GameOptionsScreen
from .save_screens import InitialsEntry, SaveChooser
from . import window as winmod
from .bootscreen import play_boot, resolve_style
from .idle import IdleTimer
from .keyrepeat import KeyRepeater
from .sfx import SoundPlayer
from ..common import sounds as soundsmod
from . import temps_view
from . import scoreboard_view as sb_view
from ..common import scores as scoresmod
from ..common import catdb as _catdb
from ..hw.temps import TempMonitor
from . import themes as themesmod

log = logging.getLogger("arcadia.ui")


def _ensure_creditd(cfg) -> tuple[CreditClient, object | None, object | None]:
    """Return ``(client, embedded_service, acceptor)``.

    If a ``creditd`` is already running we just connect to it and own neither the
    service nor the acceptor (both ``None``). Otherwise we start an embedded
    service and — when a hardware coin backend is configured — start the coin
    acceptor, so launching the UI alone reads real coins. The returned objects
    are handed back so the caller can stop them on shutdown.
    """
    client = CreditClient(cfg.socket_path)
    try:
        client.ping()
        return client, None, None
    except CreditDaemonError:
        log.info("no creditd running; starting embedded credit service")
        from ..creditd.ledger import Ledger
        from ..creditd.service import CreditService
        ledger = Ledger(cfg.ledger_db)
        svc = CreditService(ledger, cfg.socket_path, cfg.coin_map)
        svc.start()
        client.ping()
        acceptor = _start_embedded_acceptor(cfg, svc)
        return client, svc, acceptor


def _start_embedded_acceptor(cfg, svc) -> object | None:
    """Start the configured hardware coin acceptor against an embedded service.

    Returns the running acceptor (so it can be stopped later), or ``None`` for
    the mock backend or if the hardware fails to start — the UI stays up either
    way. Coins post straight to the shared ledger, which notifies the UI's
    balance subscription just like the standalone daemon does.
    """
    if cfg.coin_backend == "mock":
        return None
    from ..hw.coin import build_acceptor

    def on_coin(pulses: int) -> None:
        units = svc.apply_coin(pulses)
        if units is None:
            log.warning("coin: %s pulses -> no mapping (check [coins] in config)",
                        pulses)
        else:
            log.info("coin: %s pulses -> +%s units (balance %s)",
                     pulses, units, svc.ledger.balance())

    acceptor = build_acceptor(cfg.coin_backend, cfg.serial_port,
                              cfg.serial_baud, cfg.coin_gpio_pin)
    try:
        acceptor.start(on_coin)
        log.info("embedded coin acceptor '%s' started on %s",
                 cfg.coin_backend, cfg.serial_port)
        return acceptor
    except Exception as exc:  # noqa: BLE001 - keep the UI up regardless
        log.error("coin acceptor '%s' failed to start: %s", cfg.coin_backend, exc)
        return None


def _dispatch_launch(item, launchers, resume=None) -> LaunchResult:
    for launcher in launchers:
        if launcher.can_handle(item):
            if isinstance(launcher, RomLauncher):
                return launcher.launch(item, resume=resume)
            return launcher.launch(item)
    return LaunchResult(False, "no launcher for this item")


def build_library_sections(scanned: dict, favorites, categories) -> dict:
    """Menu sections in tab order. Favorites/Categories reuse the scanned items
    (pointers by id — no files are copied or moved)."""
    launchable = [*scanned.get("Roms", []), *scanned.get("Games", [])]
    by_id = {it.id: it for it in launchable}
    fav_items = [by_id[i] for i in favorites.ids if i in by_id]
    cat_groups = [Group(key=name, name=name, items=items)
                  for name, items in group_by_category(launchable, categories)]
    return {"Favorites": fav_items, "Categories": cat_groups, **scanned}


def _try_launch(item, cfg, client: CreditClient, launchers, set_toast, pygame,
                win_mode: str = winmod.DEFAULT_MODE, resume=None, sfx=None) -> None:
    # Charge per-play cost up front; wager games manage their own economy.
    charged = False
    if item.cost_policy == "per_play" and item.cost > 0:
        try:
            client.debit(item.cost, reason="play", ref=item.id)
            charged = True
        except CreditDaemonError:
            if sfx is not None:
                sfx.play("denied")
            set_toast(f"Insert {cfg.credits.format(item.cost)} to play")
            return

    # A ROM/emulator takes over the screen while it runs (a blocking subprocess).
    external = item.kind == ContentKind.ROM

    if sfx is not None:
        sfx.stop()                          # cut the "select" blip
        length = sfx.play("launch")
        if external:
            if length:                      # let it finish, then free the sound
                pygame.time.wait(int(min(length, 0.8) * 1000))   # device for the game
            sfx.suspend()

    result = _dispatch_launch(item, launchers, resume)

    if external:
        # The emulator has exited: pull Arcadia back to the front (no alt-tab)
        # and drop any stray input that arrived while it had focus.
        try:
            winmod.raise_to_front(pygame, getattr(cfg, "display_index", 0), win_mode)
            pygame.event.clear()
            # If the display surface stops being the window's framebuffer, the
            # menu still takes input but the screen freezes — say so loudly.
            if winmod.display_is_framebuffer(pygame) is False:
                log.warning("post-ROM display surface is detached from the window; "
                            "the screen may not update")
        except Exception:  # noqa: BLE001 - best-effort on headless/dev
            pass

    # Refund if we charged but the launch did not actually start.
    if charged and not result.ok:
        try:
            client.credit(item.cost, reason="refund", ref=item.id)
            set_toast(f"{result.detail} — refunded")
            return
        except CreditDaemonError:
            pass
    set_toast(result.detail)


class _JoyComboAdapter:
    """Makes the single long-lived :class:`JoystickDeckWatcher` look like a
    per-launch exit-combo watcher to ``RomLauncher``/``run_game`` (which call
    ``.start()``/``.stop()`` once per game) — the watcher's device reader
    already runs continuously, only its combo callbacks are per-launch.
    """

    def __init__(self, watcher: JoystickDeckWatcher, on_arm, on_cancel, on_fire):
        self._watcher = watcher
        self._on_arm, self._on_cancel, self._on_fire = on_arm, on_cancel, on_fire

    def start(self) -> bool:
        self._watcher.set_combo_callbacks(self._on_arm, self._on_cancel, self._on_fire)
        return True

    def stop(self) -> None:
        self._watcher.clear_combo_callbacks()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arcadia-ui")
    parser.add_argument("--config")
    parser.add_argument("--windowed", action="store_true", help="run in a window")
    parser.add_argument("--fullscreen-mode", dest="fullscreen_mode",
                        choices=winmod.MODES,
                        help="override [ui] fullscreen_mode (default: borderless)")
    parser.add_argument("--display", type=int, default=None,
                        help="which monitor to open on (override [ui] display_index)")
    args = parser.parse_args(argv)

    setup("arcadia-ui")
    cfg = cfgmod.load(args.config)
    emu = emumod.load(cfg.emulators_path)
    # Visual Pinball: {vpinball} = the build chosen in F4 (BGFX or OpenGL).
    emu.placeholders["vpinball"] = str(vpxmod.program_path(cfg.root, cfg.vpinball_renderer))

    try:
        import pygame
    except ImportError:
        print("pygame is required for the UI. Install it with:\n"
              "    pip install -e '.[ui]'")
        return 1

    client, _embedded, _acceptor = _ensure_creditd(cfg)
    controls_path = cfg.root / "config" / "controls.toml"
    controls = KeyboardControls.from_toml(controls_path)

    # Emulator input: our source map + the overlay RetroArch reads.
    source_path = cfg.root / "config" / "emulator_input.toml"
    imap = load_emulator_input(source_path)

    # Arcade deck (Phase 5): a keyboard/mouse HID. Its menu keymap is resolved
    # alongside the keyboard; F3 opens the Deck screen to calibrate / apply it.
    deck = load_deck(cfg.deck_path)
    controls_screen = ControlsScreen(
        controls, imap,
        controls_path=controls_path,
        overlay_path=emu.defaults.appendconfig,
        source_path=source_path,
        retroarch_cfg_path=default_retroarch_cfg_path(),
        deck=deck,
    )
    deck_screen = DeckScreen(deck, cfg.deck_path, imap, source_path,
                             overlay_path=emu.defaults.appendconfig)
    # Trackball (mouse) -> menu scroll accumulator.
    trackball = {"accum": 0.0}

    # Save system: per-game modes (config/saves.toml) + RetroArch's state files.
    config_dir = cfg.root / "config"
    save_settings = savemod.load_settings(config_dir / "saves.toml")
    ra_paths = savemod.RetroArchPaths.from_cfg(default_retroarch_cfg_path())

    def _core_for(console: str, target: str | None = None) -> str:
        return emu.core_for(console, target)   # per game file: PC mixes engines

    save_mgr = savemod.SaveManager(save_settings,
                                   savemod.SaveStore(ra_paths, _core_for),
                                   config_dir / "retroarch-saves.cfg")

    # Library views: Favorites + Categories point at the scanned items by id.
    favorites = load_favorites(config_dir / "favorites.toml")
    categories = load_categories(config_dir / "categories.toml")
    # Attract-mode game demos: games launched during idle to play their own
    # built-in demo (see ui/app.py's play_attract_demos / RomLauncher.play_demo).
    demo_cfg = load_demo_games(cfg.attract_demos_path)
    scanned = scan_all(cfg, emu)
    _sections = build_library_sections(scanned, favorites, categories)
    if cfg.scoreboard in ("tab", "both"):
        _sections = {"Scoreboard": [], **_sections}
    model = MenuModel(_sections,
                      grouped_sections=("Roms", "Categories"),
                      mixed_sections=("Favorites", "Categories"))
    model.marks = set(favorites.ids)
    model.select_section("Favorites" if len(favorites) else "Roms")

    # Extra details for the art panel (year, publisher, players, …) + play stats.
    ra_cfg_path = default_retroarch_cfg_path()
    info_provider = infomod.InfoProvider(
        infomod.load_gameinfo(config_dir / "gameinfo.json"), categories, save_mgr,
        infomod.runtime_log_dir(savemod.read_retroarch_cfg(ra_cfg_path),
                                ra_cfg_path.parent))

    def refresh_library() -> None:
        info_provider.invalidate()
        sections = build_library_sections(scanned, favorites, categories)
        model.replace_section("Favorites", sections["Favorites"])
        model.replace_section("Categories", sections["Categories"])
        model.marks = set(favorites.ids)

    # Scoreboard: high scores read from save states / MAME .hi files.
    score_book = scoresmod.ScoreBook.load(config_dir / "scoreboard.json")
    _crc_cache: dict[str, set] = {}

    def _crcs_of(item) -> set:
        if item.target not in _crc_cache:
            _crc_cache[item.target] = _catdb.rom_crcs(item.target, item.console)
        return _crc_cache[item.target]

    scoreboard = scoresmod.Scoreboard(
        scoresmod.load_recipes(config_dir / "score_recipes.toml"), save_mgr.store,
        score_book, _crcs_of)
    sb_lock = threading.Lock()
    sb_state = {"games": [], "version": 0, "rolls": {}, "band": [], "t0": 0, "on": False,
                "by_key": {}}

    def refresh_scores(background: bool = True) -> None:
        def work() -> None:
            with sb_lock:
                try:
                    games = scoreboard.refresh(scanned.get("Roms", []),
                                               cfg.scoreboard_entries, cfg.scoreboard_order)
                except Exception:  # noqa: BLE001 - never break the menu over scores
                    log.exception("scoreboard refresh failed")
                    return
                sb_state["games"] = games
                sb_state["by_key"] = {g.item_id: g for g in games}
                sb_state["band"] = sb_view.band_lines(games)
                sb_state["version"] += 1
                sb_state["rolls"] = {}
            log.info("scoreboard: %d game(s) with scores", len(games))
        if background:
            threading.Thread(target=work, name="scoreboard", daemon=True).start()
        else:
            work()

    # Top scores in the game-details panel. Matching a game to its recipe can read
    # the ROM (checksums), so it happens on a worker thread; the panel shows the
    # block from the next frame on.
    match_q: "queue.Queue" = queue.Queue()
    match_pending: set = set()

    def match_worker() -> None:
        while True:
            item = match_q.get()
            with sb_lock:
                scoreboard.recipe_for(item)
            match_pending.discard(item.id)

    threading.Thread(target=match_worker, name="score-match", daemon=True).start()

    def panel_scores(item) -> list[tuple[str, str]]:
        n = cfg.scoreboard_details
        if (n <= 0 or item.kind != ContentKind.ROM
                or item.console not in sb_view.RECIPE_CONSOLES):
            return []
        if item.console == "vpx" and not scoresmod.vpreg_path(item).is_file():
            return []                       # table never played: nothing saved yet
        r = scoreboard.cached_recipe(item)
        if r is scoresmod.Scoreboard._UNKNOWN:
            if item.id not in match_pending:
                match_pending.add(item.id)
                match_q.put(item)
            return []
        if r is None:
            return sb_view.panel_lines("no_recipe")
        key = scoreboard.group_key(item, r)
        if key in score_book.hidden or item.id in score_book.hidden:
            return []
        return sb_view.panel_lines("scores", sb_state["by_key"].get(key), n)

    def score_roll(width: int, heading: str = "★  HIGH SCORES  ★"):
        """Cached CreditRoll for the current board, width and theme."""
        key = (sb_state["version"], width, active_theme["key"], heading)
        roll = sb_state["rolls"].get(key)
        if roll is None:
            roll = sb_view.CreditRoll(sb_state["games"], fonts, width, heading)
            sb_state["rolls"] = {key: roll}
        return roll

    def set_scoreboard_tab(on: bool) -> None:
        names = [sec.name for sec in model.sections]
        if on and "Scoreboard" not in names:
            model.sections.insert(0, model._build_section("Scoreboard", []))
            model.section_idx += 1
        elif not on and "Scoreboard" in names:
            i = names.index("Scoreboard")
            current = model.section_idx
            del model.sections[i]
            if current == i:
                model.section_idx = 0
                model._reset_section()
            elif current > i:
                model.section_idx -= 1

    def snd_set(key: str, value) -> None:
        ev = key[len("sound_"):]
        if key.startswith("sound_") and ev in soundsmod.EVENTS:
            if value:
                cfg.sound_overrides[ev] = value
            else:
                cfg.sound_overrides.pop(ev, None)
        else:
            setattr(cfg, key, value)
        try:
            cfgmod.set_ui_value(cfg.config_path, key, value)
        except OSError as exc:
            log.warning("could not save %s: %s", key, exc)

    def sb_get(key: str):
        return getattr(cfg, key)

    def sb_set(key: str, value) -> None:
        setattr(cfg, key, value)
        if key == "scoreboard":
            set_scoreboard_tab(value in ("tab", "both"))
        if key in ("scoreboard_entries", "scoreboard_order"):
            refresh_scores()
        try:
            cfgmod.set_ui_value(cfg.config_path, key, value)
        except OSError as exc:
            log.warning("could not save %s: %s", key, exc)

    # Attract demos' default dwell time lives in config/attract_demos.toml
    # (not arcadia.toml's [ui] block), so it gets its own small get/set pair.
    def demo_seconds_get() -> int:
        return demo_cfg.default_seconds

    def demo_seconds_set(seconds: int) -> None:
        demo_cfg.default_seconds = seconds
        try:
            set_default_seconds(cfg.attract_demos_path, seconds)
        except OSError as exc:
            log.warning("could not save attract demo seconds: %s", exc)

    # Which deck profile is active is wired up once at startup (deck,
    # deck_screen, the joystick watcher and exit_watch all point at that one
    # loaded `deck` object), so switching it here can't take effect live — it
    # writes the files and asks for a restart. Choices: the control presets in
    # config/presets/controls/ ("preset:<name>": copies the deck's full mapping,
    # calibration included) and the generic built-in profiles ("joystick",
    # "none": their uncalibrated defaults). `deck_profile_box` tracks what was
    # picked this session, so the F4 row doesn't look stuck on the boot choice.
    _cur_preset = control_presets.current_preset(config_dir)
    deck_profile_box = {"key": f"preset:{_cur_preset}" if _cur_preset
                        else f"custom:{deck.name}"}

    def deck_profile_choices() -> list[tuple[str, str]]:
        out = [(f"preset:{p.name}", p.label)
               for p in control_presets.list_presets(config_dir)]
        return out + [("joystick", "Joystick (calibrate in F3)"), ("none", "None")]

    def deck_profile_get() -> str:
        return deck_profile_box["key"]

    def deck_profile_set(key: str) -> None:
        label = dict(deck_profile_choices()).get(key, key)
        try:
            if key.startswith("preset:"):
                control_presets.apply_preset(config_dir, key[len("preset:"):])
            else:
                control_presets.backup(Path(cfg.deck_path))
                save_deck(builtin_profiles()[key], cfg.deck_path)
        except (control_presets.PresetError, KeyError, OSError) as exc:
            log.warning("deck profile %s not applied: %s", key, exc)
            set_toast(f"deck profile not changed: {exc}")
            return
        deck_profile_box["key"] = key
        set_toast(f"deck profile: {label} (saved) — restart Arcadia to apply")

    refresh_scores()                        # reads saves while the boot screen plays

    # Live balance via subscription.
    balance_box = {"value": client.balance()}
    coin_box = {"n": 0}                     # balance went up -> coin sound (main loop)

    def on_balance(b) -> None:
        try:
            if b > balance_box["value"]:
                coin_box["n"] += 1
        except TypeError:
            pass
        balance_box["value"] = b

    stop_evt = threading.Event()
    client.subscribe(on_balance, stop_evt)

    pygame.mixer.pre_init(44100, -16, 2, 512)
    pygame.init()
    # Menu sounds (F4 -> Sounds); silent if there is no audio device.
    sfx = SoundPlayer(soundsmod.Library.load(cfg.sounds_dir), cfg, pygame.mixer)
    # Window mode: borderless-fullscreen by default (Chrome-F11 style), toggled
    # live with F11. `fs_mode` is the fullscreen variant F11 flips back to.
    win_mode = winmod.resolve_mode(cfg.fullscreen_mode, windowed=args.windowed,
                                   cli_mode=args.fullscreen_mode)
    fs_mode = args.fullscreen_mode if args.fullscreen_mode in ("borderless", "exclusive") \
        else (cfg.fullscreen_mode if cfg.fullscreen_mode in ("borderless", "exclusive")
              else "borderless")
    disp_idx = args.display if args.display is not None else cfg.display_index
    cfg.display_index = disp_idx  # let the --display override reach _try_launch's raise
    # Keep the RetroArch video overlay in sync so ROMs open borderless-fullscreen
    # on the same monitor (RetroArch's monitor_index is 1-based; 0 = auto), and
    # disable any global hotkey whose key a deck button also emits (e.g. P2 Down
    # == "f" == toggle-fullscreen) so normal play can't trigger it.
    deck_keys = [pygame_to_retroarch(c.key) for c in deck.controls if c.key]
    disable = hotkeys_to_disable(deck_keys, default_retroarch_cfg_path())
    try:
        emumod.write_video_overlay(emu.defaults.video_appendconfig,
                                   monitor_index=disp_idx + 1,
                                   disable_hotkeys=disable)
    except OSError:
        pass
    screen = winmod.apply(pygame, win_mode, cfg.window_size, disp_idx)
    pygame.display.set_caption(cfg.title)
    clock = pygame.time.Clock()
    font = pygame.font.SysFont("dejavusansmono", 26)
    big = pygame.font.SysFont("dejavusansmono", 44, bold=True)
    small = pygame.font.SysFont("dejavusansmono", 20)

    images = ImageCache()

    # Interface theme: built-ins + config/themes.toml; applied before anything draws.
    all_themes = themesmod.all_themes(themesmod.load_custom(config_dir / "themes.toml"))
    if cfg.theme not in all_themes:
        log.warning("unknown theme %r — using Arcadia Classic", cfg.theme)
        cfg.theme = themesmod.DEFAULT_THEME
    active_theme = {"key": cfg.theme}

    def show_theme(key: str, why: str) -> None:
        """Put a theme on screen (does not change the saved [ui] theme)."""
        t = themesmod.resolve(key, all_themes)
        themesmod.apply_theme(t)
        active_theme["key"] = t.key
        log.info("interface theme: %s (%s)", t.name, why)

    show_theme(cfg.theme, "from [ui] theme")
    artwork_screen = ArtworkScreen(cfg, model, images)
    toast = {"text": "", "until": 0}

    def set_toast(text: str) -> None:
        toast["text"] = text
        toast["until"] = pygame.time.get_ticks() + 3500

    fonts = {"small": small, "font": font, "big": big}

    # A "joystick"-kind deck (a true HID joystick/gamepad, e.g. a DragonRise-style
    # encoder board) can't just type into whichever window has focus like the
    # X-Arcade's keyboard HID does, so it needs its own long-lived reader —
    # started once here (not per game launch, unlike the keyboard combo
    # watcher below) since menu navigation needs it whenever this window has
    # focus. Two boards of the same model are indistinguishable except by
    # physical USB port, so P1/P2 are resolved from the pinned `joy_pins`.
    joy_watcher: JoystickDeckWatcher | None = None
    key_bridge: KeyBridge | None = None
    if deck.kind == "joystick":
        p1_dev = joydev.resolve_device(deck.joy_pins.get("p1", ""))
        p2_dev = joydev.resolve_device(deck.joy_pins.get("p2", ""))
        # Lets a control on ANY pinned board inject a real keystroke (see
        # hw/key_bridge.py) — the only way for two independent joysticks to
        # OR into one player's RetroArch action (e.g. pinball flippers).
        # Its key set is fixed at creation: every key any layout may bridge
        # (RetroArch flipper keys, Visual Pinball's keys).
        key_bridge = KeyBridge(layoutmod.bridge_key_names(
            layoutmod.load_layouts(config_dir / "control_layouts.toml")[1]))
        (log.info if key_bridge.available else log.warning)(
            "joystick key bridge: %s", "ready" if key_bridge.available else
            "OFF — no 'evdev' package or /dev/uinput access (see install.sh)")
        joy_watcher = JoystickDeckWatcher(
            deck, {"p1": p1_dev, "p2": p2_dev}, pygame,
            on_identify=lambda player, source, code:
                deck_screen.handle_joy_identify(player, source, code),
            key_bridge=key_bridge)
        ok = joy_watcher.start()
        (log.info if ok else log.warning)(
            "joystick deck %r: %s", deck.name,
            "ready" if ok else "OFF — no pinned/connected device or no 'evdev' package")

    def exit_watch(on_arm, on_cancel, on_fire):
        """Deck exit-combo watcher for one game, or None (off / no keys)."""
        if joy_watcher is not None:
            if not deck.exit_enabled or not deck.exit_keys():
                return None
            return _JoyComboAdapter(joy_watcher, on_arm, on_cancel, on_fire)
        if not deck.exit_enabled or not deck.exit_keys():
            return None
        return exitmod.DeckExitWatcher(deck.exit_keys(), deck.exit_hold,
                                       on_arm, on_cancel, on_fire)

    if deck.exit_enabled and deck.exit_keys() and joy_watcher is None:
        ok, why = exitmod.availability()
        (log.info if ok else log.warning)(
            "deck exit combo (hold %s for %.1fs): %s", deck.exit_label(),
            deck.exit_hold, "ready — " + why if ok else "OFF — " + why)

    def run_game(item) -> LaunchResult:
        try:
            entry = load_entry(item)
        except GameError as exc:
            return LaunchResult(False, str(exc))
        ctx = GameContext(game_id=item.id, client=client, fmt=cfg.credits,
                          controls=controls, screen=screen, pygame=pygame,
                          clock=clock, fonts=fonts)
        # Mini-games run inside Arcadia: the exit combo just posts a QUIT event,
        # which games treat as "leave".
        watcher = exit_watch(None, None,
                             lambda: pygame.event.post(pygame.event.Event(pygame.QUIT)))
        started = watcher is not None and watcher.start()
        try:
            entry(ctx)
        except Exception as exc:  # noqa: BLE001 - keep a game crash from killing the UI
            log.exception("game crashed")
            return LaunchResult(False, f"game error: {exc}")
        finally:
            if started:
                watcher.stop()
        return LaunchResult(True, f"thanks for playing {item.title}")

    # Per-game control layouts (pinball flippers on the deck's side buttons).
    ra_cfg = savemod.read_retroarch_cfg(default_retroarch_cfg_path())
    remap_dir = ra_cfg.get("input_remapping_directory", "")
    if not remap_dir or remap_dir == "default":
        remap_dir = str(default_retroarch_cfg_path().parent / "config" / "remaps")
    layouts_on, layout_defs = layoutmod.load_layouts(config_dir / "control_layouts.toml")
    # Visual Pinball buttons: editable on the F3 deck screen (saved separately).
    vpx_buttons = layoutmod.VpxButtons.attach(config_dir / "vpinball_buttons.toml",
                                              layout_defs)
    deck_screen.set_vpx_buttons(vpx_buttons)
    layout_mgr = layoutmod.LayoutManager(
        layout_defs, layouts_on, layoutmod.GameLayouts.load(config_dir / "game_layouts.toml"),
        layoutmod.Path(remap_dir), save_mgr.store.core_name,
        config_dir / ".arcadia-remaps.json", core_id=emu.core_for)

    def layout_hook(item):
        return layout_mgr.prepare(item, categories.category_of(item.id), deck)

    rom_launcher = RomLauncher(emu, saves=save_mgr, exit_watch=exit_watch,
                               session_overlay=config_dir / "retroarch-session.cfg",
                               layout_hook=layout_hook,
                               demo_overlay=config_dir / "retroarch-demo.cfg",
                               demo_scratch_dir=config_dir / ".arcadia-demo-scratch",
                               bridge_set=(joy_watcher.set_bridge if joy_watcher else None),
                               bridge_clear=(joy_watcher.clear_bridge if joy_watcher else None))
    launchers = [WebLauncher(cfg.browser_cmd), rom_launcher,
                 GameLauncher(run_game)]

    chooser = SaveChooser()
    initials = InitialsEntry()

    def on_demo_change() -> None:
        # Keeps F4's "ATTRACT DEMOS" rows in sync with F5 add/remove, with no
        # restart needed (unlike a hand-edit of the file itself).
        config_screen.demo_games_count = len(demo_cfg.games)

    game_options = GameOptionsScreen(save_mgr, favorites, categories,
                                     on_library_change=refresh_library,
                                     images=images, layouts=layout_mgr,
                                     scoreboard=scoreboard,
                                     on_scores_change=refresh_scores,
                                     demo_cfg=demo_cfg,
                                     demo_path=cfg.attract_demos_path,
                                     on_demo_change=on_demo_change)
    consoles = [(g.key, g.name) for g in model.console_groups()]

    def set_vpx_renderer(renderer: str) -> None:
        cfg.vpinball_renderer = renderer
        emu.placeholders["vpinball"] = str(vpxmod.program_path(cfg.root, renderer))
        try:
            cfgmod.set_ui_value(cfg.config_path, "vpinball_renderer", renderer)
        except OSError as exc:
            log.warning("could not save vpinball_renderer: %s", exc)

    def vpx_renderer_installed(renderer: str) -> bool:
        return vpxmod.program_path(cfg.root, renderer).is_file()

    def set_boot_style(choice: str) -> None:
        cfg.boot_style = choice
        try:
            cfgmod.set_ui_value(cfg.config_path, "boot_style", choice)
        except OSError as exc:
            log.warning("could not save boot_style: %s", exc)

    def set_theme(key: str) -> None:
        cfg.theme = key
        show_theme(key, "chosen in F4 Config")
        try:
            cfgmod.set_ui_value(cfg.config_path, "theme", key)
        except OSError as exc:
            log.warning("could not save theme: %s", exc)

    def set_link(mode: str) -> None:
        cfg.theme_link = mode
        log.info("theme link: %s", mode)
        try:
            cfgmod.set_ui_value(cfg.config_path, "theme_link", mode)
        except OSError as exc:
            log.warning("could not save theme_link: %s", exc)

    def set_boot_loop(on: bool) -> None:
        cfg.boot_loop = on
        try:
            cfgmod.set_ui_value(cfg.config_path, "boot_loop", on)
        except OSError as exc:
            log.warning("could not save boot_loop: %s", exc)

    def set_idle_minutes(minutes: int) -> None:
        cfg.idle_boot_minutes = minutes
        log.info("idle return to boot screen: %s", f"{minutes} min" if minutes else "off")
        try:
            cfgmod.set_ui_value(cfg.config_path, "idle_boot_minutes", minutes)
        except OSError as exc:
            log.warning("could not save idle_boot_minutes: %s", exc)

    # CPU / GPU / SSD readout (read on a background thread; paused during games).
    temp_mon = TempMonitor(interval=5.0)
    if cfg.temps_position != "off":
        temp_mon.start()

    def set_temps_position(pos: str) -> None:
        cfg.temps_position = pos
        if pos != "off":
            temp_mon.start()
            temp_mon.poll_once()            # show the readout right away
        try:
            cfgmod.set_ui_value(cfg.config_path, "temps_position", pos)
        except OSError as exc:
            log.warning("could not save temps_position: %s", exc)

    def set_temps_units(units: str) -> None:
        cfg.temps_units = units
        try:
            cfgmod.set_ui_value(cfg.config_path, "temps_units", units)
        except OSError as exc:
            log.warning("could not save temps_units: %s", exc)

    config_screen = ConfigScreen(save_mgr, categories, consoles,
                                 items_provider=lambda: [*scanned.get("Roms", []),
                                                         *scanned.get("Games", [])],
                                 boot_get=lambda: cfg.boot_style,
                                 boot_set=set_boot_style,
                                 loop_get=lambda: cfg.boot_loop,
                                 loop_set=set_boot_loop,
                                 themes=all_themes,
                                 theme_get=lambda: cfg.theme,
                                 theme_set=set_theme,
                                 link_get=lambda: cfg.theme_link,
                                 link_set=set_link,
                                 active_theme_get=lambda: active_theme["key"],
                                 idle_get=lambda: cfg.idle_boot_minutes,
                                 idle_set=set_idle_minutes,
                                 temps_get=lambda: cfg.temps_position,
                                 temps_set=set_temps_position,
                                 units_get=lambda: cfg.temps_units,
                                 units_set=set_temps_units,
                                 sb_get=sb_get, sb_set=sb_set,
                                 snd_get=lambda key: getattr(cfg, key), snd_set=snd_set,
                                 snd_library=lambda: sfx.library,
                                 snd_preview=sfx.preview,
                                 deck_profile_get=deck_profile_get,
                                 deck_profile_set=deck_profile_set,
                                 deck_profile_choices=deck_profile_choices,
                                 demo_games_count=len(demo_cfg.games),
                                 demo_seconds_get=demo_seconds_get,
                                 demo_seconds_set=demo_seconds_set,
                                 vpx_renderer_get=lambda: cfg.vpinball_renderer,
                                 vpx_renderer_set=set_vpx_renderer,
                                 vpx_renderer_installed=vpx_renderer_installed)

    def run_boot(choice: str, loop: bool = False, stop_after: float | None = None,
                 outcome: dict | None = None) -> bool:
        """Play the boot animation for a choice (replaying until a button when
        ``loop``); False if the window was closed."""
        if cfg.theme_link == "boot_follows_theme" and choice != "off":
            choice = themesmod.boot_for_theme(themesmod.resolve(cfg.theme, all_themes))
        style = resolve_style(choice)
        if style is None:
            return True
        nxt = (lambda: resolve_style("random")) if choice == "random" else None
        played = {"style": style}

        def on_style(s: str) -> None:
            played["style"] = s
            log.info("boot animation: %s", s)

        try:
            ok = play_boot(pygame, screen, style, title=cfg.title, loop=loop,
                           next_style=nxt, on_style=on_style, stop_after=stop_after,
                           outcome=outcome)
        except Exception:  # noqa: BLE001 - an animation must never block the cabinet
            log.exception("boot animation failed")
            return True
        if cfg.theme_link == "theme_follows_boot":
            t = themesmod.theme_for_boot(played["style"], all_themes,
                                         avoid=themesmod.read_last_theme())
            show_theme(t.key, f"following boot animation '{played['style']}'")
            themesmod.write_last_theme(t.key)
        return ok

    def _demo_any_key(on_fire):
        return exitmod.AnyKeyWatcher(on_fire)

    def play_attract_demos() -> str:
        """Rotate once through the configured attract-mode game demos: launch
        each so its own built-in demo plays, then auto-quit it (see
        RomLauncher.play_demo — no saves, scoreboard or credits are touched).

        Returns "key" (a button was pressed — back to the menu), "quit"
        (window closed) or "timeout" (the whole rotation finished)."""
        by_id = {it.id: it for it in scanned.get("Roms", [])}
        for game in demo_cfg.games:
            item = by_id.get(game.id)
            if item is None:
                log.warning("attract demo: unknown game id %r (check "
                           "config/attract_demos.toml)", game.id)
                continue
            temp_mon.pause()
            try:
                why = rom_launcher.play_demo(item, demo_cfg.seconds_for(game),
                                             any_key_factory=_demo_any_key)
            finally:
                temp_mon.resume()
            try:
                winmod.raise_to_front(pygame, getattr(cfg, "display_index", 0), win_mode)
                pygame.event.clear()
            except Exception:  # noqa: BLE001 - best-effort on headless/dev
                pass
            if why == "key":
                return "key"
            # "timeout" or "error" (skip this one): on to the next in rotation
        return "timeout"

    def run_attract(choice: str) -> bool:
        """The looping boot screen; with scoreboard_attract on (and scores to show)
        it alternates with a full-screen scoreboard, and with attract demos
        configured it also rotates through them, until a button is pressed.
        False if the window was closed."""
        while True:
            demos_on = cfg.attract_demos and bool(demo_cfg.games)
            if not cfg.scoreboard_attract and not demos_on:
                return run_boot(choice, loop=True)
            out: dict = {}
            if not run_boot(choice, loop=True, stop_after=cfg.attract_boot_seconds,
                            outcome=out):
                return False
            if out.get("why") != "timeout":
                return True                 # a button was pressed (or boot is off)
            if cfg.scoreboard_attract and sb_state["games"]:
                w, _h = screen.get_size()
                roll = score_roll(w - 2 * theme.MARGIN)
                why = sb_view.play_scoreboard(pygame, screen, roll, cfg.attract_scores_seconds,
                                              sb_view.SPEEDS.get(cfg.scoreboard_speed, 40.0))
                if why == "quit":
                    return False
                if why == "key":
                    return True
            if demos_on:
                why = play_attract_demos()
                if why == "quit":
                    return False
                if why == "key":
                    return True
            # otherwise: no scores and/or no demos ready — back to the boot screen

    _boot_ok = run_attract(cfg.boot_style) if cfg.boot_loop \
        else run_boot(cfg.boot_style, loop=False)

    idle = IdleTimer(lambda: cfg.idle_boot_minutes)
    # Input that counts as "someone is here" (resets the idle timer).
    activity_events = {pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION,
                       pygame.JOYBUTTONDOWN, pygame.JOYHATMOTION}

    def launch_now(item, resume=None) -> None:
        if item.kind == ContentKind.ROM:
            with sb_lock:
                try:
                    scoreboard.before_launch(item)   # VPX: the table's list before play
                except Exception:  # noqa: BLE001
                    log.exception("scoreboard: could not read the table's scores")
        temp_mon.pause()                    # no sensor polling while a game runs
        try:
            _try_launch(item, cfg, client, launchers, set_toast, pygame, win_mode,
                        resume=resume, sfx=sfx)
        finally:
            temp_mon.resume()
        idle.poke()                         # the idle clock restarts after a game
        repeater.reset()                    # the key-up happened inside the game
        info_provider.invalidate()          # play stats / saves just changed
        new = rom_launcher.last_save if item.kind == ContentKind.ROM else None
        if item.kind == ContentKind.ROM:
            with sb_lock:
                try:
                    scoreboard.record_quit(item, new)
                except Exception:  # noqa: BLE001
                    log.exception("scoreboard: could not record score")
            refresh_scores()                # also picks up MAME .hi changes
        if new is not None:
            images.invalidate(str(new.path) + ".png")
            if save_mgr.policy_for(item).initials:
                # 2-player game: player 2 is asked too when they scored and the
                # game has no name entry of its own.
                with sb_lock:
                    rec = scoreboard.recipe_for(item)
                    two = (rec is not None and rec.t_name is None
                           and score_book.has_record(new.path, 2))
                initials.open(new, player=1, two_players=two)

    def request_launch(item) -> None:
        """Play a game, first offering Continue / Start fresh or the save picker."""
        if item.kind == ContentKind.ROM:
            policy = save_mgr.policy_for(item)
            slots = save_mgr.slots_for(item) if policy.enabled else []
            if policy.mode == "single":
                slots = [s for s in slots if s.slot == 0]
            if slots:
                for sl in slots:
                    images.invalidate(str(sl.path) + ".png")
                chooser.open(item, policy.mode, slots)
                return
        launch_now(item)

    def toggle_favorite(item) -> None:
        now = favorites.toggle(item.id)
        favorites.save()
        sfx.play("favorite" if now else "back")
        refresh_library()
        set_toast(f"♥ {item.title} added to Favorites" if now
                  else f"{item.title} removed from Favorites")

    def operator_screen_open() -> bool:
        return any(s.active for s in (game_options, config_screen, controls_screen,
                                      deck_screen, artwork_screen))

    def idle_return_to_boot() -> bool:
        """Back to the looping boot screen; False if the window was closed."""
        log.info("no input for %d min — returning to the boot screen",
                 cfg.idle_boot_minutes)
        chooser.active = False              # an abandoned save prompt is dismissed
        initials.active = False             # (the save itself is kept, no initials)
        if model.searching:
            model.clear_search()
        ok = run_attract(cfg.boot_style if cfg.boot_style != "off" else "hacker")
        pygame.event.clear()                # the wake-up press doesn't act on the menu
        repeater.reset()
        idle.poke()
        return ok

    # Hold-to-scroll: holding Up/Down keeps moving through menus and options.
    repeater = KeyRepeater()
    focus_lost = {getattr(pygame, "WINDOWFOCUSLOST", -1)}
    identify_watch = {"obj": None, "slot": None}   # F3's device-assignment scan
    last_joy_pins = dict(deck.joy_pins)            # detects a live P1/P2 (re)assignment

    nav_sounds = {Action.UP: "up", Action.DOWN: "down", Action.LEFT: "left",
                  Action.RIGHT: "right", Action.SELECT: "select", Action.BACK: "back"}

    running = _boot_ok
    idle.poke()
    while running:
        if coin_box["n"]:
            coin_box["n"] = 0
            sfx.play("coin")
        for ev_attrs in repeater.due(pygame.time.get_ticks() / 1000):
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, ev_attrs))
        for event in pygame.event.get():
            if event.type in activity_events:
                idle.poke()
            if event.type == pygame.KEYUP:
                repeater.release(event.key)
            elif event.type in focus_lost:
                repeater.reset()
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                name = pygame.key.name(event.key)
                key_action = controls.action_for_key(name) or deck.action_for_key(name)
                if not getattr(event, "arcadia_repeat", False):
                    # Only Up/Down repeat, and never on the key-capture screens
                    # (Controls / Deck), where a held key would bind twice.
                    if (key_action in (Action.UP, Action.DOWN)
                            and not (controls_screen.active or deck_screen.active)):
                        repeater.press(event.key, pygame.time.get_ticks() / 1000,
                                       event.unicode, getattr(event, "scancode", 0))
                    else:
                        repeater.reset()    # any other press stops a running repeat
                elif controls_screen.active or deck_screen.active:
                    repeater.reset()
                    continue
                # Menu sounds for the player-facing screens (not F1-F3, not the
                # F-keys; search mode only sounds for moving / choosing / leaving).
                ev_sound = nav_sounds.get(key_action)
                if (ev_sound and not (controls_screen.active or artwork_screen.active
                                      or deck_screen.active)
                        and not (name[:1] == "f" and name[1:].isdigit())
                        and not (model.searching and ev_sound in ("left", "right")
                                 and not (chooser.active or initials.active
                                          or game_options.active
                                          or config_screen.active))):
                    sfx.play(ev_sound, repeat=getattr(event, "arcadia_repeat", False))
                # Save prompt / picker and initials: deck-drivable, players see these.
                if chooser.active:
                    done = chooser.handle(key_action)
                    if done and done[0] == "play":
                        launch_now(chooser.item, resume=done[1])
                    continue
                if initials.active:
                    done = initials.handle(key_action)
                    slot, player = initials.slot, initials.player
                    if done and done[0] == "done" and slot is not None:
                        if player == 1:             # the save's own initials = player 1
                            save_mgr.store.set_initials(slot, done[1])
                        with sb_lock:
                            if score_book.set_initials(slot.path, done[1], player=player):
                                score_book.save()
                        refresh_scores()
                        set_toast(f"saved as {done[1]}" if not initials.two_players
                                  else f"player {player}: {done[1]}")
                    if done and player == 1 and initials.two_players and slot is not None:
                        initials.open(slot, player=2, two_players=True)   # then player 2
                    continue
                # Operator screens (opened with F4 / F5 from a keyboard only).
                if game_options.active:
                    done = game_options.handle(key_action, name)
                    if done and done[0] == "closed" and game_options.return_to:
                        game_options.return_to.open(keep_position=True)
                    continue
                if config_screen.active:
                    done = config_screen.handle(key_action, name)
                    if done and done[0] == "preview_boot":
                        choice = done[1] if done[1] != "off" else "hacker"
                        if not run_boot(choice):
                            running = False
                        continue
                    if done and done[0] == "open_game":
                        config_screen.active = False
                        game_options.open(done[1], return_to=config_screen)
                    continue
                # The Controls screen captures all keys while it is open.
                if controls_screen.active:
                    controls_screen.handle_keydown(name)
                    continue
                if artwork_screen.active:
                    artwork_screen.handle_keydown(name)
                    continue
                if deck_screen.active:
                    deck_screen.handle_keydown(name)
                    continue
                if name == "f1":
                    controls_screen.open()
                    continue
                if name == "f2":
                    artwork_screen.open()
                    continue
                if name == "f3":
                    deck_screen.open()
                    continue
                if name == "f4":
                    sfx.rescan(cfg.sounds_dir)      # picks up newly added sound packs
                    config_screen.open()
                    continue
                if name == "f5":
                    cur = model.current_item if model.showing_items() else None
                    if cur is not None and cur.kind in (ContentKind.ROM, ContentKind.GAME):
                        game_options.open(cur)
                    else:
                        set_toast("F5: highlight a game first")
                    continue
                if name == "f11":
                    # Toggle fullscreen (borderless/exclusive) <-> windowed.
                    win_mode = "windowed" if win_mode != "windowed" else fs_mode
                    screen = winmod.apply(pygame, win_mode, cfg.window_size, disp_idx)
                    continue
                # Keyboard first, then the arcade deck's own keymap.
                action = key_action
                if action == Action.FAVORITE and not model.searching:
                    cur = model.current_item if model.showing_items() else None
                    if cur is not None and cur.kind in (ContentKind.ROM, ContentKind.GAME):
                        toggle_favorite(cur)
                    continue
                ch = event.unicode
                if model.searching:
                    # Type-to-search: letters build the query; Esc cancels.
                    if action == Action.BACK:
                        model.clear_search()
                    elif event.key == pygame.K_BACKSPACE:
                        model.backspace()
                        sfx.play("type")
                    elif action == Action.SELECT:
                        selected = model.handle(Action.SELECT)
                        if selected is not None:
                            request_launch(selected)
                    elif action in (Action.UP, Action.DOWN):
                        model.handle(action)
                    elif ch and ch.isprintable() and not ch.isspace():
                        model.append_query(ch)
                        sfx.play("type")
                else:
                    if action == Action.QUIT:
                        running = False
                    elif action == Action.INSERT_COIN:
                        # Dev: insert a configured test coin (default = a quarter,
                        # 25 pulses). Set [general] test_coin_pulses to change it.
                        pulses = cfg.test_coin_pulses
                        try:
                            client.insert_coin(pulses)
                            units = cfg.coin_map.get(pulses)
                            if units is None:
                                set_toast(f"coin: {pulses} pulses not in coin map")
                            else:
                                set_toast(f"Coin inserted (+{cfg.credits.format(units)})")
                        except CreditDaemonError as exc:
                            set_toast(f"coin error: {exc}")
                    elif action == Action.SEARCH:
                        model.start_search()
                    elif action is not None:
                        selected = model.handle(action)
                        if selected is not None:
                            request_launch(selected)
                    elif ch and ch.isalnum():
                        # Letter/number jump to the first matching title.
                        model.jump_to_letter(ch)
            elif event.type == pygame.MOUSEMOTION and deck.uses_trackball:
                # Trackball scroll: step the menu once per ~45px of vertical travel.
                if not (controls_screen.active or artwork_screen.active
                        or deck_screen.active or model.searching):
                    trackball["accum"] += event.rel[1]
                    while trackball["accum"] >= 45:
                        trackball["accum"] -= 45
                        model.handle(Action.DOWN)
                    while trackball["accum"] <= -45:
                        trackball["accum"] += 45
                        model.handle(Action.UP)
            elif event.type == pygame.MOUSEBUTTONDOWN and deck.uses_trackball:
                # Trackball/left click selects on the main menu.
                if (event.button == 1 and not (controls_screen.active
                        or artwork_screen.active or deck_screen.active
                        or model.searching)):
                    selected = model.handle(Action.SELECT)
                    if selected is not None:
                        request_launch(selected)

        # F3 calibration capture: a single physical push can trip more than
        # one raw joystick signal (see DeckScreen.handle_joy_identify) — let
        # its short debounce window elapse every frame before it locks one in.
        deck_screen.tick()

        # F3's "assign this physical board to P1/P2" step: deck_screen.assigning
        # names the slot being assigned (or None); start/stop a one-shot scan of
        # every connected joystick device to match. Checked every frame (not just
        # on a keydown) since a successful assignment clears it from a background
        # thread callback.
        if deck_screen.assigning != identify_watch["slot"]:
            if identify_watch["obj"] is not None:
                identify_watch["obj"].stop()
                identify_watch["obj"] = None
            identify_watch["slot"] = deck_screen.assigning
            if deck_screen.assigning is not None:
                w = joydev.DeviceIdentifyWatcher(on_fire=deck_screen.handle_device_identify)
                if w.start():
                    identify_watch["obj"] = w
                else:
                    deck_screen.assigning = None
                    deck_screen.status = "no joystick device found to identify"

        # F3 assigning a device updates deck.joy_pins live, but joy_watcher was
        # only ever pointed at whatever was pinned/connected at startup (empty,
        # before any assignment) — without this it would never notice a new
        # P1/P2 device, so per-control calibration (and menu nav) would silently
        # never see a press no matter how long you wait.
        if joy_watcher is not None and deck.joy_pins != last_joy_pins:
            last_joy_pins = dict(deck.joy_pins)
            new_devices = {slot: joydev.resolve_device(phys)
                          for slot, phys in deck.joy_pins.items()}
            ok = joy_watcher.update_devices(new_devices)
            log.info("joystick deck devices updated: %s", "ready" if ok else "still OFF")

        # Apply any downloaded artwork to the live menu, even while closed.
        artwork_screen.apply_events()

        # Attract mode: idle on the menu -> back to the looping boot screen.
        if running and idle.expired():
            if operator_screen_open():
                idle.poke()                 # never while the operator is configuring
            elif not idle_return_to_boot():
                running = False
                continue

        if chooser.active:
            chooser.render(screen, fonts, images)
        elif initials.active:
            initials.render(screen, fonts)
        elif game_options.active:
            game_options.render(screen, fonts, images)
        elif config_screen.active:
            config_screen.render(screen, fonts, images)
        elif controls_screen.active:
            controls_screen.render(screen, fonts)
        elif deck_screen.active:
            deck_screen.render(screen, fonts)
        elif artwork_screen.active:
            artwork_screen.render(screen, fonts)
        else:
            sb_tab = model.current_section.name == "Scoreboard"
            if sb_tab and not sb_state["on"]:
                sb_state["t0"] = pygame.time.get_ticks()      # roll starts from the top
            sb_state["on"] = sb_tab
            sb_t = (pygame.time.get_ticks() - sb_state["t0"]) / 1000
            speed = sb_view.SPEEDS.get(cfg.scoreboard_speed, 40.0)
            _render(screen, font, big, small, cfg, model, balance_box["value"],
                    toast, images, info_provider.details, scores=panel_scores,
                    sb_draw=(lambda scr, rect: score_roll(rect[2]).draw(scr, rect, sb_t, speed))
                    if sb_tab else None,
                    band=sb_state["band"] if cfg.scoreboard in ("band", "both") else None)
        if cfg.temps_position != "off" and (
                game_options.active or config_screen.active
                or not (chooser.active or initials.active or controls_screen.active
                        or deck_screen.active or artwork_screen.active)):
            _draw_temps(screen, big, small, cfg, balance_box["value"], temp_mon.latest(),
                        footer=(config_screen.footer if config_screen.active else
                                game_options.footer if game_options.active else None),
                        band=bool(sb_state["band"]) and cfg.scoreboard in ("band", "both"))
        pygame.display.flip()
        clock.tick(60)

    stop_evt.set()
    if identify_watch["obj"] is not None:
        identify_watch["obj"].stop()
    if joy_watcher is not None:
        joy_watcher.stop()
    if key_bridge is not None:
        key_bridge.close()
    temp_mon.stop()
    if _acceptor is not None:
        _acceptor.stop()
    if _embedded is not None:
        _embedded.stop()
    pygame.quit()
    return 0


MENU_FOOTER = ("Enter: play  Esc: back  Space/P1-B3: ♥  /: search  A-Z: jump  "
               "F1 controls  F2 art  F3 deck  F4 config  F5 game  F11 full  Q quit")


def _draw_temps(screen, big, small, cfg, balance: int, readings, footer=None,
                band: bool = False) -> None:
    """The CPU/GPU/SSD readout. ``footer`` is the F4/F5 help line (None = the menu)."""
    segs = temps_view.segments(readings, cfg.temps_units)
    if not segs:
        return
    w, _h = screen.get_size()
    # Auto decides from the game menu's help line, so every screen agrees.
    pos = temps_view.resolve(cfg.temps_position, small.size(MENU_FOOTER)[0],
                             temps_view.width(small, segs), w)
    if band and pos == "top" and footer is None:
        pos = "credits"                     # the scoreboard band uses the top bar
    if footer is not None:                  # F4 / F5 screens: no credits box
        temps_view.draw(screen, small, segs, pos, footer_w=small.size(footer)[0])
        return
    bal_str = cfg.credits.format(balance)
    credits_w = max(small.size("CREDITS")[0], big.size(bal_str)[0])
    # Bottom of the credit digits (ascent: digits have no descenders), so option B
    # sits between the credits and the artwork panel.
    credits_bottom = 24 + small.get_height() + 2 + big.get_ascent()
    temps_view.draw(screen, small, segs, pos,
                    top_left_end=theme.MARGIN + big.size(cfg.title)[0],
                    top_right_start=w - theme.MARGIN - credits_w,
                    credits_bottom=credits_bottom,
                    footer_w=small.size(MENU_FOOTER)[0])


def _render(screen, font, big, small, cfg, model: MenuModel, balance: int,
            toast, images: ImageCache | None = None, details=None, sb_draw=None,
            band=None, scores=None) -> None:
    import pygame

    screen.fill(theme.BG)
    w, _h = screen.get_size()

    title = big.render(cfg.title, True, theme.ACCENT)
    screen.blit(title, (theme.MARGIN, 24))

    # Credits block (top-right): "CREDITS" label above the value.
    clabel = small.render("CREDITS", True, theme.ACCENT_DIM)
    screen.blit(clabel, (w - clabel.get_width() - theme.MARGIN, 24))
    bal_str = cfg.credits.format(balance)
    bal = big.render(bal_str, True, theme.COIN)
    screen.blit(bal, (w - bal.get_width() - theme.MARGIN,
                      24 + clabel.get_height() + 2))

    # Scoreboard band: one rolling line in the top bar, between title and credits.
    if band:
        left = theme.MARGIN + title.get_width() + 24
        right = w - theme.MARGIN - max(clabel.get_width(), bal.get_width()) - 24
        if right - left > 200:
            sb_view.draw_band(screen, small, band, (left, 24, right - left, 60),
                              pygame.time.get_ticks() / 1000)

    # Section tabs.
    x = theme.MARGIN
    for i, section in enumerate(model.sections):
        color = theme.SELECT if i == model.section_idx else theme.TEXT_DIM
        surf = font.render(f"[ {section.name} ]", True, color)
        screen.blit(surf, (x, 100))
        x += surf.get_width() + 24

    # Breadcrumb (e.g. "Roms / NES") and search bar.
    crumb = small.render(" / ".join(model.breadcrumb()), True, theme.ACCENT_DIM)
    screen.blit(crumb, (theme.MARGIN, 150))
    if model.searching:
        sb = font.render(f"Search: {model.query}_", True, theme.SELECT)
        screen.blit(sb, (theme.MARGIN, 174))

    # Scoreboard tab: the credit roll takes the whole list + artwork area.
    if sb_draw is not None:
        sb_draw(screen, (theme.MARGIN, 150, w - 2 * theme.MARGIN, _h - 150 - 90))
    # Right-hand artwork panel for the highlighted folder/item.
    elif images is not None:
        _render_art_panel(screen, big, small, cfg, model, images, details, scores)

    top = 210
    bottom_reserve = 90
    max_visible = max(1, (screen.get_height() - top - bottom_reserve) // theme.ITEM_H)

    if sb_draw is not None:
        pass                                # the scoreboard roll is already drawn
    elif model.browsing_groups():
        _render_folders(screen, font, small, model, top, max_visible)
    else:
        _render_items(screen, font, small, cfg, model, top, max_visible)

    footer = small.render(MENU_FOOTER, True, theme.TEXT_DIM)
    screen.blit(footer, (theme.MARGIN, screen.get_height() - 40))

    if toast["text"] and pygame.time.get_ticks() < toast["until"]:
        t = small.render(toast["text"], True, theme.ACCENT)
        screen.blit(t, (theme.MARGIN, screen.get_height() - 72))


def _truncate(font, text: str, max_w: int) -> str:
    if font.size(text)[0] <= max_w:
        return text
    ell = "…"
    while text and font.size(text + ell)[0] > max_w:
        text = text[:-1]
    return text + ell


def _wrap(font, text: str, max_w: int, max_lines: int) -> list[str]:
    """Greedy word-wrap to ``max_lines``; the last line gets an ellipsis if cut."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if font.size(trial)[0] <= max_w:
            cur = trial
            continue
        lines.append(cur)
        cur = w
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and " ".join(lines) != " ".join(words):
        lines[-1] = _truncate(font, lines[-1] + " …", max_w)
    return lines


def _wrap_segments(font, line: str, max_w: int) -> list[str]:
    """Split a 'a · b · c' line into rows at the separators; a lone piece that is
    still too wide is truncated."""
    rows, cur = [], ""
    for part in line.split(" · "):
        trial = f"{cur} · {part}" if cur else part
        if cur and font.size(trial)[0] > max_w:
            rows.append(cur)
            cur = part
        else:
            cur = trial
    if cur:
        rows.append(cur)
    return [_truncate(font, r, max_w) for r in rows]


def _render_art_panel(screen, big, small, cfg, model: MenuModel,
                      images: ImageCache, details=None, scores=None) -> None:
    """Draw the highlighted folder's logo, or the highlighted item's cover plus its
    details (year · publisher, players · category · rating, series, play stats,
    saves) and — for arcade games — a short description."""
    import pygame

    w, h = screen.get_size()
    panel_w = 400
    panel_x = w - panel_w - theme.MARGIN
    panel_y = 120          # sit just under the credit value (was 210)
    panel_h = h - panel_y - 90
    line_h = small.get_linesize()

    lines: list[str] = []
    desc_lines: list[str] = []
    score_rows: list[tuple[str, str]] = []
    if model.browsing_groups():
        group = model.current_group
        art = group.art if group else ""
        caption = group.name if group else ""
    else:
        item = model.current_item
        art = (item.metadata.get("boxart") if item else "") or ""
        caption = item.title if item else ""
        if item is not None and details is not None:
            try:
                lines, desc = details(item)
            except Exception:  # noqa: BLE001 - details are decoration, never fatal
                lines, desc = [], ""
            # Long detail lines wrap at their " · " separators (pieces stay whole).
            lines = [row for line in lines
                     for row in _wrap_segments(small, line, panel_w - 32)]
        if item is not None and scores is not None:
            try:
                score_rows = scores(item)
            except Exception:  # noqa: BLE001 - decoration, never fatal
                score_rows = []
        if item is not None and details is not None:
            if desc:
                room = max(0, (panel_h - 70 - 220 - (len(lines) + len(score_rows)
                                                     + (1 if score_rows else 0)) * line_h)
                           // line_h - 1)
                desc_lines = _wrap(small, desc, panel_w - 32, min(8, room))

    text_h = (len(lines) + len(desc_lines) + (1 if desc_lines else 0)
              + len(score_rows) + (1 if score_rows else 0)) * line_h
    text_h += 12 if text_h else 0
    art_h = max(160, panel_h - 70 - text_h)

    panel = pygame.Rect(panel_x, panel_y, panel_w, panel_h)
    pygame.draw.rect(screen, theme.PANEL, panel, border_radius=12)

    surf = images.get(art, (panel_w - 32, art_h - 32)) if art else None
    if surf is not None:
        rect = surf.get_rect(center=(panel_x + panel_w // 2,
                                     panel_y + art_h // 2))
        screen.blit(surf, rect)
    else:
        msg = small.render("no image", True, theme.TEXT_DIM)
        screen.blit(msg, msg.get_rect(center=(panel_x + panel_w // 2,
                                              panel_y + art_h // 2)))

    if caption:
        label = _truncate(big, caption, panel_w - 32)
        cap = big.render(label, True, theme.TEXT)
        screen.blit(cap, cap.get_rect(center=(panel_x + panel_w // 2,
                                              panel_y + art_h + 32)))

    y = panel_y + art_h + 70
    for line in lines:
        surf = small.render(line, True, theme.ACCENT)
        screen.blit(surf, surf.get_rect(midtop=(panel_x + panel_w // 2, y)))
        y += line_h
    if score_rows:
        y += line_h // 2
        # Score rows are one left-aligned block, centred (ranks line up).
        block_w = max((small.size(t)[0] for st, t in score_rows if st == "row"), default=0)
        block_x = panel_x + (panel_w - block_w) // 2
        for style, text in score_rows:
            colour = {"head": theme.COIN, "row": theme.TEXT}.get(style, theme.TEXT_DIM)
            surf = small.render(text, True, colour)
            if style == "row":
                screen.blit(surf, (block_x, y))
            else:
                screen.blit(surf, surf.get_rect(midtop=(panel_x + panel_w // 2, y)))
            y += line_h
        y += line_h // 2
    if desc_lines:
        y += line_h // 2
        for line in desc_lines:
            screen.blit(small.render(line, True, theme.TEXT_DIM), (panel_x + 16, y))
            y += line_h


def _scroll_hints(screen, small, start, end, total, cursor, top, max_visible) -> None:
    if start > 0:
        screen.blit(small.render("▲ more", True, theme.TEXT_DIM),
                    (theme.MARGIN, top - 26))
    if end < total:
        screen.blit(small.render("▼ more", True, theme.TEXT_DIM),
                    (theme.MARGIN, top + max_visible * theme.ITEM_H))
    # Position indicator sits over the list (left), clear of the raised art panel.
    pos = small.render(f"{cursor + 1}/{total}", True, theme.TEXT_DIM)
    screen.blit(pos, (theme.MARGIN + 150, top - 26))


def _render_folders(screen, font, small, model, top, max_visible) -> None:
    groups = model.current_section.groups
    if not groups:
        screen.blit(font.render("(no content found — drop files in this folder)",
                                True, theme.TEXT_DIM), (theme.MARGIN, top))
        return
    start, end = model.visible_range(max_visible)
    for row, i in enumerate(range(start, end)):
        g = groups[i]
        selected = (i == model.group_idx)
        color = theme.SELECT if selected else theme.TEXT
        prefix = ">" if selected else " "
        name = _truncate(font, g.name, 540)
        label = font.render(f"{prefix} \U0001f4c1 {name}", True, color)
        screen.blit(label, (theme.MARGIN, top + row * theme.ITEM_H))
        cnt = small.render(f"{len(g.items)} games", True, theme.TEXT_DIM)
        screen.blit(cnt, (640, top + row * theme.ITEM_H + 4))
    _scroll_hints(screen, small, start, end, len(groups), model.group_idx,
                  top, max_visible)


def _render_items(screen, font, small, cfg, model, top, max_visible) -> None:
    items = model.active_items
    if not items:
        if model.searching:
            msg = "(no matches — Esc to clear search)"
        elif model.current_section.name == "Favorites":
            msg = "(no favorites yet — highlight a game and press Space / P1-B3 to ♥ it)"
        else:
            msg = "(empty — drop files in this folder)"
        screen.blit(font.render(msg, True, theme.TEXT_DIM), (theme.MARGIN, top))
        return
    start, end = model.visible_range(max_visible)
    for row, i in enumerate(range(start, end)):
        item = items[i]
        selected = (i == model.item_idx)
        disabled = item.metadata.get("enabled", True) is False
        color = theme.TEXT_DIM if disabled else (theme.SELECT if selected else theme.TEXT)
        prefix = ">" if selected else " "
        if item.cost_policy == "wager":
            cost = "WAGER"
        elif item.cost <= 0:
            cost = "FREE"
        else:
            cost = cfg.credits.format(item.cost)
        suffix = "  (unavailable)" if disabled else ""
        heart = "♥ " if item.id in model.marks else ""
        title = _truncate(font, f"{heart}{item.title}{suffix}", 540)
        surf = font.render(f"{prefix} {title}", True, color)
        screen.blit(surf, (theme.MARGIN, top + row * theme.ITEM_H))
        if model.current_section.mixed:
            # Favorites / Categories mix consoles: show which one.
            badge = item.metadata.get("console_title") or (
                "Game" if item.kind == ContentKind.GAME else item.console)
            cost = f"{badge}  ·  {cost}"
        cs = small.render(cost, True, theme.TEXT_DIM)
        screen.blit(cs, (640, top + row * theme.ITEM_H + 4))
    _scroll_hints(screen, small, start, end, len(items), model.item_idx,
                  top, max_visible)


if __name__ == "__main__":
    raise SystemExit(main())
