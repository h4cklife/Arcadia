"""Draw the CPU / GPU / SSD temperature readout on the menu and F4 / F5 screens.

Positions ([ui] temps_position, also F4 Config → Screen temperatures):

  * ``auto``    (default) — ``footer`` if the readout fits beside the game menu's
                help line, otherwise ``top``. Decided once from the menu so the
                readout stays in the same place on every screen.
  * ``top``     — option A: top bar, centred between the title and the credits.
  * ``credits`` — option B: right-aligned under the credits.
  * ``footer``  — option C: bottom-right, on the help line.
  * ``off``

On the F4 / F5 screens (no credits box) ``top`` and ``credits`` sit top-right.
"""

from __future__ import annotations

from ..hw.temps import ORDER, DEFAULT_LIMITS, format_reading
from . import theme

POSITIONS = ("auto", "top", "credits", "footer", "off")
POSITION_LABELS = {
    "auto": "Auto (bottom right / top bar)",
    "top": "Top bar",
    "credits": "Under the credits",
    "footer": "Bottom right",
    "off": "Off",
}
WARM = (255, 176, 32)     # amber; the theme's highlight colour if amber is unreadable
UNITS = ("F", "C")
GAP = 24          # px between readings, and between the help line and the readout


def segments(readings: dict, units: str, limits=DEFAULT_LIMITS) -> list[tuple[str, tuple]]:
    """[(text, colour)] in CPU, GPU, SSD order — warm = yellow, hot = red."""
    from .themes import contrast
    warm = WARM if contrast(WARM, theme.BG) >= 3.0 else theme.SELECT
    colours = {"ok": theme.TEXT_DIM, "warm": warm, "hot": theme.DANGER}
    return [(format_reading(readings[k], units), colours[readings[k].level(limits)])
            for k in ORDER if k in readings]


def width(font, segs) -> int:
    if not segs:
        return 0
    return sum(font.size(t)[0] for t, _c in segs) + GAP * (len(segs) - 1)


def resolve(setting: str, menu_footer_w: int, widget_w: int, screen_w: int) -> str | None:
    """The concrete position for a setting (None = hidden)."""
    if setting == "off":
        return None
    if setting == "auto":
        room = screen_w - 2 * theme.MARGIN - menu_footer_w - GAP
        return "footer" if widget_w <= room else "top"
    return setting if setting in POSITIONS else "top"


def _blit_row(screen, font, segs, x: int, y: int) -> None:
    for text, colour in segs:
        surf = font.render(text, True, colour)
        screen.blit(surf, (x, y))
        x += surf.get_width() + GAP


def draw(screen, font, segs, position: str | None, *, top_left_end: int = 0,
         top_right_start: int | None = None, credits_bottom: int | None = None,
         footer_w: int = 0) -> str | None:
    """Draw the readout; returns where it went (None if nothing drawn).

    ``top_left_end`` / ``top_right_start``: x range free in the top bar (after the
    title, before the credits); ``credits_bottom``: y under the credits (menu only);
    ``footer_w``: width of this screen's help line.
    """
    if not segs or position is None:
        return None
    w, h = screen.get_size()
    ww = width(font, segs)
    right_x = w - theme.MARGIN - ww
    if position == "footer":
        if theme.MARGIN + footer_w + GAP <= right_x:
            _blit_row(screen, font, segs, right_x, h - 40)
            return "footer"
        position = "top"                     # this screen's help line is too long
    if position == "credits" and credits_bottom is not None:
        _blit_row(screen, font, segs, right_x, credits_bottom + 4)
        return "credits"
    if top_right_start is None:              # F4 / F5: no credits -> top-right
        _blit_row(screen, font, segs, right_x, 30)
        return "top-right"
    free_l, free_r = top_left_end + GAP, top_right_start - GAP
    x = free_l + max(0, (free_r - free_l - ww) // 2)
    if x + ww > free_r:                      # no room between title and credits
        _blit_row(screen, font, segs, right_x, (credits_bottom or 80) + 4)
        return "credits"
    _blit_row(screen, font, segs, x, 38)
    return "top"
