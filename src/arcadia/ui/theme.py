"""Colors and layout constants for the front-end."""

BG = (10, 10, 22)
PANEL = (22, 22, 40)
ACCENT = (0, 220, 180)
ACCENT_DIM = (0, 120, 100)
TEXT = (235, 235, 245)
TEXT_DIM = (140, 140, 160)
SELECT = (255, 205, 60)
COIN = (120, 230, 120)
DANGER = (255, 110, 110)   # delete-confirm highlight

# These colour values are rewritten at runtime by themes.apply_theme(); always
# read them as ``theme.X`` at draw time (never ``from .theme import X``).

TAB_H = 64
ITEM_H = 44
MARGIN = 40
