"""Draw the Scoreboard: a movie-credits roll (tab + idle screen) and a one-line band.

The roll lists every game with scores — title, console, then the top entries
(rank, name, score, level) — scrolling upward endlessly at a steady speed. Lines
are rendered once into surfaces and only blitted each frame, so it stays smooth.
"""

from __future__ import annotations

from . import theme

DISPLAYS = ("tab", "band", "both", "off")
DISPLAY_LABELS = {"tab": "Scoreboard tab", "band": "Band at the top",
                  "both": "Tab + band", "off": "Off"}
SPEEDS = {"slow": 25.0, "normal": 40.0, "fast": 65.0}        # pixels / second
SPEED_LABELS = {"slow": "Slow", "normal": "Normal", "fast": "Fast"}
ORDERS = ("recent", "az", "score")
ORDER_LABELS = {"recent": "Recently played", "az": "A–Z", "score": "Highest score"}
DETAILS = (3, 5, 0)                     # top N in the game-details panel
DETAILS_LABELS = {3: "top 3", 5: "top 5", 0: "off"}
# Consoles a score recipe can be written for (save states / MAME .hi files).
RECIPE_CONSOLES = ("nes", "snes", "arcade", "vpx")
NO_RECIPE_NOTE = ("No score recipe for this game", "README: Making a score recipe")


def panel_lines(status: str, game=None, n: int = 3) -> list[tuple[str, str]]:
    """(style, text) lines for the game-details panel. ``status``: "scores" (the
    game's BoardGame, or None if nothing recorded yet), "no_recipe", or anything
    else (nothing shown). Styles: head | row | dim."""
    if n <= 0:
        return []
    if status == "no_recipe":
        return [("dim", NO_RECIPE_NOTE[0]), ("dim", NO_RECIPE_NOTE[1])]
    if status != "scores":
        return []
    out = [("head", "★  HIGH SCORES  ★")]
    entries = list(game.entries[:n]) if game is not None else []
    if not entries:
        return out + [("dim", "no scores yet")]
    width = max(len(f"{e.score:,}") for e in entries)
    for i, e in enumerate(entries, 1):
        out.append(("row", f"{i}. {f'{e.score:,}':>{width}}  {e.label()[:12]}"))
    return out
BAND_SECONDS = 3.0        # each band line stays this long, then rolls up
EMPTY = "No high scores yet — play a game, quit, and its score lands here."


def entry_text(rank: int, e, level_label: str, name_w: int = 16) -> tuple[str, str, str]:
    """(rank + name, score, level) columns for one entry."""
    lvl = f"{level_label} {e.level}" if e.level is not None else ""
    return f"{rank}.  {e.label()[:name_w]}", f"{e.score:,}", lvl


def band_lines(games) -> list[str]:
    out = []
    for g in games:
        for i, e in enumerate(g.entries, 1):
            _n, score, lvl = entry_text(i, e, g.level_label)
            out.append(f"★ {g.title.upper()}   {i}. {e.label()}  {score}"
                       + (f"  {lvl}" if lvl else ""))
    return out


