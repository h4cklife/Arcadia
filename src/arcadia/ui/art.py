"""Console artwork helpers: a metadata table, a public-domain license check,
and a themed-badge generator used to populate ``assets/consoles/`` when no
public-domain wordmark is available.

The badge renderer uses pygame but runs headless (SDL dummy driver), so it works
from a fetch script with no display.
"""

from __future__ import annotations

import os
import re
import urllib.parse

_TAG_RE = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")   # (USA), [!], {hack}
_NONALNUM_RE = re.compile(r"[^a-z0-9]+")
_REGION_SCORE = (("world", 4), ("usa", 3), ("europe", 2), ("japan", 1))


def normalize_title(name: str) -> str:
    """Fold a ROM stem / thumbnail filename to a comparable key.

    Drops the extension, region/flag tags in brackets, punctuation and case so
    ``"10 Yard Fight"`` and ``"10-Yard Fight (USA).png"`` collapse to the same
    key (``"10 yard fight"``).
    """
    s = name[:-4] if name.lower().endswith(".png") else name
    s = _TAG_RE.sub(" ", s.lower())
    s = _NONALNUM_RE.sub(" ", s)
    return " ".join(s.split())


def region_score(filename: str) -> int:
    """Rank a thumbnail filename by region preference (World > USA > …)."""
    low = filename.lower()
    for token, score in _REGION_SCORE:
        if token in low:
            return score
    return 0

# Arcadia console key -> libretro-thumbnails system name. The GitHub repo is the
# system name with spaces turned into underscores; box art lives under
# Named_Boxarts/<Game>.png (named to the No-Intro / Redump database).
LIBRETRO_SYSTEMS: dict[str, str] = {
    "nes": "Nintendo - Nintendo Entertainment System",
    "snes": "Nintendo - Super Nintendo Entertainment System",
    "n64": "Nintendo - Nintendo 64",
    "genesis": "Sega - Mega Drive - Genesis",
    "atari2600": "Atari - 2600",
    "psx": "Sony - PlayStation",
    "ps2": "Sony - PlayStation 2",
}

_THUMB_BASE = "https://raw.githubusercontent.com/libretro-thumbnails"


def boxart_url(console: str, name: str) -> str | None:
    """Build the libretro-thumbnails Named_Boxarts URL for a ROM, or None.

    ``name`` is the ROM title as libretro names it (usually the file stem). The
    download may still 404 if the stem doesn't match the thumbnail database.
    """
    system = LIBRETRO_SYSTEMS.get(console)
    if not system:
        return None
    repo = system.replace(" ", "_")
    filename = urllib.parse.quote(f"{name}.png")
    return f"{_THUMB_BASE}/{repo}/master/Named_Boxarts/{filename}"

# key -> badge label, accent color, and candidate Wikimedia Commons file titles
# (tried in order; only used if the file's license resolves as public-domain).
CONSOLE_ART: dict[str, dict] = {
    "nes": {
        "label": "NES", "color": (214, 64, 64),
        "wikimedia": ["Nintendo Entertainment System logo.svg", "NES logo.svg"],
    },
    "snes": {
        "label": "SNES", "color": (98, 86, 176),
        "wikimedia": ["Super Nintendo Entertainment System logo.svg",
                      "SNES logo.svg"],
    },
    "n64": {
        "label": "N64", "color": (44, 158, 84),
        "wikimedia": ["Nintendo 64 logo.svg", "N64 Logo.svg"],
    },
    "genesis": {
        "label": "GENESIS", "color": (44, 96, 188),
        "wikimedia": ["Sega Genesis logo.svg", "Genesis logo.svg",
                      "Sega Mega Drive logo.svg"],
    },
    "atari2600": {
        "label": "ATARI 2600", "color": (206, 124, 42),
        "wikimedia": ["Atari 2600 wordmark.svg", "Atari logo.svg",
                      "Atari wordmark.svg"],
    },
    "psx": {
        "label": "PLAYSTATION", "color": (120, 122, 134),
        "wikimedia": ["PlayStation logo.svg"],
    },
    "ps2": {
        "label": "PS2", "color": (34, 44, 126),
        "wikimedia": ["PlayStation 2 logo.svg"],
    },
}

# Substrings that mark a Commons license as free-to-reuse public domain.
_PD_MARKERS = ("public domain", "pd-", "pd ineligible", "cc0", "no restrictions")


def is_public_domain(*license_strings: str | None) -> bool:
    """True if any provided license string looks like public domain / CC0."""
    for s in license_strings:
        if not s:
            continue
        low = s.strip().lower()
        if low in {"pd", "cc0"} or any(m in low for m in _PD_MARKERS):
            return True
    return False


def render_badge(label: str, color: tuple[int, int, int],
                 size: tuple[int, int] = (480, 260)):
    """Return a pygame Surface: a themed placeholder badge for a console."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    import pygame

    if not pygame.get_init():
        pygame.init()
    if not pygame.font.get_init():
        pygame.font.init()

    w, h = size
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    bg = (18, 18, 32)
    pygame.draw.rect(surf, bg, (0, 0, w, h), border_radius=24)
    pygame.draw.rect(surf, color, (0, 0, w, h), width=6, border_radius=24)

    # Scale the font down until the label fits the badge width.
    pad = 40
    fsize = 96
    font = pygame.font.SysFont("dejavusansmono", fsize, bold=True)
    while fsize > 20 and font.size(label)[0] > w - pad:
        fsize -= 4
        font = pygame.font.SysFont("dejavusansmono", fsize, bold=True)
    text = font.render(label, True, (240, 240, 248))
    surf.blit(text, text.get_rect(center=(w // 2, h // 2)))
    return surf


def save_badge(path: str, label: str, color: tuple[int, int, int],
               size: tuple[int, int] = (480, 260)) -> None:
    """Render a console badge and write it to ``path`` as PNG."""
    import pygame

    surf = render_badge(label, color, size)
    pygame.image.save(surf, path)
