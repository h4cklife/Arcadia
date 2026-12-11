"""ROM launcher — builds the emulator command and runs it as a subprocess.

The emulator takes over the screen while it runs; this call blocks until the
player quits the emulator, then returns control to the front-end.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from pathlib import Path

from ..common.emulators import EmulatorConfig, UnknownConsole
from ..common.models import ContentItem, ContentKind
from .base import LaunchResult
from .vpinball import ini_from_cmd, prepare_vpx

log = logging.getLogger("arcadia.rom")


def write_session_overlay(path, stdin: bool = True, extra=()) -> Path:
    """Per-launch RetroArch overlay (applied last, via --appendconfig).

    * ``config_save_on_exit`` / ``remap_save_on_exit`` = false: RetroArch must not
      write Arcadia's per-launch settings back into the user's retroarch.cfg or
      remap files when it quits (it did: stdin/auto-save values leaked).
    * ``stdin_cmd_enable`` opens the command channel used by the deck exit combo
      (QUIT / SHOW_MSG) — no network port.
    * ``extra``: per-game lines, e.g. a control layout's bindings.
    """
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Arcadia session overlay (per launch; written by Arcadia).",
             'config_save_on_exit = "false"',
             'remap_save_on_exit = "false"']
    if stdin:
        lines.append('stdin_cmd_enable = "true"')
    lines += list(extra)
    p.write_text("\n".join(lines) + "\n")
    return p


def write_demo_overlay(path, scratch_dir) -> Path:
    """Per-launch overlay for an attract-mode game demo (applied via
    --appendconfig): redirects RetroArch's save file / save state directories
    to a scratch folder so a demo can never touch the player's real save data,
    whether or not Arcadia's own save system is involved for this game.
    """
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(scratch_dir).expanduser()
    scratch.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Arcadia attract-demo overlay (per launch; written by Arcadia).",
        'config_save_on_exit = "false"',
        'remap_save_on_exit = "false"',
        f'savefile_directory = "{scratch}"',
        f'savestate_directory = "{scratch}"',
        'stdin_cmd_enable = "true"',
    ]
    p.write_text("\n".join(lines) + "\n")
    return p


class RomLauncher:
    def __init__(self, emulators: EmulatorConfig, runner=subprocess.run,
                 saves=None, clock=time.time, exit_watch=None,
                 session_overlay=None, popen=subprocess.Popen, layout_hook=None,
                 quit_grace: float = 6.0, quit_gap: float = 0.4,
                 demo_overlay=None, demo_scratch_dir=None,
                 bridge_set=None, bridge_clear=None):
        self.emulators = emulators
        self._runner = runner
        self.saves = saves            # SaveManager, or None = saves untouched
        self._clock = clock
        self.last_save = None         # SaveSlot written by the last launch, if any
        # Deck exit combo: exit_watch(on_arm, on_cancel, on_fire) -> watcher with
        # start()/stop(), or None. When it starts, RetroArch runs with a stdin
        # command channel (session overlay) and the combo sends QUIT, QUIT.
        self.exit_watch = exit_watch
        self.session_overlay = session_overlay
        # layout_hook(item) -> (overlay lines, OSD message or None, bridge map):
        # per-game control layout (e.g. pinball flippers on the side buttons).
        self.layout_hook = layout_hook
        # bridge_set(mapping)/bridge_clear(): activate/deactivate the joystick
        # deck's key-bridge (see hw/key_bridge.py) for this launch only.
        self.bridge_set = bridge_set or (lambda mapping: None)
        self.bridge_clear = bridge_clear or (lambda: None)
        self.osd_message = None
        self.osd_delay = 3.0
        self._popen = popen
        self.quit_grace = quit_grace
        self.quit_gap = quit_gap
        self.exited_by_combo = False
        # Attract-mode game demos (play_demo): a scratch save/state overlay so a
        # demo session can never write to the player's real save data.
        self.demo_overlay = demo_overlay
        self.demo_scratch_dir = demo_scratch_dir

    def can_handle(self, item: ContentItem) -> bool:
        return item.kind == ContentKind.ROM

    def _run_with_combo(self, cmd):
        """Run RetroArch with a stdin command channel while the deck watcher looks
        for the exit combo. Falls back to a plain run if the watcher can't start."""
        proc = self._popen(cmd, stdin=subprocess.PIPE, text=True)
        lock = threading.Lock()

        def send(line: str) -> None:
            with lock:
                try:
                    proc.stdin.write(line + "\n")
                    proc.stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    pass

        def on_fire() -> None:
            self.exited_by_combo = True
            send("SHOW_MSG Exiting...")
            send("QUIT")                       # = ESC, ESC (quit_press_twice)
            time.sleep(self.quit_gap)
            send("QUIT")
            try:
                proc.wait(timeout=self.quit_grace)
            except subprocess.TimeoutExpired:
                log.warning("RetroArch ignored QUIT — terminating it")
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()

        if self.osd_message:        # e.g. "Pinball controls: side buttons = flippers"
            msg = self.osd_message
            timer = threading.Timer(self.osd_delay, lambda: send(f"SHOW_MSG {msg}"))
            timer.daemon = True
            timer.start()
        watcher = self.exit_watch(lambda: send("SHOW_MSG Hold to exit..."),
                                  lambda: send("SHOW_MSG Exit cancelled"), on_fire)
        started = watcher is not None and watcher.start()
        try:
            proc.wait()
        finally:
            if started:
                watcher.stop()
            self.bridge_clear()
            try:
                proc.stdin.close()
            except (OSError, ValueError, AttributeError):
                pass
        return proc

    def _run_with_terminate(self, cmd):
        """Run a standalone program (e.g. Visual Pinball) under the deck exit
        combo: it has no command channel, so the combo terminates it (then
        kills it if it hangs). Falls back to a plain wait if the watcher can't
        start."""
        proc = self._popen(cmd)

        def on_fire() -> None:
            self.exited_by_combo = True
            proc.terminate()
            try:
                proc.wait(timeout=self.quit_grace)
            except subprocess.TimeoutExpired:
                log.warning("%s ignored terminate — killing it", cmd[0])
                proc.kill()

        watcher = self.exit_watch(lambda: None, lambda: None, on_fire)
        started = watcher is not None and watcher.start()
        try:
            proc.wait()
        finally:
            if started:
                watcher.stop()
        return proc

    def launch(self, item: ContentItem, resume=None) -> LaunchResult:
        """Run the ROM. ``resume`` is a SaveSlot to continue from (or None)."""
        self.last_save = None
        spec = self.emulators.get(item.console)
        if spec is None:
            return LaunchResult(False, f"no emulator configured for '{item.console}'")
        if not spec.enabled:
            note = f" ({spec.notes})" if spec.notes else ""
            return LaunchResult(False, f"{spec.title} is disabled{note}")
        if not Path(item.target).exists():
            return LaunchResult(False, f"ROM file not found: {item.target}")

        if spec.cmd and not self.emulators.core_available(spec, item.target):
            how = ""
            if item.console == "vpx":
                renderer = ("gl" if "VPinballX_GL" in self.emulators.build_command(
                    "vpx", item.target)[0] else "bgfx")
                how = (f" Run: python3 scripts/fetch_vpinball.py --renderer {renderer}"
                       " (or switch the renderer in F4).")
            return LaunchResult(False, f"{spec.title} is not installed "
                                       f"({spec.cmd[0]} not found).{how}")

        # For a libretro console, refuse up front if the core isn't installed —
        # launching RetroArch with a missing core crashes it (init_libretro_symbols).
        if not spec.cmd and not self.emulators.core_available(spec, item.target):
            core = spec.core_for(item.target)
            searched = self.emulators.resolve_core(spec, core)
            return LaunchResult(
                False,
                f"{spec.title} core '{core}' not installed (looked for "
                f"{searched}). Install a core — e.g. './install.sh --no-os', 'sudo apt "
                f"install libretro-{core}' or RetroArch > Online Updater > Core "
                f"Downloader — then retry.",
            )

        overlays, extra = [], []
        use_session = self.session_overlay is not None and not spec.cmd
        use_combo = use_session and self.exit_watch is not None
        # Visual Pinball: standalone, but driven by the deck through the key
        # bridge (control layout) and closed by the exit combo (terminate).
        is_vpx = item.console == "vpx" and bool(spec.cmd)
        layout_lines, self.osd_message, bridge = [], None, {}
        if (use_session or is_vpx) and self.layout_hook is not None:
            try:
                layout_lines, self.osd_message, bridge = self.layout_hook(item)
            except Exception:  # noqa: BLE001 - a layout must never block a launch
                log.exception("control layout failed — launching with standard controls")
                layout_lines, self.osd_message, bridge = [], None, {}
        self.bridge_set(bridge)        # overwrite any stale bridge from the last game
        if use_session:
            try:
                write_session_overlay(self.session_overlay, stdin=use_combo,
                                      extra=layout_lines)
            except OSError as exc:
                log.warning("session overlay not written: %s", exc)
                use_session = use_combo = False
        if self.saves is not None and not spec.cmd:
            try:
                overlay, extra = self.saves.prepare(item, resume)
                overlays = [str(overlay)]
            except OSError as exc:
                log.warning("save overlay not written: %s", exc)
        try:
            cmd = self.emulators.build_command(
                item.console, item.target,
                extra_overlays=[*overlays, *([str(self.session_overlay)] if use_session else [])],
                extra_args=extra)
        except UnknownConsole:
            return LaunchResult(False, f"no emulator configured for '{item.console}'")

        if is_vpx:
            ini = ini_from_cmd(cmd)
            if ini:
                try:
                    prepare_vpx(ini, item.target)
                except OSError as exc:
                    log.warning("VPX settings not prepared: %s", exc)

        log.info("launching %s: %s", item.title, cmd)
        started = self._clock()
        self.exited_by_combo = False
        try:
            if use_combo:
                proc = self._run_with_combo(cmd)
            elif is_vpx and self.exit_watch is not None:
                proc = self._run_with_terminate(cmd)
            else:
                proc = self._runner(cmd)
        except FileNotFoundError:
            return LaunchResult(
                False,
                f"emulator not installed: {cmd[0]!r} (install it or fix "
                f"config/emulators.toml)",
            )
        except Exception as exc:  # noqa: BLE001
            return LaunchResult(False, f"launch failed: {exc}")
        finally:
            if not use_combo:           # _run_with_combo clears it itself
                self.bridge_clear()

        if self.saves is not None and overlays:
            try:
                self.last_save = self.saves.finish(item, resume, started, self._clock())
                if self.last_save is not None:
                    log.info("saved %s -> slot %s", item.title, self.last_save.slot)
            except OSError as exc:
                log.warning("could not file save for %s: %s", item.title, exc)

        rc = getattr(proc, "returncode", 0)
        if rc not in (0, None) and not self.exited_by_combo:
            return LaunchResult(False, f"emulator exited with code {rc}")
        return LaunchResult(True, f"launched {spec.title}: {item.title}")

    # -- attract-mode game demos ------------------------------------------
    def play_demo(self, item: ContentItem, seconds: float, any_key_factory=None) -> str:
        """Launch ``item`` so its own built-in demo plays, for up to ``seconds``.

        Returns ``"timeout"``, ``"key"`` (``any_key_factory`` fired first) or
        ``"error"`` (not launchable, or it exited on its own). Never touches
        saves, the scoreboard or credits — entirely separate from
        :meth:`launch`. ``any_key_factory(on_fire) -> watcher-or-None``, same
        shape as a watcher with ``start()``/``stop()``.
        """
        if self.demo_overlay is None or self.demo_scratch_dir is None:
            return "error"
        spec = self.emulators.get(item.console)
        if spec is None or spec.cmd or not spec.enabled:
            log.info("attract demo skipped for %s: no RetroArch core console", item.title)
            return "error"
        if not Path(item.target).exists():
            log.warning("attract demo skipped for %s: ROM not found", item.title)
            return "error"
        if not self.emulators.core_available(spec, item.target):
            log.warning("attract demo skipped for %s: core not installed", item.title)
            return "error"
        try:
            write_demo_overlay(self.demo_overlay, self.demo_scratch_dir)
        except OSError as exc:
            log.warning("attract demo overlay not written: %s", exc)
            return "error"
        try:
            cmd = self.emulators.build_command(
                item.console, item.target, extra_overlays=[str(self.demo_overlay)])
        except UnknownConsole:
            return "error"
        log.info("attract demo: %s (%.0fs)", item.title, seconds)
        try:
            return self._run_demo(cmd, seconds, any_key_factory)
        except FileNotFoundError:
            log.warning("attract demo skipped for %s: emulator not installed", item.title)
            return "error"
        except Exception as exc:  # noqa: BLE001 - a demo must never crash the cabinet
            log.warning("attract demo failed for %s: %s", item.title, exc)
            return "error"

    def _run_demo(self, cmd, seconds: float, any_key_factory=None) -> str:
        """Run RetroArch for a demo: quits on a timer or (if available) the
        first key press, whichever comes first."""
        proc = self._popen(cmd, stdin=subprocess.PIPE, text=True)
        lock = threading.Lock()
        result: dict = {"why": None}

        def send(line: str) -> None:
            with lock:
                try:
                    proc.stdin.write(line + "\n")
                    proc.stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    pass

        def quit_now(why: str) -> None:
            if result["why"] is not None:
                return                      # already quitting
            result["why"] = why
            send("QUIT")
            time.sleep(self.quit_gap)
            send("QUIT")
            try:
                proc.wait(timeout=self.quit_grace)
            except subprocess.TimeoutExpired:
                log.warning("RetroArch ignored QUIT (demo) — terminating it")
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()

        timer = threading.Timer(seconds, lambda: quit_now("timeout"))
        timer.daemon = True
        timer.start()
        watcher = any_key_factory(lambda: quit_now("key")) if any_key_factory else None
        started = watcher is not None and watcher.start()
        try:
            proc.wait()
        finally:
            timer.cancel()
            if started:
                watcher.stop()
            try:
                proc.stdin.close()
            except (OSError, ValueError, AttributeError):
                pass
        return result["why"] or "error"