class CreditRoll:
    """Prerendered credit-roll lines for a list of BoardGames."""

    def __init__(self, games, fonts, width: int, heading: str = "★  HIGH SCORES  ★"):
        self.width = width
        big, font, small = fonts["big"], fonts["font"], fonts["small"]
        self.lines: list[tuple[object, int]] = []      # (surface or None gap, height)
        gap = font.get_height()
        if heading:
            self._add(big.render(heading, True, theme.SELECT))
            self._gap(gap)
        if not games:
            self._add(font.render(EMPTY, True, theme.TEXT_DIM))
            self._gap(gap * 2)
        name_w = max([font.size(entry_text(i, e, g.level_label)[0])[0]
                      for g in games for i, e in enumerate(g.entries, 1)] or [0])
        score_w = max([font.size(f"{e.score:,}")[0]
                       for g in games for e in g.entries] or [0])
        for g in games:
            self._add(big.render(g.title.upper(), True, theme.ACCENT))
            self._add(small.render(g.console_title, True, theme.ACCENT_DIM))
            self._gap(gap // 2)
            for i, e in enumerate(g.entries, 1):
                left, score, lvl = entry_text(i, e, g.level_label)
                colour = theme.SELECT if i == 1 else theme.TEXT
                row = self._row(font, left, score, lvl, colour, name_w, score_w)
                self._add(row)
            self._gap(gap * 2)
        self.height = max(1, sum(h for _s, h in self.lines))

    def _add(self, surf) -> None:
        self.lines.append((surf, surf.get_height() + 6))

    def _gap(self, h: int) -> None:
        self.lines.append((None, h))

    @staticmethod
    def _row(font, left, score, lvl, colour, name_w, score_w):
        import pygame
        gap = font.size("   ")[0]
        lvl_w = font.size(lvl)[0] if lvl else 0
        w = name_w + gap + score_w + (gap + lvl_w if lvl else 0)
        surf = pygame.Surface((max(1, w), font.get_height()), pygame.SRCALPHA)
        surf.blit(font.render(left, True, colour), (0, 0))
        s = font.render(score, True, colour)
        surf.blit(s, (name_w + gap + score_w - s.get_width(), 0))     # right-aligned
        if lvl:
            surf.blit(font.render(lvl, True, theme.TEXT_DIM), (name_w + 2 * gap + score_w, 0))
        return surf

    def draw(self, screen, rect, t: float, speed: float) -> None:
        """Draw at time ``t`` (s) inside ``rect``: starts with the list on screen,
        scrolls up, and loops seamlessly (a short gap between repeats)."""
        x0, y0, w, h = rect
        clip = screen.get_clip()
        screen.set_clip(rect)
        period = self.height + max(120, h // 4)
        offset = (t * speed) % period
        fade = max(1, h // 10)
        copies = int(h // period) + 2
        for copy in range(copies):
            yy = y0 + fade - offset + copy * period
            for surf, lh in self.lines:
                if surf is not None and yy + lh > y0 and yy < y0 + h:
                    # soft fade near the top and bottom edges
                    edge = min(yy - y0, y0 + h - (yy + lh))
                    alpha = 255 if edge >= fade else max(0, int(255 * edge / fade))
                    if alpha < 255:
                        surf = surf.copy()
                        surf.set_alpha(alpha)
                    screen.blit(surf, (x0 + (w - surf.get_width()) // 2, yy))
                yy += lh
        screen.set_clip(clip)


def draw_band(screen, font, lines: list[str], rect, t: float) -> None:
    """One line at a time in ``rect``; each rolls up to the next every few seconds."""
    if not lines:
        return
    x0, y0, w, h = rect
    clip = screen.get_clip()
    screen.set_clip(rect)
    phase, frac = divmod(t / BAND_SECONDS, 1.0)
    slide = 0.0 if frac < 0.85 else (frac - 0.85) / 0.15      # roll in the last 15 %
    lh = font.get_height()
    for k in (0, 1):
        text = lines[(int(phase) + k) % len(lines)]
        surf = font.render(text, True, theme.TEXT)
        # the next line waits a full band-height below (clipped) until it rolls in
        y = y0 + (h - lh) // 2 + int((k - slide) * h)
        screen.blit(surf, (x0 + max(0, (w - surf.get_width()) // 2), y))
    screen.set_clip(clip)


def play_scoreboard(pygame, screen, roll: CreditRoll, seconds: float, speed: float,
                    fps: int = 60) -> str:
    """Full-screen roll (idle screen) for ``seconds``: returns "key", "timeout" or
    "quit". Any key / button / click ends it, as on the boot screen."""
    clock = pygame.time.Clock()
    skip = {pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN, getattr(pygame, "JOYBUTTONDOWN", -1)}
    pygame.event.clear()
    start = pygame.time.get_ticks()
    w, h = screen.get_size()
    while True:
        t = (pygame.time.get_ticks() - start) / 1000
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return "quit"
            if event.type in skip and t > 0.3:
                pygame.event.clear()
                return "key"
        if t >= seconds:
            return "timeout"
        screen.fill(theme.BG)
        roll.draw(screen, (theme.MARGIN, 40, w - 2 * theme.MARGIN, h - 80), t, speed)
        pygame.display.flip()
        clock.tick(fps)
