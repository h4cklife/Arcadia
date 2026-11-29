"""Interface colour themes: 22 built-in schemes + your own from config/themes.toml.

Every screen reads its colours from ``ui/theme.py`` (``theme.BG``, ``theme.TEXT``…)
at draw time, so :func:`apply_theme` only has to rewrite those module values for
the whole interface to recolour instantly — no restart.

Themes and boot animations are paired by colour (``BOOT_THEMES``): with ``[ui]
theme_link = "theme_follows_boot"`` a random matching theme is picked for the
animation that was on screen; with ``boot_follows_theme`` a random matching
animation is picked for the theme. Every theme must pass :func:`contrast_problems`
(WCAG contrast ratios) — custom themes that fail are rejected with a log warning,
so a bright palette can never ship unreadable menus.

Custom themes (``config/themes.toml``)::

    [theme.midnight]
    name = "Midnight"          # shown in F4 Config
    bg = "#0b0f1a"             # any role left out falls back to Arcadia Classic
    panel = "#141b2d"
    accent = "#7aa2ff"
    accent_dim = "#3d5a99"
    text = "#e8ecff"
    text_dim = "#8a93b8"
    select = "#ffd166"
    coin = "#7ee081"
    danger = "#ff6b6b"
    boot = "terrain"           # optional matching boot animation
"""

from __future__ import annotations

import logging
import random
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path

from . import theme as theme_mod

log = logging.getLogger("arcadia.ui")

ROLES = ("bg", "panel", "accent", "accent_dim", "text", "text_dim", "select", "coin",
         "danger")
DEFAULT_THEME = "classic"
MIN_TEXT = 4.5        # WCAG AA, normal text
MIN_DIM = 3.0         # secondary text / large text
MIN_SELECT_DIST = 80  # selected row must look different from normal rows


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    bg: tuple
    panel: tuple
    accent: tuple
    accent_dim: tuple
    text: tuple
    text_dim: tuple
    select: tuple
    coin: tuple
    danger: tuple
    boot: str = "hacker"


