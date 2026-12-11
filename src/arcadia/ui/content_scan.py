"""Discover launchable content from the Roms/, Games/ and weblinks config.

Pure functions returning ContentItem lists — no pygame, fully unit-testable.
"""

from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path

from ..common.config import Config
from ..common.emulators import EmulatorConfig
from ..common.models import ContentItem, ContentKind
from ..common.overrides import Overrides, load_overrides

# Image extensions checked for per-ROM box art (in the console dir or a
# media/ or boxart/ subfolder, matched by ROM file stem).
_ART_EXT = (".png", ".jpg", ".jpeg")
_ART_DIRS = ("media", "boxart", "images")

# Common ROM extensions by console. Unknown extensions are ignored so stray
# files (txt, box art, save states) don't appear as games.
KNOWN_ROM_EXT = {
    ".nes", ".fds",                       # NES
    ".smc", ".sfc",                       # SNES
    ".n64", ".z64", ".v64",               # N64
    ".md", ".gen", ".smd", ".bin",        # Genesis
    ".a26",                               # Atari 2600
    ".iso", ".cue", ".chd", ".pbp",       # PSX / PS2 disc images
    ".zip", ".7z",                        # archived ROMs
}


def _cost_for(cfg: Config, policy: str | None, cost: int | None) -> tuple[str, int]:
    policy = policy or cfg.default_policy
    if policy == "per_play":
        return policy, int(cost if cost is not None else cfg.default_cost)
    return policy, int(cost or 0)


def _find_boxart(console_dir: Path, stem: str) -> str:
    """Return a box-art image path for a ROM stem, or '' if none found."""
    candidates = [console_dir, *(console_dir / d for d in _ART_DIRS)]
    for base in candidates:
        if not base.is_dir():
            continue
        for ext in _ART_EXT:
            art = base / f"{stem}{ext}"
            if art.is_file():
                return str(art)
    return ""


# Picture names a Visual Pinball table download usually ships, best first.
_TABLE_ART_HINTS = ("wheel", "backglass", "promo", "playfield", "pinball")


def _find_table_art(folder: Path) -> str:
    """Box art for a folder game with no matching image (Visual Pinball tables):
    a picture inside the folder or one level down, preferring a wheel image,
    then backglass, promo, ... then any picture at the top level."""
    found: list[Path] = []
    for base in (folder, *(d for d in sorted(folder.iterdir()) if d.is_dir())):
        try:
            found += [p for p in sorted(base.iterdir())
                      if p.is_file() and p.suffix.lower() in _ART_EXT]
        except OSError:
            continue
    for hint in _TABLE_ART_HINTS:
        for p in found:
            if hint in p.stem.lower():
                return str(p)
    top = [p for p in found if p.parent == folder]
    return str(top[0]) if top else ""


def folder_launch_file(folder: Path, patterns: list[str], allowed: set[str]) -> Path | None:
    """The file a folder game launches with: ``<folder name>.<ext>`` (a unique
    name keeps its RetroArch saves apart from other folders' — e.g. shareware
    and full Wolfenstein both use VSWAP), else the first match of ``patterns``."""
    files = [p for p in sorted(folder.iterdir()) if p.is_file()]
    # one level down too (Quake's data must stay in "<folder>/id1/")
    nested = [p for d in sorted(folder.iterdir()) if d.is_dir() and d.name not in _ART_DIRS
              for p in sorted(d.iterdir()) if p.is_file()]
    for p in files + nested:
        if p.stem == folder.name and p.suffix.lower() in allowed:
            return p
    for pat in patterns:
        for p in files + nested:
            rel = p.relative_to(folder).as_posix().lower()
            name = rel if "/" in pat else p.name.lower()
            if p.parent != folder and "/" not in pat:
                continue                      # plain patterns match top-level files only
            if fnmatch.fnmatch(name, pat.lower()) and p.suffix.lower() in allowed:
                return p
    return None


def _console_art(cfg: Config, key: str, ov: Overrides) -> str:
    """Resolve a console's logo: override image first, then assets/consoles/<key>."""
    img = ov.console(key).get("image")
    if img:
        p = cfg.resolve(img)
        if p.is_file():
            return str(p)
    base = cfg.assets_dir / "consoles"
    for ext in _ART_EXT:
        cand = base / f"{key}{ext}"
        if cand.is_file():
            return str(cand)
    return ""


def _game_cover(pkg: Path, meta: dict) -> str:
    """Resolve a game's cover: game.toml ``image`` key, then cover/boxart/box.*."""
    img = meta.get("image")
    if isinstance(img, str) and img.strip():
        cand = Path(img) if Path(img).is_absolute() else pkg / img
        if cand.is_file():
            return str(cand)
    for name in ("cover", "boxart", "box"):
        for ext in _ART_EXT:
            cand = pkg / f"{name}{ext}"
            if cand.is_file():
                return str(cand)
    return ""


