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
from pathlib import Path

from ..common.emulators import EmulatorConfig, UnknownConsole
from ..common.models import ContentItem, ContentKind
from .base import LaunchResult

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


class RomLauncher:
    def __init__(self, emulators: EmulatorConfig, runner=subprocess.run,
                 saves=None, clock=time.time, exit_watch=None,
                 session_overlay=None, popen=subprocess.Popen, layout_hook=None,
                 quit_grace: float = 6.0, quit_gap: float = 0.4):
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
        # layout_hook(item) -> (overlay lines, OSD message or None): per-game
        # control layout (e.g. pinball flippers on the side buttons).
        self.layout_hook = layout_hook
        self.osd_message = None
        self.osd_delay = 3.0
        self._popen = popen
        self.quit_grace = quit_grace
        self.quit_gap = quit_gap
        self.exited_by_combo = False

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
            try:
                proc.stdin.close()
            except (OSError, ValueError, AttributeError):
                pass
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
        layout_lines, self.osd_message = [], None
        if use_session and self.layout_hook is not None:
            try:
                layout_lines, self.osd_message = self.layout_hook(item)
            except Exception:  # noqa: BLE001 - a layout must never block a launch
                log.exception("control layout failed — launching with standard controls")
                layout_lines, self.osd_message = [], None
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

        log.info("launching %s: %s", item.title, cmd)
        started = self._clock()
        self.exited_by_combo = False
        try:
            proc = self._run_with_combo(cmd) if use_combo else self._runner(cmd)
        except FileNotFoundError:
            return LaunchResult(
                False,
                f"emulator not installed: {cmd[0]!r} (install it or fix "
                f"config/emulators.toml)",
            )
        except Exception as exc:  # noqa: BLE001
            return LaunchResult(False, f"launch failed: {exc}")

        if self.saves is not None and overlays:
            try:
                self.last_save = self.saves.finish(item, resume, started, self._clock())
                if self.last_save is not None:
                    log.info("saved %s -> slot %s", item.title, self.last_save.slot)
            except OSError as exc:
                log.warning("could not file save for %s: %s", item.title, exc)

        rc = getattr(proc, "returncode", 0)
        if rc not in (0, None):
            return LaunchResult(False, f"emulator exited with code {rc}")
        return LaunchResult(True, f"launched {spec.title}: {item.title}")
