"""Load and resolve emulator launch configuration (config/emulators.toml).

Platform-agnostic: libretro cores are discovered by searching a list of
candidate directories, so one config file works on a Pi 5 or an x86 laptop.
"""

from __future__ import annotations

import glob
import platform
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

def write_video_overlay(path: str | Path, monitor_index: int = 1,
                        windowed_fullscreen: bool = True,
                        disable_hotkeys=()) -> None:
    """Write the RetroArch video + hotkey overlay applied via --appendconfig.

    Forces fullscreen in *windowed* (borderless) mode on one monitor:
      * fits a single screen instead of spanning a multi-monitor desktop;
      * accepted by WSLg's Wayland (exclusive fullscreen is not), so it works on
        the dev box and the real cabinet alike.

    ``disable_hotkeys`` is a list of RetroArch hotkey settings to switch off
    (``= "nul"``) because a deck button emits the same key — the button keeps its
    player binding; only the global shortcut is removed.

    ``monitor_index`` is RetroArch's 1-based index (0 = auto/primary).
    """
    lines = [
        "# Arcadia RetroArch overlay (applied with --appendconfig).",
        "# Generated — borderless fullscreen fitted to one monitor. Edit the",
        "# monitor via [ui] display_index in config/arcadia.toml, then relaunch.",
        'video_fullscreen = "true"',
        f'video_windowed_fullscreen = "{"true" if windowed_fullscreen else "false"}"',
        f'video_monitor_index = "{int(monitor_index)}"',
    ]
    if disable_hotkeys:
        lines += [
            "",
            "# Global hotkeys disabled because an arcade-deck button sends the same",
            "# key (the button still works as a player control; only the shortcut",
            "# is off). Re-derived from the deck profile at every UI launch.",
        ]
        lines += [f'{setting} = "nul"' for setting in disable_hotkeys]
    Path(path).expanduser().write_text("\n".join(lines) + "\n")


class UnknownConsole(KeyError):
    """Raised when a ROM's console has no emulator configuration."""


def is_wsl() -> bool:
    """True when running under Windows Subsystem for Linux.

    The real cabinet (Pi 5 / x86 laptop) is never WSL, so this only affects the
    dev box: fullscreen emulation over WSLg Wayland is unreliable, so we run
    windowed there while keeping fullscreen everywhere else.
    """
    if "microsoft" in platform.uname().release.lower():
        return True
    try:
        with open("/proc/version", encoding="utf-8", errors="ignore") as fh:
            return "microsoft" in fh.read().lower()
    except OSError:
        return False


@dataclass
class EmuDefaults:
    retroarch: str = "retroarch"
    libretro_dirs: list[str] = field(default_factory=list)
    retroarch_args: list[str] = field(default_factory=list)
    appendconfig: str = ""        # RetroArch input overlay, applied if it exists
    video_appendconfig: str = ""  # RetroArch video overlay (fullscreen/monitor)


@dataclass
class ConsoleSpec:
    key: str
    title: str
    extensions: list[str]
    core: str = ""
    cmd: list[str] = field(default_factory=list)
    enabled: bool = True
    notes: str = ""
    # Per-extension cores for consoles that mix engines (PC: .wad -> prboom,
    # .wl1 -> ecwolf, .zip -> dosbox_pure). ``core`` is the fallback.
    cores: dict[str, str] = field(default_factory=dict)
    # Folder games: a subfolder of Roms/<console>/ is one game. Its launch file
    # is "<folder name>.<ext>" if present, else the first file matching these
    # patterns (case-insensitive globs, in order).
    folder_launch: list[str] = field(default_factory=list)

    @property
    def ext_set(self) -> set[str]:
        return {e.lower() for e in self.extensions} | set(self.cores)

    def core_for(self, target: str | None = None) -> str:
        """The core for one game file (per-extension override, else ``core``)."""
        if target:
            ext = Path(target).suffix.lower()
            if ext in self.cores:
                return self.cores[ext]
        return self.core