def _apply_override(cfg: Config, ov: Overrides, item_id: str,
                    title: str, image: str) -> tuple[str, str]:
    """Return ``(title, image)`` with any per-item override applied on top."""
    o = ov.item(item_id)
    if o.get("title"):
        title = o["title"]
    if o.get("image"):
        p = cfg.resolve(o["image"])
        image = str(p) if p.is_file() else image
    return title, image


def scan_roms(cfg: Config, emulators: EmulatorConfig | None = None,
              overrides: Overrides | None = None) -> list[ContentItem]:
    """Scan Roms/<console>/ for ROMs.

    When an EmulatorConfig is supplied, each console's allowed extensions,
    display title, and enabled flag come from it; otherwise a generic
    extension allow-list is used. ``overrides`` can rename an item/console or
    swap its artwork without touching files.
    """
    ov = overrides or Overrides()
    items: list[ContentItem] = []
    roms_dir = cfg.roms_dir
    if not roms_dir.is_dir():
        return items
    for console_dir in sorted(p for p in roms_dir.iterdir() if p.is_dir()):
        console = console_dir.name
        spec = emulators.get(console) if emulators else None
        allowed = spec.ext_set if spec else KNOWN_ROM_EXT
        default_console_title = spec.title if spec else console
        console_title = ov.console(console).get("title") or default_console_title
        console_art = _console_art(cfg, console, ov)
        folder_launch = spec.folder_launch if spec else []
        for entry in sorted(console_dir.iterdir()):
            if entry.is_dir():
                # Folder games (PC): the folder is one game, named after it.
                if not folder_launch or entry.name in _ART_DIRS:
                    continue
                f = folder_launch_file(entry, folder_launch, allowed)
                if f is None:
                    continue
                name = entry.name
                art = _find_boxart(console_dir, name) or _find_boxart(entry, name)
                if not art and console == "vpx":
                    art = _find_table_art(entry)
            elif entry.is_file() and entry.suffix.lower() in allowed:
                f, name = entry, entry.stem
                art = _find_boxart(console_dir, name)
            else:
                continue
            policy, cost = _cost_for(cfg, None, None)
            item_id = f"rom:{console}:{name}"
            title, boxart = _apply_override(cfg, ov, item_id, name, art)
            items.append(ContentItem(
                id=item_id,
                title=title,
                kind=ContentKind.ROM,
                target=str(f),
                section="Roms",
                cost_policy=policy,
                cost=cost,
                console=console,
                metadata={
                    "console_title": console_title,
                    "console_art": console_art,
                    "enabled": spec.enabled if spec else True,
                    "boxart": boxart,
                },
            ))
    return items


def scan_games(cfg: Config, overrides: Overrides | None = None) -> list[ContentItem]:
    """Each game is a subdir of Games/ containing a game.toml manifest."""
    ov = overrides or Overrides()
    items: list[ContentItem] = []
    games_dir = cfg.games_dir
    if not games_dir.is_dir():
        return items
    for pkg in sorted(p for p in games_dir.iterdir() if p.is_dir()):
        manifest = pkg / "game.toml"
        if not manifest.is_file():
            continue
        try:
            with open(manifest, "rb") as fh:
                meta = tomllib.load(fh).get("game", {})
        except (OSError, tomllib.TOMLDecodeError):
            continue
        policy, cost = _cost_for(cfg, meta.get("cost_policy"), meta.get("cost"))
        item_id = f"game:{pkg.name}"
        title, cover = _apply_override(
            cfg, ov, item_id, meta.get("title", pkg.name), _game_cover(pkg, meta))
        items.append(ContentItem(
            id=item_id,
            title=title,
            kind=ContentKind.GAME,
            target=str(pkg),
            section="Games",
            cost_policy=policy,
            cost=cost,
            metadata={"entry": meta.get("entry", ""), "boxart": cover},
        ))
    return items


def load_weblinks(cfg: Config) -> list[ContentItem]:
    items: list[ContentItem] = []
    path = cfg.weblinks_path
    if not Path(path).is_file():
        return items
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    for link in raw.get("link", []):
        url = link.get("url", "")
        if not url:
            continue
        policy, cost = _cost_for(cfg, link.get("cost_policy", "free"), link.get("cost"))
        items.append(ContentItem(
            id=f"web:{link.get('id', url)}",
            title=link.get("title", url),
            kind=ContentKind.WEB,
            target=url,
            section="Web",
            cost_policy=policy,
            cost=cost,
        ))
    return items


def scan_all(cfg: Config, emulators: EmulatorConfig | None = None,
             overrides: Overrides | None = None) -> dict[str, list[ContentItem]]:
    """Return content grouped by menu section, in display order.

    Overrides are loaded from ``cfg.overrides_path`` when not supplied.
    """
    if overrides is None:
        overrides = load_overrides(cfg.overrides_path)
    return {
        "Roms": scan_roms(cfg, emulators, overrides),
        "Games": scan_games(cfg, overrides),
        "Web": load_weblinks(cfg),
    }
