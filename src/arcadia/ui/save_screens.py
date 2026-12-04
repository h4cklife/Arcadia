"""Player-facing save screens, shown at launch / after a game (deck-drivable).

* :class:`SaveChooser` — Single save: "Continue / Start fresh".
  Multiple saves: "NEW GAME" + one row per save (screenshot, date, play time,
  initials) so players can tell their saves apart.
* :class:`InitialsEntry` — arcade-style 3-letter initials for a new save.

Input is by menu :class:`Action` (stick + B1/B2 on the deck, arrows/Enter/Esc on
a keyboard). State logic is pygame-free and unit-tested; ``render`` draws it.
"""

from __future__ import annotations

import time

from ..common.saves import SaveSlot, format_age, format_playtime
from ..hw.controls import Action
from . import theme

INITIALS_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 "


def _when(slot: SaveSlot) -> str:
    return time.strftime("%a %d %b %I:%M %p", time.localtime(slot.saved_at))


class SaveChooser:
    def __init__(self) -> None:
        self.active = False
        self.item = None
        self.mode = "single"
        self.rows: list[tuple[str, SaveSlot | None]] = []
        self.idx = 0
        self.top = 0

    def open(self, item, mode: str, slots: list[SaveSlot]) -> None:
        self.item, self.mode = item, mode
        if mode == "single":
            self.rows = [("continue", slots[0]), ("fresh", None)]
        else:
            self.rows = [("fresh", None)] + [("slot", s) for s in slots]
        # Highlight the newest save, so B1 straight away = "carry on".
        self.idx = 0 if mode == "single" else (1 if len(self.rows) > 1 else 0)
        self.top = 0
        self.active = True

    def close(self) -> None:
        self.active = False

    def handle(self, action: Action | None):
        """Returns ("play", slot-or-None) or ("cancel", None) when finished."""
        if action == Action.UP:
            self.idx = (self.idx - 1) % len(self.rows)
        elif action == Action.DOWN:
            self.idx = (self.idx + 1) % len(self.rows)
        elif action == Action.SELECT:
            self.close()
            return ("play", self.rows[self.idx][1])
        elif action == Action.BACK:
            self.close()
            return ("cancel", None)
        return None

    @property
    def selected_slot(self) -> SaveSlot | None:
        return self.rows[self.idx][1] if self.rows else None

    # -- rendering ------------------------------------------------------------
    def render(self, screen, fonts, images=None, now: float | None = None) -> None:
        big, font, small = fonts["big"], fonts["font"], fonts["small"]
        w, h = screen.get_size()
        screen.fill(theme.BG)
        title = getattr(self.item, "title", "")
        head = "Continue?" if self.mode == "single" else "Choose a save"
        screen.blit(big.render(title.upper(), True, theme.ACCENT), (theme.MARGIN, 24))
        screen.blit(font.render(head, True, theme.ACCENT_DIM), (theme.MARGIN, 82))

        list_w = max(420, w - 620)
        row_h = 92
        top_y = 140
        visible = max(1, (h - top_y - 80) // row_h)
        if self.idx < self.top:
            self.top = self.idx
        elif self.idx >= self.top + visible:
            self.top = self.idx - visible + 1
        for row, i in enumerate(range(self.top, min(len(self.rows), self.top + visible))):
            kind, slot = self.rows[i]
            y = top_y + row * row_h
            sel = i == self.idx
            color = theme.SELECT if sel else theme.TEXT
            if sel:
                import pygame
                pygame.draw.rect(screen, theme.PANEL,
                                 (theme.MARGIN - 12, y - 8, list_w, row_h - 8),
                                 border_radius=10)
            prefix = "> " if sel else "  "
            if kind == "fresh":
                label = "Start fresh" if self.mode == "single" else "NEW GAME"
                screen.blit(font.render(prefix + label, True, color), (theme.MARGIN, y))
                screen.blit(small.render("boot the game from the start", True,
                                         theme.TEXT_DIM), (theme.MARGIN + 34, y + 38))
                continue
            name = "Continue" if kind == "continue" else f"Save {slot.slot}"
            if slot.initials:
                name += f"   {slot.initials}"
            screen.blit(font.render(prefix + name, True, color), (theme.MARGIN, y))
            detail = (f"{_when(slot)}  ({format_age(slot.saved_at, now)})"
                      f"   ·   play time {format_playtime(slot.playtime)}")
            screen.blit(small.render(detail, True, theme.TEXT_DIM),
                        (theme.MARGIN + 34, y + 38))

        # Screenshot of the highlighted save.
        slot = self.selected_slot
        px, pw = w - 560, 520
        if slot is not None and slot.thumb is not None and images is not None:
            surf = images.get(str(slot.thumb), (pw, h - 260))
            if surf is not None:
                screen.blit(surf, surf.get_rect(midtop=(px + pw // 2, 140)))
        footer = "Stick: choose    B1 / Enter: play    B2 / Esc: back"
        screen.blit(small.render(footer, True, theme.TEXT_DIM), (theme.MARGIN, h - 40))


class InitialsEntry:
    def __init__(self) -> None:
        self.active = False
        self.slot: SaveSlot | None = None
        self.chars = ["A", "A", "A"]
        self.pos = 0
        self.player = 1             # whose initials: 1, or 2 in a 2-player game
        self.two_players = False    # True: player 1's prompt is followed by player 2's

    def open(self, slot: SaveSlot, player: int = 1, two_players: bool = False,
             start: str | None = None) -> None:
        self.slot = slot
        self.player = player
        self.two_players = two_players
        if start is None:
            start = slot.initials if player == 1 else ""
        start = (start or "AAA").ljust(3)[:3]
        self.chars = [c if c in INITIALS_CHARS else "A" for c in start]
        self.pos = 0
        self.active = True

    def _step(self, delta: int) -> None:
        i = INITIALS_CHARS.index(self.chars[self.pos])
        self.chars[self.pos] = INITIALS_CHARS[(i + delta) % len(INITIALS_CHARS)]

    def handle(self, action: Action | None):
        """Returns ("done", "ABC") or ("skip", None) when finished."""
        if action == Action.UP:
            self._step(1)
        elif action == Action.DOWN:
            self._step(-1)
        elif action == Action.LEFT:
            self.pos = max(0, self.pos - 1)
        elif action == Action.RIGHT:
            self.pos = min(2, self.pos + 1)
        elif action == Action.SELECT:
            if self.pos < 2:
                self.pos += 1
            else:
                self.active = False
                return ("done", "".join(self.chars).strip())
        elif action == Action.BACK:
            self.active = False
            return ("skip", None)
        return None

    def render(self, screen, fonts) -> None:
        big, font, small = fonts["big"], fonts["font"], fonts["small"]
        w, h = screen.get_size()
        screen.fill(theme.BG)
        title = (f"PLAYER {self.player} — ENTER YOUR INITIALS" if self.two_players
                 else "GAME SAVED — ENTER YOUR INITIALS")
        msg = big.render(title, True, theme.ACCENT)
        screen.blit(msg, msg.get_rect(center=(w // 2, h // 3)))
        x0 = w // 2 - 120
        for i, c in enumerate(self.chars):
            color = theme.SELECT if i == self.pos else theme.TEXT
            glyph = big.render(c if c != " " else "_", True, color)
            screen.blit(glyph, glyph.get_rect(center=(x0 + i * 120, h // 2)))
            if i == self.pos:
                screen.blit(small.render("▲", True, color),
                            small.render("▲", True, color).get_rect(
                                center=(x0 + i * 120, h // 2 - 50)))
                screen.blit(small.render("▼", True, color),
                            small.render("▼", True, color).get_rect(
                                center=(x0 + i * 120, h // 2 + 50)))
        hint = "Stick ▲▼: letter   ◀▶: move   B1: next / done   B2: skip"
        t = small.render(hint, True, theme.TEXT_DIM)
        screen.blit(t, t.get_rect(center=(w // 2, h - 60)))
