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

Joystick decks also get a **VISUAL PINBALL** section: one row per table action
(flippers, launch, fire, start, credit) with the deck buttons that press it.
Enter, then press a deck button to give it to that action (press a button the
action already has to take it away); R puts the action back to its defaults.
"""

from __future__ import annotations

import time
from pathlib import Path

from ..common.layouts import VPX_ACTIONS
from ..hw import joystick_device as joydev
from ..hw.deck import DeckProfile, builtin_profiles, save_deck
from ..hw.emulator_input import save_source, write_joypad_overlay, write_overlay
from . import theme

# A single hard push of some boards' stick trips more than one raw signal at
# once (e.g. a DragonRise board's analog stick *and* a secondary hat/d-pad
# microswitch at full travel) — buffer joystick-identify events for this long
# before locking one in, instead of the first one the kernel happens to
# deliver (see DeckScreen.handle_joy_identify).
_IDENTIFY_DEBOUNCE_S = 0.12
# Among signals seen for the same push, prefer the most "analog" one: a real
# axis over a hat over a plain button. Lower = preferred.
_SOURCE_PRIORITY = {"axis": 0, "hat": 1, "button": 2}
# After a Visual Pinball button capture, the same press also arrives as a
# synthetic menu key (e.g. Button 2 = "escape"): ignore keys this long.
_VPX_SWALLOW_S = 0.5


class DeckScreen:
    def __init__(self, profile: DeckProfile, deck_path, imap,
                 source_path, overlay_path, clock=time.monotonic):
        self.profile = profile
        self.deck_path = Path(deck_path)
        self.imap = imap
        self.source_path = Path(source_path)
        self.overlay_path = Path(overlay_path)
        self._clock = clock
        self.active = False
        self.capturing = False
        self.assigning: str | None = None   # "p1" | "p2" while assigning a device
        self.idx = 0
        self.top = 0
        self.status = ""
        self.last_key = ""
        self.last_match = ""
        self.last_joy = ""
        # Joystick-identify signals seen since capturing started, and when to
        # stop waiting for more and lock one in (see _IDENTIFY_DEBOUNCE_S).
        self._capture_candidates: list[tuple[str, str, str]] = []
        self._capture_deadline: float | None = None
        self.vpx_buttons = None              # common.layouts.VpxButtons, or None
        self.vpx_capturing: str | None = None   # action id while waiting for a press
        self._swallow_until = 0.0
        self._build_rows()

    def set_vpx_buttons(self, vpx_buttons) -> None:
        """Enable the VISUAL PINBALL section (joystick decks only)."""
        self.vpx_buttons = vpx_buttons
        self._build_rows()

    def _build_rows(self) -> None:
        # ("apply", None), ("exit", None), then (joystick decks) one
        # ("device", "p1"|"p2") per player slot, then one ("control", DeckControl)
        # per non-trackball control.
        self.rows: list[tuple[str, object]] = [("apply", None), ("exit", None)]
        if self.profile.kind == "joystick":
            self.rows += [("device", "p1"), ("device", "p2")]
        for c in self.profile.controls:
            if c.group != "trackball":
                self.rows.append(("control", c))
        if self.vpx_buttons is not None and self.profile.kind == "joystick":
            self.rows += [("vpx", aid) for aid, _, _ in VPX_ACTIONS]

    # -- lifecycle --------------------------------------------------------
    def open(self) -> None:
        self.active = True
        self.capturing = False
        self.status = f"profile: {self.profile.name}   —   F3/Esc to close"

    def close(self) -> None:
        self.active = False
        self.capturing = False
        self.assigning = None
        self.vpx_capturing = None
        self._capture_candidates = []
        self._capture_deadline = None

    # -- input ------------------------------------------------------------
    def handle_keydown(self, key_name: str) -> None:
        name = key_name.lower()
        if self._clock() < self._swallow_until:
            return                  # the deck press that just finished a capture
        if self.vpx_capturing:
            if name == "escape":
                self.vpx_capturing = None
                self.status = "cancelled"
            return                  # otherwise wait for handle_joy_identify
        if self.capturing:
            self._apply_capture(name)
            return
        if self.assigning:
            if name == "escape":
                self.assigning = None
                self.status = "device assignment cancelled"
            return   # otherwise wait for handle_device_identify (a real press)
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
            kind, payload = self.rows[self.idx]
            if kind == "exit":
                self.profile.exit_enabled = not self.profile.exit_enabled
                save_deck(self.profile, self.deck_path)
                self.status = ("exit combo " + ("ON" if self.profile.exit_enabled
                                                else "OFF") + " (saved)")
            elif kind == "apply":
                self._apply_profile()
            elif kind == "device":
                self.assigning = payload
                self.status = f"press any button on the {payload.upper()} stick…  (Esc cancels)"
            elif kind == "vpx":
                self.vpx_capturing = payload
                self.status = ("press a deck button to add it (or one it has, to remove "
                               "it)…  (Esc cancels)")
            else:
                self.capturing = True
                self._capture_candidates = []
                self._capture_deadline = None
                self.status = "press the deck button for this control…  (Esc cancels)"
        elif name == "r":
            self._reset_current()

    def _apply_capture(self, name: str) -> None:
        if name == "escape":
            self.capturing = False
            self._capture_candidates = []
            self._capture_deadline = None
            self.status = "calibration cancelled"
            return
        if self.profile.kind == "joystick":
            return   # a stray keyboard press isn't calibration here; wait for the stick
        kind, ctrl = self.rows[self.idx]
        if kind == "control":
            self.profile.set_key(ctrl.id, name)
            save_deck(self.profile, self.deck_path)
            self.status = f"{ctrl.label} = '{name}' (saved)"
        self.capturing = False

    # -- debounce: let a few ms pass in case a single physical push sends
    # more than one raw signal (see _IDENTIFY_DEBOUNCE_S) ------------------
    def tick(self) -> None:
        """Call every frame while this screen is active: finishes a pending
        joystick calibration capture once its debounce window has elapsed."""
        if (self.capturing and self._capture_deadline is not None
                and self._clock() >= self._capture_deadline):
            self._finish_capture()

    def _finish_capture(self) -> None:
        candidates = self._capture_candidates
        self._capture_candidates = []
        self._capture_deadline = None
        self.capturing = False
        if not candidates:
            return
        player, source, code = min(candidates, key=lambda c: _SOURCE_PRIORITY.get(c[1], 99))
        kind, ctrl = self.rows[self.idx]
        if kind == "control":
            self.profile.set_joy(ctrl.id, player, source, code)
            save_deck(self.profile, self.deck_path)
            self.status = f"{ctrl.label} = {player} {source} {code} (saved)"

    # -- joystick-only input (fed by background watchers; see ui/app.py) ----
    def handle_device_identify(self, phys: str, name: str) -> None:
        """A press arrived on some connected device while assigning P1/P2."""
        if not self.assigning:
            return
        self.profile.joy_pins[self.assigning] = phys
        save_deck(self.profile, self.deck_path)
        self.status = f"{self.assigning.upper()} device = {name} (saved)"
        self.assigning = None

    def handle_joy_identify(self, player: str, source: str, code: str) -> None:
        """A raw joystick transition arrived on an already-pinned P1/P2 device."""
        m = self.profile.control_for_joy(player, source, code)
        self.last_joy = f"{player} {source} {code}"
        self.last_match = m.label if m else "(unmapped)"
        if self.vpx_capturing and self.vpx_buttons is not None:
            self._vpx_capture(player, source, code)
            return
        if self.capturing and self.profile.kind == "joystick":
            # Buffer briefly instead of locking in whichever signal arrives
            # first: a single push can trip more than one at once (see
            # _IDENTIFY_DEBOUNCE_S) — tick() finishes the capture once the
            # window elapses, preferring the most analog signal seen.
            self._capture_candidates.append((player, source, code))
            if self._capture_deadline is None:
                self._capture_deadline = self._clock() + _IDENTIFY_DEBOUNCE_S

    def _vpx_capture(self, player: str, source: str, code: str) -> None:
        """Give/take the pressed deck control to/from the action being edited.
        One raw button may be several controls (e.g. Button 7 = L2): prefer the
        one Visual Pinball already uses, else the first."""
        action, self.vpx_capturing = self.vpx_capturing, None
        self._swallow_until = self._clock() + _VPX_SWALLOW_S
        matches = [c for c in self.profile.controls
                   if c.source == source and c.joy_player == player and c.joy_code == code]
        if not matches:
            self.status = f"{player} {source} {code} is not a deck control — calibrate it first"
            return
        used = [c for c in matches if c.id in self.vpx_buttons.joy_keys]
        ctrl = (used or matches)[0]
        label = dict((a, lbl) for a, lbl, _ in VPX_ACTIONS)[action]
        added = self.vpx_buttons.toggle(action, ctrl.id)
        self.status = (f"{label}: {'added' if added else 'removed'} {ctrl.label} (saved — "
                       f"next table launch)")

    def _vpx_text(self, action: str) -> str:
        names = [(self.profile.control(c).label if self.profile.control(c) else c)
                 for c in self.vpx_buttons.controls_for(action)]
        return ", ".join(names) or "—"

    def _reset_current(self) -> None:
        kind, ctrl = self.rows[self.idx]
        if kind == "vpx":
            self.vpx_buttons.reset(ctrl)
            self.status = "reset to the default buttons (saved)"
            return
        if kind != "control":
            return
        builtin = builtin_profiles().get(self.profile.name)
        src = builtin.control(ctrl.id) if builtin else None
        if src is None:
            return
        if self.profile.kind == "joystick":
            self.profile.set_joy(ctrl.id, src.joy_player, src.source, src.joy_code)
            self.status = f"{ctrl.label} reset to {src.joy_player} {src.source} {src.joy_code}"
        else:
            self.profile.set_key(ctrl.id, src.key)
            self.status = f"{ctrl.label} reset to '{src.key}'"
        save_deck(self.profile, self.deck_path)

    def _apply_profile(self) -> None:
        """Push the deck's emulator map into the shared imap + write the overlay."""
        if self.profile.kind == "joystick":
            idx = joydev.joypad_index_for_pins(self.profile.joy_pins)
            built = self.profile.emulator_input(idx.get("p1"), idx.get("p2"))
            write_joypad_overlay(built, self.overlay_path)
            save_deck(self.profile, self.deck_path)
            self.status = ("applied: menu is live now; emulator overlay written "
                           "(takes effect next game launch)")
            return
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
            if kind == "device":
                slot = payload
                busy = selected and self.assigning == slot
                value = "…press any button" if busy else self._device_label(slot)
                text = f"{prefix} {slot.upper()} device: {value}"
                screen.blit(font.render(text, True, color), (theme.MARGIN, y))
                continue
            if kind == "vpx":
                if last_group != "vpx":
                    last_group = "vpx"
                    screen.blit(small.render("VISUAL PINBALL BUTTONS", True, theme.ACCENT_DIM),
                                (theme.MARGIN, y - 2))
                label = dict((a, lbl) for a, lbl, _ in VPX_ACTIONS)[payload]
                busy = selected and self.vpx_capturing == payload
                value = "…press a deck button" if busy else self._vpx_text(payload)
                screen.blit(font.render(f"{prefix} {label}", True, color), (theme.MARGIN + 60, y))
                screen.blit(font.render(value, True,
                                        theme.COIN if selected else theme.TEXT_DIM),
                            (theme.MARGIN + 340, y))
                continue
            ctrl = payload
            if ctrl.group != last_group:
                last_group = ctrl.group
                screen.blit(small.render(ctrl.group.upper(), True, theme.ACCENT_DIM),
                            (theme.MARGIN, y - 2))
            label = ctrl.label
            busy = selected and self.capturing
            if self.profile.kind == "joystick":
                value = ("…press button / stick" if busy else
                        f"{ctrl.joy_player} {ctrl.source} {ctrl.joy_code}"
                        if ctrl.source != "key" else "—")
            else:
                value = "…press button" if busy else (ctrl.key or "—")
            screen.blit(font.render(f"{prefix} {label}", True, color), (theme.MARGIN + 60, y))
            screen.blit(font.render(value, True,
                                    theme.COIN if selected else theme.TEXT_DIM),
                        (theme.MARGIN + 340, y))

        if self.profile.kind == "joystick":
            ident = f"last: {self.last_joy or '—'}   →   {self.last_match or ''}"
        else:
            ident = f"last key: {self.last_key or '—'}   →   {self.last_match or ''}"
        screen.blit(small.render(ident, True, theme.ACCENT), (theme.MARGIN, h - 92))
        if self.status:
            screen.blit(small.render(self.status, True, theme.TEXT), (theme.MARGIN, h - 66))
        footer = small.render(
            "↑/↓ move   Enter: calibrate / apply   R: default   F3/Esc: close",
            True, theme.TEXT_DIM)
        screen.blit(footer, (theme.MARGIN, h - 40))

    def _device_label(self, slot: str) -> str:
        phys = self.profile.joy_pins.get(slot, "")
        if not phys:
            return "(not assigned)"
        dev = joydev.resolve_device(phys)
        if dev is None:
            return f"(not connected: {phys})"
        try:
            return f"{dev.name} ({phys})"
        finally:
            dev.close()
