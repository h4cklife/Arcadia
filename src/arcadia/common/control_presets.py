"""Control presets: ready-made control mappings for a type of arcade deck.

A preset is a folder under ``config/presets/controls/<name>/`` holding the files
that make up a deck's control mapping:

  * ``deck.toml``             the deck profile, calibration and P1/P2 pins (F3)
  * ``retroarch-input.cfg``   the RetroArch buttons generated from it
  * ``vpinball_buttons.toml`` optional: Visual Pinball buttons chosen in F3
  * ``preset.toml``           ``label`` + ``description`` for the menu/installer

Applying a preset copies those files into ``config/`` (the current ones are kept
as ``*.bak``). A preset without ``vpinball_buttons.toml`` removes the current one
(backed up), so the shipped Visual Pinball defaults apply. The installer applies
one (``install.sh --controls <name>``) and so does F4 → Deck profile; Arcadia
must be restarted afterwards (the deck is wired up once at start-up).

``save`` goes the other way: it copies the current control files into a preset,
e.g. to refresh the shipped ``dragonrise`` preset before a release.

    python -m arcadia.common.control_presets list
    python -m arcadia.common.control_presets apply xarcade
    python -m arcadia.common.control_presets save dragonrise
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("arcadia.control_presets")

REQUIRED = ("deck.toml", "retroarch-input.cfg")
OPTIONAL = ("vpinball_buttons.toml",)
PRESETS_SUBDIR = Path("presets") / "controls"


class PresetError(Exception):
    """An unknown or incomplete preset."""


@dataclass
class Preset:
    name: str
    label: str
    description: str
    path: Path


def presets_dir(config_dir: str | Path) -> Path:
    return Path(config_dir) / PRESETS_SUBDIR


def _read_info(folder: Path) -> tuple[str, str]:
    try:
        with open(folder / "preset.toml", "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        raw = {}
    return str(raw.get("label", folder.name)), str(raw.get("description", ""))


def list_presets(config_dir: str | Path) -> list[Preset]:
    """Every complete preset (all REQUIRED files present), X-Arcade first."""
    root = presets_dir(config_dir)
    out = []
    if root.is_dir():
        for folder in sorted(p for p in root.iterdir() if p.is_dir()):
            if all((folder / f).is_file() for f in REQUIRED):
                label, desc = _read_info(folder)
                out.append(Preset(folder.name, label, desc, folder))
    out.sort(key=lambda p: (p.name != "xarcade", p.name))
    return out


def get_preset(config_dir: str | Path, name: str) -> Preset:
    for p in list_presets(config_dir):
        if p.name == name:
            return p
    known = ", ".join(p.name for p in list_presets(config_dir)) or "none"
    raise PresetError(f"unknown control preset {name!r} (available: {known})")


def backup(path: Path) -> Path | None:
    """Copy ``path`` to ``path.bak`` (replacing an older backup); None if missing."""
    if not path.is_file():
        return None
    bak = path.with_name(path.name + ".bak")
    shutil.copy2(path, bak)
    return bak


def apply_preset(config_dir: str | Path, name: str) -> list[str]:
    """Copy preset ``name``'s files into ``config_dir``; returns what was done."""
    config_dir = Path(config_dir)
    preset = get_preset(config_dir, name)
    done = []
    for fname in REQUIRED + OPTIONAL:
        src, dst = preset.path / fname, config_dir / fname
        if src.is_file():
            if dst.is_file() and dst.read_bytes() == src.read_bytes():
                continue
            if backup(dst):
                done.append(f"backed up {fname} -> {fname}.bak")
            shutil.copyfile(src, dst)
            done.append(f"installed {fname}")
        elif fname in OPTIONAL and dst.is_file():
            backup(dst)
            dst.unlink()
            done.append(f"removed {fname} (backed up as {fname}.bak; defaults apply)")
    log.info("control preset %s applied: %s", name, "; ".join(done) or "already current")
    return done


def current_preset(config_dir: str | Path) -> str | None:
    """The preset the current control files match exactly, or None (custom)."""
    config_dir = Path(config_dir)
    for p in list_presets(config_dir):
        same = True
        for fname in REQUIRED + OPTIONAL:
            src, dst = p.path / fname, config_dir / fname
            if src.is_file() != dst.is_file() or (
                    src.is_file() and src.read_bytes() != dst.read_bytes()):
                same = False
                break
        if same:
            return p.name
    return None


def save_preset(config_dir: str | Path, name: str, label: str = "",
                description: str = "") -> list[str]:
    """Copy the current control files into preset ``name`` (created if new; an
    existing ``preset.toml`` is kept). Returns the files written."""
    config_dir = Path(config_dir)
    folder = presets_dir(config_dir) / name
    missing = [f for f in REQUIRED if not (config_dir / f).is_file()]
    if missing:
        raise PresetError(f"cannot save preset: config/{missing[0]} is missing")
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for fname in REQUIRED + OPTIONAL:
        src, dst = config_dir / fname, folder / fname
        if src.is_file():
            shutil.copyfile(src, dst)
            written.append(fname)
        elif dst.is_file():
            dst.unlink()
    if not (folder / "preset.toml").is_file():
        (folder / "preset.toml").write_text(
            f'label = "{label or name}"\ndescription = "{description}"\n')
        written.append("preset.toml")
    return written


def main(argv: list[str] | None = None) -> int:
    from . import config as cfgmod

    ap = argparse.ArgumentParser(prog="python -m arcadia.common.control_presets",
                                 description="List, apply or save control presets.")
    ap.add_argument("command", choices=["list", "apply", "save", "current"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--config-dir", default=None,
                    help="config folder (default: config/ of the Arcadia folder you're in)")
    args = ap.parse_args(argv)
    if args.config_dir:
        config_dir = Path(args.config_dir)
    else:   # the Arcadia folder you're in, else the one this package belongs to
        root = cfgmod.find_root(Path.cwd())
        if not (root / "config" / "arcadia.toml").is_file():
            root = cfgmod.find_root()
        config_dir = root / "config"
    try:
        if args.command == "list":
            for p in list_presets(config_dir):
                print(f"{p.name:12} {p.label} — {p.description}")
        elif args.command == "current":
            print(current_preset(config_dir) or "custom")
        elif not args.name:
            ap.error(f"{args.command} needs a preset name")
        elif args.command == "apply":
            for line in apply_preset(config_dir, args.name) or ["already current"]:
                print(f"   {line}")
        else:
            for f in save_preset(config_dir, args.name):
                print(f"   saved {f}")
    except PresetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