BUILTIN: dict[str, Theme] = {t.key: t for t in (
    Theme("classic", "Arcadia Classic", (10, 10, 22), (22, 22, 40), (0, 220, 180),
          (0, 120, 100), (235, 235, 245), (140, 140, 160), (255, 205, 60),
          (120, 230, 120), (255, 110, 110), boot="hacker"),
    Theme("terminal", "Terminal Green", (2, 10, 4), (8, 28, 12), (60, 255, 120),
          (30, 140, 70), (170, 255, 190), (80, 175, 105), (220, 255, 60),
          (120, 255, 160), (255, 90, 70), boot="matrix"),
    Theme("amber", "Amber Monitor", (12, 7, 0), (32, 19, 4), (255, 176, 0),
          (150, 95, 10), (255, 205, 130), (185, 130, 55), (255, 255, 225),
          (255, 210, 80), (255, 80, 50), boot="hud"),
    Theme("synthwave", "Synthwave", (20, 6, 36), (42, 14, 66), (255, 60, 200),
          (150, 40, 130), (242, 228, 255), (175, 145, 205), (60, 230, 255),
          (255, 210, 90), (255, 95, 95), boot="neon"),
    Theme("cyberpunk", "Cyberpunk", (8, 8, 10), (26, 24, 32), (250, 240, 30),
          (150, 140, 20), (232, 240, 255), (140, 150, 172), (0, 240, 255),
          (255, 60, 180), (255, 60, 60), boot="mix"),
    Theme("dos", "DOS Blue", (0, 0, 170), (0, 0, 120), (85, 255, 255),
          (85, 170, 255), (255, 255, 255), (190, 190, 190), (255, 255, 85),
          (85, 255, 85), (255, 110, 110), boot="bios"),
    Theme("handheld", "Handheld Green", (155, 188, 15), (139, 172, 15), (15, 56, 15),
          (48, 98, 48), (15, 56, 15), (40, 85, 40), (90, 20, 5),
          (15, 56, 15), (150, 20, 20), boot="arcade"),
    Theme("home8bit", "8-bit Home Computer", (64, 49, 141), (50, 38, 112),
          (130, 200, 255), (110, 100, 210), (200, 192, 255), (150, 140, 228),
          (255, 255, 140), (150, 255, 150), (255, 130, 130), boot="loader"),
    Theme("redalert", "Red Alert", (8, 0, 0), (32, 4, 6), (255, 45, 45),
          (140, 22, 22), (245, 230, 230), (175, 125, 125), (255, 80, 50),
          (255, 175, 60), (255, 225, 0), boot="vhs"),
    Theme("arctic", "Arctic", (14, 20, 30), (26, 36, 52), (120, 200, 255),
          (60, 110, 150), (236, 245, 255), (142, 162, 188), (90, 225, 255),
          (160, 240, 200), (255, 110, 120), boot="terrain"),
    # -- pink / yellow / orange / purple / teal retro schemes ------------------
    Theme("bubblegum", "Bubblegum", (40, 8, 34), (66, 16, 56), (255, 110, 199),
          (170, 60, 135), (255, 222, 242), (210, 150, 190), (255, 236, 110),
          (130, 255, 210), (255, 120, 90), boot="neon"),
    Theme("sunset", "Sunset Strip", (38, 14, 8), (62, 24, 12), (255, 140, 40),
          (170, 85, 30), (255, 232, 205), (205, 160, 125), (255, 95, 160),
          (255, 210, 70), (255, 75, 75), boot="hud"),
    Theme("lemon", "Lemon Arcade", (250, 214, 60), (238, 196, 40), (170, 30, 20),
          (120, 70, 0), (40, 22, 0), (95, 65, 0), (30, 60, 170),
          (120, 20, 90), (180, 0, 0), boot="arcade"),
    Theme("purplehaze", "Purple Haze", (28, 10, 48), (48, 20, 78), (190, 125, 255),
          (120, 75, 185), (236, 222, 255), (170, 150, 210), (120, 255, 205),
          (255, 205, 90), (255, 110, 140), boot="loader"),
    Theme("lagoon", "Teal Lagoon", (0, 40, 44), (0, 62, 68), (60, 232, 212),
          (30, 140, 130), (220, 255, 250), (130, 195, 190), (255, 205, 80),
          (255, 150, 120), (255, 110, 110), boot="vector"),
    Theme("miami", "Miami Nights", (4, 36, 48), (10, 56, 72), (255, 92, 182),
          (170, 60, 130), (230, 255, 255), (140, 195, 205), (255, 222, 90),
          (90, 255, 220), (255, 120, 90), boot="mix"),
    Theme("vaporwave", "Vaporwave", (34, 20, 54), (54, 32, 82), (255, 150, 222),
          (170, 100, 170), (250, 236, 255), (185, 165, 215), (120, 240, 240),
          (255, 220, 160), (255, 120, 140), boot="vhs"),
    Theme("hotline", "Hotline", (82, 0, 56), (110, 10, 76), (255, 205, 0),
          (210, 140, 40), (255, 240, 248), (235, 165, 205), (0, 255, 220),
          (255, 225, 90), (255, 235, 0), boot="neon"),
    Theme("toxic", "Toxic", (12, 14, 0), (28, 32, 4), (210, 255, 0),
          (120, 150, 0), (240, 255, 200), (165, 185, 120), (255, 80, 200),
          (180, 255, 120), (255, 90, 60), boot="matrix"),
    Theme("pumpkin", "Pumpkin Patch", (26, 8, 34), (44, 16, 54), (255, 130, 0),
          (170, 90, 20), (255, 222, 175), (200, 160, 130), (170, 255, 80),
          (255, 190, 60), (255, 80, 80), boot="arcade"),
    Theme("creamsicle", "Creamsicle", (255, 236, 212), (250, 220, 190), (200, 70, 0),
          (150, 85, 30), (60, 30, 10), (115, 75, 45), (0, 105, 120),
          (150, 60, 0), (175, 0, 30), boot="cracktro"),
    Theme("cottoncandy", "Cotton Candy", (255, 214, 236), (250, 196, 226), (175, 30, 130),
          (130, 60, 130), (70, 20, 90), (115, 60, 125), (0, 88, 112),
          (140, 30, 110), (170, 0, 40), boot="bbs"),
)}


# -- contrast -------------------------------------------------------------------
def _luminance(rgb) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def contrast_problems(t: Theme) -> list[str]:
    """Readability failures for a theme (empty list = fine)."""
    out = []
    for bg_role in ("bg", "panel"):
        bg = getattr(t, bg_role)
        for role, need in (("text", MIN_TEXT), ("select", MIN_TEXT),
                           ("text_dim", MIN_DIM), ("accent", MIN_DIM)):
            c = contrast(getattr(t, role), bg)
            if c < need:
                out.append(f"{role} on {bg_role}: {c:.2f} < {need}")
    for role, need in (("coin", MIN_DIM), ("danger", MIN_DIM)):
        c = contrast(getattr(t, role), t.bg)
        if c < need:
            out.append(f"{role} on bg: {c:.2f} < {need}")
    dist = sum((x - y) ** 2 for x, y in zip(t.select, t.text)) ** 0.5
    if dist < MIN_SELECT_DIST:
        out.append(f"select too close to text ({dist:.0f} < {MIN_SELECT_DIST})")
    return out


