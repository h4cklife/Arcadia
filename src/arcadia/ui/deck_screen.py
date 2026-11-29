"""In-UI Deck screen (Phase 5): view, calibrate and apply the arcade-deck profile.

The deck is a keyboard/mouse HID, so every control emits a keystroke. This screen:
  * lists each physical control and the key it emits (grouped P1 / P2 / System);
  * **calibrates** a control — select it, press Enter, then press the real button
    and Arcadia records whatever key it sent (board revisions differ);
  * **identifies** — the footer always shows the last key pressed and which control
    it matched, so you can check your deck against the profile at a glance;
  * **applies** the profile to the menu (live) and writes the RetroArch overlay so
    games are playable on the sticks/buttons (P1 + P2) and the trackball.

Press F3 to open, arrows to move, Enter to calibrate / apply, R to reset a control
to the built-in default, Esc to close.
"""

from __future__ import annotations

from pathlib import Path

from ..hw.deck import DeckProfile, builtin_profiles, save_deck
from ..hw.emulator_input import save_source, write_overlay
from . import theme


class DeckScreen:
    def __init__(self, profile: DeckProfile, deck_path, imap,
                 source_path, overlay_path):
        self.profile = profile
        self.deck_path = Path(deck_path)
        self.imap = imap
        self.source_path = Path(source_path)
        self.overlay_path = Path(overlay_path)
        self.active = False
        self.capturing = False
        self.idx = 0
        self.top = 0
        self.status = ""
        self.last_key = ""
        self.last_match = ""
        self._build_rows()

    def _build_rows(self) -> None:
        # ("apply", None) then one ("control", DeckControl) per non-trackball control.
        self.rows: list[tuple[str, object]] = [("apply", None), ("exit", None)]
        for c in self.profile.controls:
            if c.group != "trackball":
                self.rows.append(("control", c))

    # -- lifecycle --------------------------------------------------------
    def open(self) -> None:
        self.active = True
        self.capturing = False
        self.status = f"profile: {self.profile.name}   —   F3/Esc to close"

    def close(self) -> None:
        self.active = False
        self.capturing = False

    # -- input ------------------------------------------------------------
    def handle_keydown(self, key_name: str) -> None:
        name = key_name.lower()
        if self.capturing:
            self._apply_capture(name)
            return
        # Live identify (also works while navigating with the deck itself).
        self.last_key = name
        m = self.profile.control_for_key(name)
        self.last_match = m.label if m else "(unmapped)"

        if name in ("escape", "f3"):
            self.close()
        elif name in ("up", "w", "k"):
            self.idx = (self.idx - 1) % len(self.rows)
        elif name in ("down", "s", "j"):
            self.idx = (self.idx + 1) % len(self.rows)
        elif name in ("left", "right") and self.rows[self.idx][0] == "exit":
            step = 0.5 if name == "right" else -0.5
            self.profile.exit_hold = min(5.0, max(0.5, self.profile.exit_hold + step))
            save_deck(self.profile, self.deck_path)
            self.status = f"exit combo hold: {self.profile.exit_hold:g} s (saved)"
        elif name in ("return", "space"):
            kind, _ = self.rows[self.idx]
            if kind == "exit":
                self.profile.exit_enabled = not self.profile.exit_enabled
                save_deck(self.profile, self.deck_path)
                self.status = ("exit combo " + ("ON" if self.profile.exit_enabled
                                                else "OFF") + " (saved)")
            elif kind == "apply":
                self._apply_profile()
            else:
                self.capturing = True
                self.status = "press the deck button for this control…  (Esc cancels)"
        elif name == "r":
            self._reset_current()

    def _apply_capture(self, name: str) -> None:
        if name == "escape":
            self.capturing = False
            self.status = "calibration cancelled"
            return
        kind, ctrl = self.rows[self.idx]
        if kind == "control":
            self.profile.set_key(ctrl.id, name)
            save_deck(self.profile, self.deck_path)
            self.status = f"{ctrl.label} = '{name}' (saved)"
        self.capturing = False

    def _reset_current(self) -> None:
        kind, ctrl = self.rows[self.idx]
        if kind != "control":
            return
        builtin = builtin_profiles().get(self.profile.name)
        src = builtin.control(ctrl.id) if builtin else None
        if src is not None:
            self.profile.set_key(ctrl.id, src.key)
            save_deck(self.profile, self.deck_path)
            self.status = f"{ctrl.label} reset to '{src.key}'"

    def _apply_profile(self) -> None:
        """Push the deck's emulator map into the shared imap + write the overlay."""
        built = self.profile.emulator_input()
        self.imap.player1 = built.player1
        self.imap.player2 = built.player2
        self.imap.trackball = built.trackball
        self.source_path.parent.mkdir(parents=True, exist_ok=True)
        save_source(self.imap, self.source_path)
        write_overlay(self.imap, self.overlay_path)
        save_deck(self.profile, self.deck_path)
        self.status = ("applied: menu is live now; emulator overlay written "
                       "(takes effect next game launch)")

    # -- rendering --------------------------------------------------------
    def render(self, screen, fonts) -> None:
        big, font, small = fonts["big"], fonts["font"], fonts["small"]
        w, h = screen.get_size()
        screen.fill(theme.BG)
        screen.blit(big.render("ARCADE DECK", True, theme.ACCENT), (theme.MARGIN, 24))
        screen.blit(small.render(f"profile: {self.profile.name}", True,
                                 theme.ACCENT_DIM), (theme.MARGIN, 80))

        top_y = 120
        visible = max(6, (h - top_y - 90) // theme.ITEM_H)
        if self.idx < self.top:
            self.top = self.idx
        elif self.idx >= self.top + visible:
            self.top = self.idx - visible + 1

        last_group = ""
        for i in range(self.top, min(self.top + visible, len(self.rows))):
            kind, payload = self.rows[i]
            y = top_y + (i - self.top) * theme.ITEM_H
            selected = (i == self.idx)
            color = theme.SELECT if selected else theme.TEXT
            prefix = ">" if selected else " "
            if kind == "apply":
                screen.blit(font.render(f"{prefix} [ Apply profile to menu + emulator ]",
                                        True, color), (theme.MARGIN, y))
                continue
            if kind == "exit":
                state = "ON" if self.profile.exit_enabled else "OFF"
                text = (f"{prefix} Exit game: hold {self.profile.exit_label()} for "
                        f"{self.profile.exit_hold:g} s   [{state}]  (◀/▶ time, Enter on/off)")
                screen.blit(font.render(text, True, color), (theme.MARGIN, y))
                continue
            ctrl = payload
            if ctrl.group != last_group:
                last_group = ctrl.group
                screen.blit(small.render(ctrl.group.upper(), True, theme.ACCENT_DIM),
                            (theme.MARGIN, y - 2))
            label = ctrl.label
            value = "…press button" if (selected and self.capturing) else (ctrl.key or "—")
            screen.blit(font.render(f"{prefix} {label}", True, color), (theme.MARGIN + 60, y))
            screen.blit(font.render(value, True,
                                    theme.COIN if selected else theme.TEXT_DIM),
                        (theme.MARGIN + 340, y))

        ident = f"last key: {self.last_key or '—'}   →   {self.last_match or ''}"
        screen.blit(small.render(ident, True, theme.ACCENT), (theme.MARGIN, h - 92))
        if self.status:
            screen.blit(small.render(self.status, True, theme.TEXT), (theme.MARGIN, h - 66))
        footer = small.render(
            "↑/↓ move   Enter: calibrate / apply   R: default   F3/Esc: close",
            True, theme.TEXT_DIM)
        screen.blit(footer, (theme.MARGIN, h - 40))