@dataclass
class EmulatorConfig:
    defaults: EmuDefaults
    consoles: dict[str, ConsoleSpec]
    # Runtime placeholders for standalone commands, set by the app (e.g.
    # {vpinball} -> the Visual Pinball build chosen in F4). Resolved per launch.
    placeholders: dict[str, str] = field(default_factory=dict)

    def _subst(self, part: str) -> str:
        for name, value in self.placeholders.items():
            part = part.replace("{" + name + "}", value)
        return part

    # -- lookups ----------------------------------------------------------
    def get(self, console: str) -> ConsoleSpec | None:
        return self.consoles.get(console)

    def extensions_for(self, console: str) -> set[str]:
        spec = self.get(console)
        return spec.ext_set if spec else set()

    # -- core discovery ---------------------------------------------------
    def core_for(self, console: str, target: str | None = None) -> str:
        """Core id for a console (and game file), or "" for cmd/unknown consoles."""
        spec = self.get(console)
        if spec is None or spec.cmd:
            return ""
        return spec.core_for(target)

    def resolve_core(self, spec: ConsoleSpec, core: str | None = None) -> str:
        """Return the path to a core's .so, searching the candidate dirs.

        Falls back to a best-guess path under the first dir if nothing is found,
        so the command is always well-formed (a real miss surfaces at runtime).
        """
        fname = f"{core or spec.core}_libretro.so"
        existing_dirs: list[Path] = []
        for raw in self.defaults.libretro_dirs:
            d = Path(raw).expanduser()
            if d.is_dir():
                existing_dirs.append(d)
            direct = d / fname
            if direct.is_file():
                return str(direct)
            # RetroPie nests cores one level deep (libretrocores/lr-*/core.so)
            nested = glob.glob(str(d / "*" / fname))
            if nested:
                return nested[0]
        # Not found: guess under a dir that actually exists on THIS machine
        # (so the path matches the running CPU architecture), else the first
        # configured dir.
        if existing_dirs:
            return str(existing_dirs[0] / fname)
        first = self.defaults.libretro_dirs[0] if self.defaults.libretro_dirs else "."
        return str(Path(first).expanduser() / fname)

    def core_available(self, spec: ConsoleSpec, target: str | None = None) -> bool:
        """Libretro: the core's .so exists. Standalone ``cmd``: its program exists
        (an absolute path, or a name found on PATH)."""
        if spec.cmd:
            prog = self._subst(spec.cmd[0])
            if "/" in prog:
                return Path(prog).expanduser().is_file()
            return shutil.which(prog) is not None
        return Path(self.resolve_core(spec, spec.core_for(target))).is_file()

    # -- command construction --------------------------------------------
    def build_command(self, console: str, rom_path: str,
                      extra_overlays=(), extra_args=()) -> list[str]:
        """``extra_overlays`` (e.g. the per-launch save overlay) are appended
        after the video/input overlays; ``extra_args`` (e.g. ``--entryslot N``)
        go before ``-L``. Both are ignored for non-RetroArch ``cmd`` consoles."""
        spec = self.get(console)
        if spec is None:
            raise UnknownConsole(console)
        if spec.cmd:
            # str.replace, not str.format: paths may contain braces.
            return [self._subst(part).replace("{rom}", rom_path) for part in spec.cmd]
        core = self.resolve_core(spec, spec.core_for(rom_path))
        cmd = [self.defaults.retroarch, *self.defaults.retroarch_args]
        # Apply any overlays that exist, video first then input, in one
        # --appendconfig. RetroArch delimits multiple files with '|' (NOT a
        # comma — a comma makes it one bogus filename and silently applies
        # nothing). The video overlay forces *windowed* (borderless) fullscreen on
        # a chosen monitor and disables deck-colliding hotkeys; it is accepted by
        # WSLg's Wayland, unlike exclusive fullscreen.
        overlays = []
        for ov in (self.defaults.video_appendconfig, self.defaults.appendconfig,
                   *extra_overlays):
            if ov and Path(ov).expanduser().is_file():
                overlays.append(str(Path(ov).expanduser()))
        if overlays:
            cmd += ["--appendconfig", "|".join(overlays)]
        cmd += [*extra_args, "-L", core, rom_path]
        return cmd


def load(path: str | Path) -> EmulatorConfig:
    cfg_dir = Path(path).resolve().parent
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    d = raw.get("defaults", {})
    # The input overlay path defaults next to this config; resolve it so the
    # launcher can test for its existence regardless of CWD.
    def _resolve(name: str) -> str:
        p = Path(name).expanduser()
        return str(p if p.is_absolute() else cfg_dir / p)

    defaults = EmuDefaults(
        retroarch=d.get("retroarch", "retroarch"),
        libretro_dirs=list(d.get("libretro_dirs", [])),
        retroarch_args=list(d.get("retroarch_args", [])),
        appendconfig=_resolve(d.get("appendconfig", "retroarch-input.cfg")),
        video_appendconfig=_resolve(d.get("video_appendconfig", "retroarch-video.cfg")),
    )
    consoles: dict[str, ConsoleSpec] = {}
    # Standalone commands may use {config} (this config folder) and {arcadia}
    # (the install folder above it), resolved here; {rom} is filled per launch.
    def _cmd_part(part) -> str:
        return (str(part).replace("{config}", str(cfg_dir))
                .replace("{arcadia}", str(cfg_dir.parent)))

    for key, c in raw.get("console", {}).items():
        consoles[key] = ConsoleSpec(
            key=key,
            title=c.get("title", key),
            extensions=list(c.get("extensions", [])),
            core=c.get("core", ""),
            cmd=[_cmd_part(part) for part in c.get("cmd", [])],
            enabled=bool(c.get("enabled", True)),
            notes=c.get("notes", ""),
            cores={(k if k.startswith(".") else "." + k).lower(): str(v)
                   for k, v in (c.get("cores") or {}).items()},
            folder_launch=[str(g) for g in c.get("folder_launch", [])],
        )
    return EmulatorConfig(defaults, consoles)