# -- custom themes ----------------------------------------------------------------
def parse_hex(value) -> tuple | None:
    if not isinstance(value, str):
        return None
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if len(v) != 6:
        return None
    try:
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def load_custom(path: str | Path) -> dict[str, Theme]:
    """Themes from ``config/themes.toml``; invalid or unreadable ones are skipped
    with a warning (never fatal)."""
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        with open(p, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        log.warning("themes.toml unreadable: %s", exc)
        return {}
    out: dict[str, Theme] = {}
    base = BUILTIN[DEFAULT_THEME]
    for key, spec in raw.get("theme", {}).items():
        if not isinstance(spec, dict):
            continue
        values = {}
        bad = []
        for role in ROLES:
            if role in spec:
                rgb = parse_hex(spec[role])
                if rgb is None:
                    bad.append(role)
                else:
                    values[role] = rgb
        if bad:
            log.warning("theme %r skipped: bad colour for %s", key, ", ".join(bad))
            continue
        t = replace(base, key=f"custom:{key}", name=str(spec.get("name", key)),
                    boot=str(spec.get("boot", base.boot)), **values)
        problems = contrast_problems(t)
        if problems:
            log.warning("theme %r skipped (hard to read): %s", key, "; ".join(problems))
            continue
        out[t.key] = t
    return out


def all_themes(custom: dict[str, Theme] | None = None) -> dict[str, Theme]:
    """Built-ins first (in order), then custom themes."""
    return {**BUILTIN, **(custom or {})}


# -- applying ---------------------------------------------------------------------
def apply_theme(t: Theme) -> None:
    """Recolour the whole interface by rewriting ``ui/theme.py``'s colour values."""
    theme_mod.BG, theme_mod.PANEL = t.bg, t.panel
    theme_mod.ACCENT, theme_mod.ACCENT_DIM = t.accent, t.accent_dim
    theme_mod.TEXT, theme_mod.TEXT_DIM = t.text, t.text_dim
    theme_mod.SELECT, theme_mod.COIN, theme_mod.DANGER = t.select, t.coin, t.danger


def resolve(key: str, themes: dict[str, Theme]) -> Theme:
    return themes.get(key) or BUILTIN[DEFAULT_THEME]


# Themes whose colours match each boot animation ("theme follows boot" picks one
# of these at random every boot, so the same animation isn't always the same look).
BOOT_THEMES = {
    "hacker":   ("terminal", "toxic", "cyberpunk"),
    "matrix":   ("terminal", "toxic", "lagoon"),
    "scope":    ("terminal", "lagoon", "arctic", "toxic"),
    "neon":     ("synthwave", "vaporwave", "sunset", "hotline", "bubblegum"),
    "mix":      ("cyberpunk", "miami", "vaporwave", "hotline"),
    "cracktro": ("cyberpunk", "purplehaze", "lemon", "hotline", "creamsicle"),
    "arcade":   ("lemon", "classic", "pumpkin", "bubblegum", "handheld"),
    "vector":   ("arctic", "lagoon", "terminal"),
    "terrain":  ("arctic", "lagoon", "miami", "sunset"),
    "bios":     ("dos", "home8bit", "cottoncandy", "lemon"),
    "bbs":      ("dos", "purplehaze", "bubblegum", "cottoncandy"),
    "hud":      ("amber", "sunset", "pumpkin", "redalert"),
    "loader":   ("home8bit", "purplehaze", "vaporwave", "creamsicle"),
    "vhs":      ("redalert", "hotline", "vaporwave", "miami"),
}

# How theme and boot animation are linked ([ui] theme_link).
LINKS = ("off", "theme_follows_boot", "boot_follows_theme")
LINK_LABELS = {"off": "Off (set separately)",
               "theme_follows_boot": "Theme follows boot animation",
               "boot_follows_theme": "Boot animation follows theme"}


def themes_for_boot(style: str, themes: dict[str, Theme]) -> list[Theme]:
    """All available themes that match a boot animation's colours."""
    keys = [k for k in BOOT_THEMES.get(style, ()) if k in themes]
    return [themes[k] for k in keys] or [themes.get(DEFAULT_THEME) or BUILTIN[DEFAULT_THEME]]


def theme_for_boot(style: str, themes: dict[str, Theme], rng=None,
                   avoid: str | None = None) -> Theme:
    """A random matching theme for a boot animation — never ``avoid`` (e.g. the
    theme shown last time) when there is any other choice."""
    options = themes_for_boot(style, themes)
    fresh = [t for t in options if t.key != avoid] or options
    return (rng or random).choice(fresh)


LAST_THEME_FILE = Path("~/.cache/arcadia/last_theme")


def read_last_theme(path: Path = LAST_THEME_FILE) -> str | None:
    try:
        return Path(path).expanduser().read_text().strip() or None
    except OSError:
        return None


def write_last_theme(key: str, path: Path = LAST_THEME_FILE) -> None:
    try:
        p = Path(path).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(key + "\n")
    except OSError:
        pass


def boots_for_theme(t: Theme) -> list[str]:
    """Boot animations whose colours suit a theme (for "boot follows theme"); a
    custom theme uses its own ``boot``."""
    styles = [s for s, keys in BOOT_THEMES.items() if t.key in keys]
    return styles or [t.boot]


def boot_for_theme(t: Theme, rng=None) -> str:
    return (rng or random).choice(boots_for_theme(t))


def swatch(t: Theme) -> list[tuple]:
    """The colours shown in the F4 swatch strip."""
    return [t.bg, t.panel, t.accent, t.text, t.select, t.coin]


__all__ = ["Theme", "BUILTIN", "ROLES", "DEFAULT_THEME", "apply_theme", "all_themes",
           "load_custom", "contrast", "contrast_problems", "resolve", "swatch",
           "BOOT_THEMES", "LINKS", "LINK_LABELS", "theme_for_boot", "themes_for_boot",
           "boots_for_theme", "boot_for_theme", "fields"]
