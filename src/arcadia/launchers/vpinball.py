"""Visual Pinball X: cabinet settings re-applied before every table launch.

VPX keeps its settings in an ini file (Arcadia passes ``-Ini config/vpinball.ini``)
and rewrites that file when it exits, so anything Arcadia needs is patched in
again each launch. Only the keys below are touched; every other setting (chosen
in VPX's own F12 menu, say) is kept as VPX wrote it.

* ``CacheMode = 0`` — VPX's texture cache froze tables at "Loading Textures"
  on the cabinet; the table's ``cache/`` folder is removed too.
* ``PlayfieldFullScreen = 1`` — borderless fullscreen.
* ``Device.SDLJoy_*.NoAutoLayout = 1`` — Arcadia drives VPX through its key
  bridge (hw/key_bridge.py), which tells the two joystick boards apart by USB
  port. VPX's own joystick auto-layout would add a second, port-order-dependent
  mapping on top (one press, two actions), so it is switched off for every
  joystick VPX has recorded. VPX's keyboard defaults are left alone: they are
  what the bridge types (see common/layouts.py VPX_ACTIONS).
"""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

log = logging.getLogger("arcadia.vpinball")

# Renderer builds (F4 "Visual Pinball renderer"): install folder + program.
# BGFX can draw the backglass on its own (second) screen; the OpenGL build can
# only draw it inside the playfield window.
RENDERERS: dict[str, tuple[str, str, str]] = {
    # key: (label, folder under Emulators/, program)
    "bgfx": ("BGFX", "vpinball-bgfx", "VPinballX_BGFX"),
    "gl": ("OpenGL", "vpinball-gl", "VPinballX_GL"),
}
DEFAULT_RENDERER = "bgfx"


def program_path(arcadia_root: str | Path, renderer: str) -> Path:
    """Where the VPX program for ``renderer`` is installed."""
    _, folder, program = RENDERERS.get(renderer, RENDERERS[DEFAULT_RENDERER])
    return Path(arcadia_root) / "Emulators" / folder / program


SETTINGS: dict[str, dict[str, str]] = {
    "Player": {"CacheMode": "0", "PlayfieldFullScreen": "1"},
}
_JOY_NO_AUTO = re.compile(r"^(Device\.SDLJoy_[^.=\s]+\.NoAutoLayout)\s*=.*$")


def patch_ini(text: str) -> str:
    """Return ``text`` with Arcadia's settings applied (missing sections/keys added)."""
    lines = text.splitlines()
    wanted = {sec: dict(keys) for sec, keys in SETTINGS.items()}
    out: list[str] = []
    section = ""

    def flush(sec: str) -> None:            # keys still missing at a section's end
        for k, v in wanted.pop(sec, {}).items():
            out.append(f"{k} = {v}")

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            flush(section)
            section = stripped[1:-1]
            out.append(line)
            continue
        if section in wanted and "=" in stripped and not stripped.startswith(";"):
            key = stripped.split("=", 1)[0].strip()
            if key in wanted[section]:
                out.append(f"{key} = {wanted[section].pop(key)}")
                continue
        m = _JOY_NO_AUTO.match(stripped) if section == "Input" else None
        if m:
            out.append(f"{m.group(1)} = 1")
            continue
        out.append(line)
    flush(section)
    for sec in list(wanted):                # sections not in the file at all
        out.append(f"[{sec}]")
        flush(sec)
    return "\n".join(out) + "\n"


def prepare_vpx(ini_path: str | Path, table_path: str | Path) -> None:
    """Patch (or create) VPX's ini and clear the table's texture cache."""
    ini = Path(ini_path)
    try:
        text = ini.read_text(encoding="utf-8", errors="replace") if ini.is_file() else ""
    except OSError:
        text = ""
    ini.parent.mkdir(parents=True, exist_ok=True)
    ini.write_text(patch_ini(text), encoding="utf-8")
    cache = Path(table_path).parent / "cache"
    if cache.is_dir():
        shutil.rmtree(cache, ignore_errors=True)
        log.info("removed VPX texture cache %s", cache)


def ini_from_cmd(cmd: list[str]) -> str | None:
    """The ``-Ini <path>`` argument of a VPX command line, if any."""
    for i, part in enumerate(cmd[:-1]):
        if part.lower() == "-ini":
            return cmd[i + 1]
    return None
