"""In-UI Controls screen: view and rebind both control systems.

Left column  — Arcadia menu actions -> keyboard key (rebindable; saved to
               config/controls.toml). A Deck column is reserved for Phase 5.
Right column — Emulator (RetroArch) player-1 buttons -> key. Rebinding writes an
               overlay cfg (applied via --appendconfig) and never touches the
               user's retroarch.cfg. The real/default binding is shown for each.

Press F1 to open, arrows to move, Enter to rebind (then press a key), R for the
default, Esc to cancel/close.
"""

from __future__ import annotations

from pathlib import Path

from ..hw.controls import (
    ACTION_LABELS, ACTION_ORDER, Action, KeyboardControls, default_key_for,
)
from ..hw.emulator_input import (
    BUTTON_LABELS, RETRO_BUTTONS, RETROARCH_DEFAULTS, EmulatorInputMap,
    parse_retroarch_cfg, pygame_to_retroarch, save_source, write_overlay,
)
from . import theme


class ControlsScreen:
    def __init__(self, controls: KeyboardControls, imap: EmulatorInputMap,
                 controls_path, overlay_path, source_path, retroarch_cfg_path,
                 deck=None):
        self.controls = controls
        self.imap = imap
        self.deck = deck
        self.controls_path = Path(controls_path)
        self.overlay_path = Path(overlay_path)
        self.source_path = Path(source_path)
        self.retroarch_cfg_path = retroarch_cfg_path
        self.active = False
        self.capturing = False
        self.idx = 0
        self.status = ""
        self._real: dict[str, str] = {}
        # Combined cursor list: menu actions, then emulator buttons.
        self.rows = ([("menu", a) for a in ACTION_ORDER]
                     + [("emu", b) for b in RETRO_BUTTONS])
        self._n_menu = len(ACTION_ORDER)

    # -- lifecycle --------------------------------------------------------
    def open(self) -> None:
        self.active = True
        self.capturing = False
        self.status = "F1/Esc to close"
        self._real = parse_retroarch_cfg(self.retroarch_cfg_path)

    def close(self) -> None:
        self.active = False
        self.capturing = False

    # -- input ------------------------------------------------------------
    def handle_keydown(self, key_name: str) -> None:
        name = key_name.lower()
        if self.capturing:
            self._apply_capture(name)
            return
        if name in ("escape", "f1"):
            self.close()
        elif name in ("up", "w", "k"):
            self.idx = (self.idx - 1) % len(self.rows)
        elif name in ("down", "s", "j"):
            self.idx = (self.idx + 1) % len(self.rows)
        elif name in ("left", "right"):
            # Jump between the two columns.
            self.idx = (self.idx + self._n_menu) % len(self.rows)
        elif name in ("return", "space"):
            self.capturing = True
            self.status = "press a key to bind…  (Esc cancels)"
        elif name == "r":
            self._reset_current()

    def _apply_capture(self, name: str) -> None:
        if name == "escape":
            self.capturing = False
            self.status = "rebind cancelled"
            return
        kind, target = self.rows[self.idx]
        if kind == "menu":
            _changed, msg = self.controls.rebind(target, name)
            self.controls.save(self.controls_path)
            self.status = msg
        else:
            ra = pygame_to_retroarch(name)
            self.imap.rebind(target, ra)
            self._persist_emu()
            self.status = f"{BUTTON_LABELS[target]} -> {ra}"
        self.capturing = False

    def _reset_current(self) -> None:
        kind, target = self.rows[self.idx]
        if kind == "menu":
            key = default_key_for(target)
            if key:
                self.controls.rebind(target, key)
                self.controls.save(self.controls_path)
                self.status = f"{target.value} reset to '{key}'"
        else:
            self.imap.rebind(target, RETROARCH_DEFAULTS.get(target, ""))
            self._persist_emu()
            self.status = f"{BUTTON_LABELS[target]} reset"

    def _deck_hint(self, action) -> str:
        """Which deck control triggers this menu action (shown in F1)."""
        if self.deck is None or self.deck.name == "none":
            return "deck: F3 to set up"
        cids = self.deck.menu_bindings.get(action.value, [])
        labels = [c.label for c in (self.deck.control(cid) for cid in cids) if c]
        return f"deck: {', '.join(labels)}" if labels else "deck: —"

    def _persist_emu(self) -> None:
        self.source_path.parent.mkdir(parents=True, exist_ok=True)
        save_source(self.imap, self.source_path)
        write_overlay(self.imap, self.overlay_path)

    # -- rendering --------------------------------------------------------
    def render(self, screen, fonts) -> None:
        import pygame

        big, font, small = fonts["big"], fonts["font"], fonts["small"]
        w, h = screen.get_size()
        screen.fill(theme.BG)
        screen.blit(big.render("CONTROLS", True, theme.ACCENT), (theme.MARGIN, 24))

        col_l = theme.MARGIN
        col_r = w // 2 + 20
        top = 110

        screen.blit(font.render("Menu  (keyboard)", True, theme.ACCENT_DIM),
                    (col_l, top - 34))
        screen.blit(font.render("Emulator — RetroArch P1", True, theme.ACCENT_DIM),
                    (col_r, top - 34))

        for i, (kind, target) in enumerate(self.rows):
            selected = (i == self.idx)
            if kind == "menu":
                x = col_l
                row = i
                label = ACTION_LABELS.get(target, target.value)
                key = self.controls.key_for_action(target) or "—"
                value = key
                extra = self._deck_hint(target)
            else:
                x = col_r
                row = i - self._n_menu
                label = BUTTON_LABELS.get(target, target)
                key = self.imap.key_for(target) or "—"
                real = self._real.get(target)
                value = key
                extra = f"cfg: {real}" if real else f"def: {RETROARCH_DEFAULTS.get(target, '—')}"
            y = top + row * theme.ITEM_H
            color = theme.SELECT if selected else theme.TEXT
            prefix = ">" if selected else " "
            if selected and self.capturing:
                value = "…press key"
            screen.blit(font.render(f"{prefix} {label}", True, color), (x, y))
            screen.blit(font.render(value, True,
                                    theme.COIN if selected else theme.TEXT_DIM),
                        (x + 300, y))
            screen.blit(small.render(extra, True, theme.TEXT_DIM), (x + 300, y + 24))

        footer = small.render(
            "↑/↓ move   ←/→ switch column   Enter: rebind   R: default   "
            "F1/Esc: close", True, theme.TEXT_DIM)
        screen.blit(footer, (theme.MARGIN, h - 40))
        if self.status:
            screen.blit(small.render(self.status, True, theme.ACCENT),
                        (theme.MARGIN, h - 68))
