"""Operator screens (keyboard-only to open: the X-Arcade never sends F4/F5).

* :class:`GameOptionsScreen` (F5 on a highlighted game) — that game's save mode,
  keep-N, initials, heart, category, and every save file it has, each clearable
  with a confirm step.
* :class:`ConfigScreen` (F4) — per-console save defaults, every game that has
  saves, and the categories that were guessed and need review. Enter on a game
  opens its options panel.

Navigation is by menu Action (arrows / Enter / Esc, or the deck once open):
Up/Down move, Left/Right (or Enter) change a value, Enter on a save asks to
delete it and a second Enter confirms. State logic is pygame-free.
"""

from __future__ import annotations

import time

from ..common.categories import CATEGORIES, UNCATEGORIZED
from ..common.models import ContentKind
from ..common.saves import (
    DEFAULT_KEEP, MAX_KEEP, MODE_LABELS, MODES, format_age, format_playtime,
)
from ..hw.controls import Action
from . import theme
from .bootscreen import CHOICE_LABELS, CHOICES as BOOT_CHOICES, STYLE_LABELS
from . import themes as themes_mod
from . import idle as idle_mod
from . import temps_view
from . import scoreboard_view as sb_view
from ..common import sounds as snd_mod
from ..common.attract_demos import SECONDS_CHOICES as DEMO_SECONDS_CHOICES
from ..hw.deck import builtin_profiles as _deck_builtin_profiles
from ..common.attract_demos import add_game as demo_add_game
from ..common.attract_demos import remove_game as demo_remove_game

# F4 "Visual Pinball" renderer choices (see launchers/vpinball.py RENDERERS).
VPX_RENDERER_LABELS = {"bgfx": "BGFX (backglass can use a 2nd screen)",
                       "gl": "OpenGL (backglass inside the playfield only)"}


def _cycle(options: list, current, step: int):
    idx = options.index(current) if current in options else 0
    return options[(idx + step) % len(options)]


class _RowScreen:
    """Shared list navigation + rendering for the operator screens."""

    title = ""

    def __init__(self) -> None:
        self.active = False
        self.rows: list[tuple] = []
        self.idx = 0
        self.top = 0
        self.status = ""
        self.confirm: int | None = None

    def _selectable(self, i: int) -> bool:
        return self.rows[i][0] != "header"

    def _move(self, step: int) -> None:
        if not self.rows:
            return
        for _ in range(len(self.rows)):
            self.idx = (self.idx + step) % len(self.rows)
            if self._selectable(self.idx):
                return

    def _first_selectable(self) -> None:
        self.idx = 0
        if self.rows and not self._selectable(0):
            self._move(1)

    def handle(self, action: Action | None, key_name: str = ""):
        if self.confirm is not None:
            if action == Action.SELECT and self.confirm == self.idx:
                self.confirm = None
                return self._delete(self.rows[self.idx])
            self.confirm = None
            self.status = "delete cancelled"
            return None
        if action == Action.BACK or key_name in self.close_keys:
            self.active = False
            return ("closed", None)
        if action == Action.UP:
            self._move(-1)
        elif action == Action.DOWN:
            self._move(1)
        elif action in (Action.LEFT, Action.RIGHT, Action.SELECT) and self.rows:
            step = -1 if action == Action.LEFT else 1
            return self._activate(self.rows[self.idx], step, action == Action.SELECT)
        return None

    close_keys: tuple[str, ...] = ()

    def _activate(self, row, step, is_select):  # pragma: no cover - overridden
        return None

    def _delete(self, row):  # pragma: no cover - overridden
        return None

    def _ask_delete(self, what: str) -> None:
        self.confirm = self.idx
        self.status = f"Delete {what}?  Press Enter again to confirm (anything else cancels)"

    # -- rendering ------------------------------------------------------------
    def _row_text(self, row) -> tuple[str, str]:  # pragma: no cover - overridden
        return "", ""

    def render(self, screen, fonts, images=None) -> None:
        big, font, small = fonts["big"], fonts["font"], fonts["small"]
        w, h = screen.get_size()
        screen.fill(theme.BG)
        screen.blit(big.render(self.title, True, theme.ACCENT), (theme.MARGIN, 24))
        sub = self._subtitle()
        if sub:
            screen.blit(small.render(sub, True, theme.ACCENT_DIM), (theme.MARGIN, 80))
        top_y = 124
        visible = max(4, (h - top_y - 100) // theme.ITEM_H)
        self._row_pos: dict[int, tuple[int, int]] = {}
        # Value column sits just right of the longest label (never overlapping).
        widest = max((font.size("> " + self._row_text(r)[0])[0] for r in self.rows
                      if r[0] != "header"), default=0)
        value_x = theme.MARGIN + max(520, min(widest + 40, w - 560))
        if self.idx < self.top:
            self.top = self.idx
        elif self.idx >= self.top + visible:
            self.top = self.idx - visible + 1
        for row_n, i in enumerate(range(self.top, min(len(self.rows), self.top + visible))):
            row = self.rows[i]
            y = top_y + row_n * theme.ITEM_H
            label, value = self._row_text(row)
            if row[0] == "header":
                screen.blit(small.render(label, True, theme.ACCENT_DIM),
                            (theme.MARGIN, y + 10))
                continue
            sel = i == self.idx
            color = theme.SELECT if sel else theme.TEXT
            if self.confirm == i:
                color = theme.DANGER
            screen.blit(font.render(("> " if sel else "  ") + label, True, color),
                        (theme.MARGIN, y))
            if value:
                screen.blit(font.render(value, True,
                                        theme.COIN if sel else theme.TEXT_DIM),
                            (value_x, y))
            self._row_pos[i] = (y, value_x + (font.size(value)[0] if value else 0))
        self._render_extra(screen, fonts, images)
        if self.status:
            screen.blit(small.render(self.status, True, theme.TEXT),
                        (theme.MARGIN, h - 70))
        screen.blit(small.render(self.footer, True, theme.TEXT_DIM),
                    (theme.MARGIN, h - 40))

    footer = ""

    def _subtitle(self) -> str:
        return ""

    def _render_extra(self, screen, fonts, images) -> None:
        pass


class GameOptionsScreen(_RowScreen):
    title = "GAME OPTIONS"
    close_keys = ("f5",)
    footer = ("↑/↓ move   ◀/▶ or Enter: change   Enter on a save: delete (twice)   "
              "F5/Esc: close")

    def __init__(self, saves, favorites, categories, on_library_change=None,
                 images=None, layouts=None, scoreboard=None,
                 on_scores_change=None, demo_cfg=None, demo_path=None,
                 on_demo_change=None) -> None:
        super().__init__()
        self.scoreboard = scoreboard    # scores.Scoreboard, optional
        self.on_scores_change = on_scores_change or (lambda: None)
        self.layouts = layouts          # LayoutManager (control layouts), optional
        self.saves = saves
        self.favorites = favorites
        self.categories = categories
        self.on_library_change = on_library_change or (lambda: None)
        self.images = images
        self.item = None
        self.return_to = None
        # Attract-mode game demos (F5 -> Attract demo): add/remove this game
        # from config/attract_demos.toml.
        self.demo_cfg = demo_cfg        # attract_demos.DemoConfig, optional
        self.demo_path = demo_path      # config/attract_demos.toml path
        self.on_demo_change = on_demo_change or (lambda: None)

    # -- lifecycle ------------------------------------------------------------
    def open(self, item, return_to=None) -> None:
        self.item = item
        self.return_to = return_to
        self.status = ""
        self.confirm = None
        self._build()
        self._first_selectable()
        self.top = 0
        self.active = True

    def _is_rom(self) -> bool:
        return self.item is not None and self.item.kind == ContentKind.ROM

    def _build(self) -> None:
        rows: list[tuple] = [("header", "LIBRARY"), ("favorite",), ("category",)]
        if self._is_rom() and self.demo_cfg is not None:
            rows.append(("demo",))
        if self._is_rom() and self.layouts is not None:
            rows += [("header", "CONTROLS"), ("layout",)]
        recipe = (self.scoreboard.recipe_for(self.item)
                  if self._is_rom() and self.scoreboard is not None else None)
        if recipe is not None:
            rows += [("header", "SCOREBOARD"), ("sb_show",)]
            n = len(self.scoreboard.book.games.get(self.item.id, []))
            if n:
                rows.append(("sb_clear", n))
        if self._is_rom():
            rows += [("header", "SAVES"), ("mode",)]
            if self.saves.policy_for(self.item).mode == "multi":
                rows.append(("keep",))
            rows.append(("initials",))
            slots = self.saves.slots_for(self.item)
            rows += [("slot", s) for s in slots]
            rows += [("other", o) for o in
                     self.saves.store.other_saves(self.item.console, self.item.target)]
            if slots:
                rows.append(("clear_all", len(slots)))
            if not slots:
                rows.append(("header", "   (no save states yet)"))
        keep_idx = self.idx
        self.rows = rows
        self.idx = min(keep_idx, len(rows) - 1)
        if not self._selectable(self.idx):
            self._move(1)

    # -- values ----------------------------------------------------------------
    def _override(self) -> dict:
        return self.saves.settings.game_override(self.item.id)

    def _console_policy(self):
        return self.saves.settings.console_policy(self.item.console)

    def _row_text(self, row) -> tuple[str, str]:
        kind = row[0]
        if kind == "header":
            return row[1], ""
        if kind == "favorite":
            return "Favorite", "♥ yes" if self.item.id in self.favorites else "no"
        if kind == "demo":
            return "Attract demo", "yes" if self._in_demo() else "no"
        if kind == "layout":
            mgr = self.layouts
            choice = mgr.choices.get(self.item.id)
            if not mgr.enabled:
                return "Control layout", "Standard (layouts turned off)"
            if choice == "auto":
                lay = mgr.auto_layout(self.categories.category_of(self.item.id))
                return "Control layout", (f"Auto → {lay.name}" if lay else "Auto → Standard")
            if choice == "standard":
                return "Control layout", "Standard"
            lay = mgr.layouts.get(choice)
            return "Control layout", lay.name if lay else choice
        if kind == "sb_show":
            hidden = self._sb_key() in self.scoreboard.book.hidden
            return "Show on the scoreboard", "no (hidden)" if hidden else "yes"
        if kind == "sb_clear":
            return f"Clear Arcadia's {row[1]} recorded score(s) for this game", ""
        if kind == "category":
            cat = self.categories.category_of(self.item.id)
            src = self.categories.source_of(self.item.id)
            note = {"guess": "  (guessed — review)", "db": "  (database)",
                    "manual": "  (set by you)"}.get(src, "")
            return "Category", cat + note
        if kind == "mode":
            ov = self._override().get("mode")
            if ov is None:
                return "Save mode", (f"Console default "
                                     f"({MODE_LABELS[self._console_policy().mode]})")
            return "Save mode", MODE_LABELS[ov]
        if kind == "keep":
            ov = self._override().get("keep")
            n = self.saves.policy_for(self.item).keep
            return "Saves to keep", f"{n}" + ("" if ov is not None else "  (default)")
        if kind == "initials":
            ov = self._override().get("initials")
            if ov is None:
                return "Ask for initials", ("Console default ("
                                            f"{'on' if self._console_policy().initials else 'off'})")
            return "Ask for initials", "on" if ov else "off"
        if kind == "slot":
            s = row[1]
            name = "Save (single)" if s.slot == 0 else f"Save {s.slot}"
            if s.initials:
                name += f" {s.initials}"
            return (f"{name}  —  {format_age(s.saved_at)}",
                    f"{format_playtime(s.playtime)}   [Enter: delete]")
        if kind == "other":
            return row[1].label, "[Enter: delete]"
        if kind == "clear_all":
            return f"Delete ALL {row[1]} save states for this game", ""
        return "", ""

    def _subtitle(self) -> str:
        if self.item is None:
            return ""
        console = self.item.metadata.get("console_title", self.item.console)
        return f"{self.item.title}   ·   {console}"

    # -- actions ---------------------------------------------------------------
    def _activate(self, row, step, is_select):
        kind = row[0]
        settings = self.saves.settings
        if kind == "layout":
            mgr = self.layouts
            opts = ["auto", "standard", *mgr.layouts]
            new = _cycle(opts, mgr.choices.get(self.item.id), step)
            mgr.choices.set(self.item.id, new)
            if new == "standard":
                mgr.remove_remap(self.item)      # undo right away
            self.status = f"control layout: {new} (saved; applies next launch)"
            return None
        if kind == "sb_show":
            key = self._sb_key()
            hide = key not in self.scoreboard.book.hidden
            self.scoreboard.book.set_hidden(key, hide)
            self.scoreboard.book.save()
            self.on_scores_change()
            self.status = "hidden from the scoreboard" if hide else "shown on the scoreboard"
            return None
        if kind == "sb_clear" and is_select:
            self._ask_delete("Arcadia's recorded scores for this game "
                             "(the game's own high-score table is not changed)")
            return None
        if kind == "favorite":
            now = self.favorites.toggle(self.item.id)
            self.favorites.save()
            self.on_library_change()
            self.status = "added to Favorites" if now else "removed from Favorites"
        elif kind == "demo":
            now = self.demo_cfg.toggle(self.item.id)
            (demo_add_game if now else demo_remove_game)(self.demo_path, self.item.id)
            self.on_demo_change()
            self.status = ("added to attract demos (saved)" if now
                           else "removed from attract demos (saved)")
        elif kind == "category":
            cur = self.categories.category_of(self.item.id)
            opts = list(CATEGORIES)
            new = _cycle(opts, cur if cur != UNCATEGORIZED else opts[-1], step)
            self.categories.set(self.item.id, new, "manual")
            self.categories.save()
            self.on_library_change()
            self.status = f"category: {new}"
        elif kind == "mode":
            opts = ["default", *MODES]
            new = _cycle(opts, self._override().get("mode", "default"), step)
            settings.set_game(self.item.id, mode=new)
            settings.save()
            self._build()
        elif kind == "keep":
            n = max(1, min(MAX_KEEP, self.saves.policy_for(self.item).keep + step))
            settings.set_game(self.item.id, keep=n)
            settings.save()
        elif kind == "initials":
            opts = ["default", True, False]
            cur = self._override().get("initials", "default")
            settings.set_game(self.item.id, initials=_cycle(opts, cur, step))
            settings.save()
        elif kind in ("slot", "other", "clear_all") and is_select:
            what = {"slot": "this save", "other": "this file",
                    "clear_all": "ALL save states for this game"}[kind]
            self._ask_delete(what)
        return None

    def _sb_key(self) -> str:
        r = self.scoreboard.recipe_for(self.item)
        return self.scoreboard.group_key(self.item, r) if r else self.item.id

    def _in_demo(self) -> bool:
        return self.demo_cfg is not None and any(g.id == self.item.id
                                                  for g in self.demo_cfg.games)

    def _delete(self, row):
        kind = row[0]
        if kind == "sb_clear":
            n = self.scoreboard.book.clear(self.item.id)
            self.scoreboard.book.save()
            self.on_scores_change()
            self.status = f"{n} recorded score(s) cleared"
        elif kind == "slot":
            self.saves.store.delete_slot(row[1])
            self._invalidate(row[1])
            self.status = "save deleted"
        elif kind == "other":
            try:
                row[1].path.unlink()
                self.status = f"{row[1].label} deleted"
            except OSError as exc:
                self.status = f"could not delete: {exc}"
        elif kind == "clear_all":
            for s in self.saves.slots_for(self.item):
                self.saves.store.delete_slot(s)
                self._invalidate(s)
            self.status = "all save states deleted"
        self._build()
        return None

    def _invalidate(self, slot) -> None:
        if self.images is not None:
            self.images.invalidate(str(slot.path) + ".png")

    def _render_extra(self, screen, fonts, images) -> None:
        if not self.rows or images is None:
            return
        row = self.rows[self.idx]
        if row[0] == "slot" and row[1].thumb is not None:
            w, h = screen.get_size()
            surf = images.get(str(row[1].thumb), (420, 320))
            if surf is not None:
                screen.blit(surf, surf.get_rect(topright=(w - theme.MARGIN, 124)))


class ConfigScreen(_RowScreen):
    title = "CONFIG"
    close_keys = ("f4",)
    footer = ("↑/↓ move   ◀/▶ or Enter: change   Enter on a game: its options, "
              "on a sound: play it   F4/Esc: close")

    def __init__(self, saves, categories, consoles, items_provider,
                 boot_get=None, boot_set=None, loop_get=None, loop_set=None,
                 themes=None, theme_get=None, theme_set=None,
                 link_get=None, link_set=None, active_theme_get=None,
                 idle_get=None, idle_set=None, temps_get=None, temps_set=None,
                 units_get=None, units_set=None, sb_get=None, sb_set=None,
                 snd_get=None, snd_set=None, snd_library=None, snd_preview=None,
                 demo_games_count: int = 0,
                 demo_seconds_get=None, demo_seconds_set=None,
                 deck_profile_get=None, deck_profile_set=None, deck_profile_choices=None,
                 vpx_renderer_get=None, vpx_renderer_set=None,
                 vpx_renderer_installed=None) -> None:
        super().__init__()
        self.saves = saves
        self.categories = categories
        self.consoles = consoles            # [(key, title)]
        self.items_provider = items_provider  # () -> all launchable items
        self.boot_get = boot_get            # () -> boot choice (style/random/off)
        self.boot_set = boot_set            # (choice) -> None, persists it
        self.loop_get = loop_get            # () -> bool: replay until a button
        self.loop_set = loop_set            # (bool) -> None, persists it
        self.themes = themes or {}          # key -> Theme (built-in + custom)
        self.theme_get = theme_get          # () -> current theme key
        self.theme_set = theme_set          # (key) -> None: applies live + persists
        self.link_get = link_get            # () -> off|theme_follows_boot|boot_follows_theme
        self.link_set = link_set
        self.active_theme_get = active_theme_get  # () -> theme key on screen now
        self.idle_get = idle_get            # () -> minutes idle before boot screen (0 off)
        self.idle_set = idle_set            # (minutes) -> None, persists it
        self.temps_get = temps_get          # () -> temps position (auto/top/…/off)
        self.temps_set = temps_set
        self.units_get = units_get          # () -> "F" | "C"
        self.units_set = units_set
        self.sb_get = sb_get                # (key) -> scoreboard setting
        self.sb_set = sb_set                # (key, value) -> None, persists it
        self.snd_get = snd_get              # (key) -> sound setting (sounds, sound_volume…)
        self.snd_set = snd_set              # (key, value) -> None, persists it
        self.snd_library = snd_library      # () -> sounds.Library
        self.snd_preview = snd_preview      # (choice "pack:sound" | None) -> None
        # Attract-mode game demos: the rows only show up when at least one
        # game is configured in config/attract_demos.toml.
        self.demo_games_count = demo_games_count
        self.demo_seconds_get = demo_seconds_get  # () -> default seconds per game
        self.demo_seconds_set = demo_seconds_set  # (seconds) -> None, persists it
        # Which deck profile is active (F3 calibrates whichever one this picks).
        self.deck_profile_get = deck_profile_get  # () -> choice key
        self.deck_profile_set = deck_profile_set  # (key) -> None, persists it (restart to apply)
        # () -> [(key, label)]: control presets ("preset:xarcade"...) + built-in
        # profiles. Without it the row cycles the built-in profile names.
        self.deck_profile_choices = deck_profile_choices
        self.vpx_renderer_get = vpx_renderer_get  # () -> "bgfx" | "gl"
        self.vpx_renderer_set = vpx_renderer_set  # (renderer) -> None, persists it (next launch)
        self.vpx_renderer_installed = vpx_renderer_installed or (lambda r: True)

    def open(self, keep_position: bool = False) -> None:
        self.status = ""
        self.confirm = None
        self._build()
        if not keep_position:
            self._first_selectable()
            self.top = 0
        self.active = True

    def _deck_choices(self) -> list[tuple[str, str]]:
        if self.deck_profile_choices is not None:
            return list(self.deck_profile_choices())
        return [(k, k) for k in _deck_builtin_profiles()]

    def _deck_label(self, key: str) -> str:
        """The choice's label; a deck that matches no preset (e.g. recalibrated
        in F3) comes as "custom:<profile>" and shows as "<profile> (custom)"."""
        for k, label in self._deck_choices():
            if k == key:
                return label
        if key.startswith("custom:"):
            return f"{key[len('custom:'):]} (custom)"
        return key

    def _build(self) -> None:
        rows: list[tuple] = []
        if self.deck_profile_get is not None:
            rows += [("header", "ARCADE DECK (F3 calibrates this profile)"),
                     ("deck_profile",)]
        if self.vpx_renderer_get is not None:
            rows += [("header", "VISUAL PINBALL"), ("vpx_renderer",)]
        if self.theme_get is not None and self.themes:
            rows += [("header", "APPEARANCE"), ("theme",)]
            if self.link_get is not None:
                rows.append(("link",))
        if self.snd_get is not None and self.snd_library is not None:
            rows += [("header", "SOUNDS (menu sounds — Enter on an action plays it)"),
                     ("snd_on",), ("snd_vol",), ("snd_pack",), ("snd_scroll",)]
            rows += [("snd_ev", ev) for ev in snd_mod.EVENTS]
        if self.temps_get is not None:
            rows += [("header", "SCREEN TEMPERATURES (CPU / GPU / SSD)"), ("temps_pos",)]
            if self.units_get is not None:
                rows.append(("temps_units",))
        if self.sb_get is not None:
            rows += [("header", "SCOREBOARD (high scores from saves)"), ("sb_display",),
                     ("sb_entries",), ("sb_speed",), ("sb_order",), ("sb_attract",),
                     ("sb_details",)]
        if self.sb_get is not None and self.demo_games_count > 0:
            rows += [("header", "ATTRACT DEMOS (games' own built-in demo when idle)"),
                     ("demo_attract",)]
            if self.demo_seconds_get is not None:
                rows.append(("demo_seconds",))
        if self.boot_get is not None:
            rows += [("header", "BOOT SCREEN"), ("boot",)]
            if self.loop_get is not None:
                rows.append(("boot_loop",))
            if self.idle_get is not None:
                rows.append(("idle_boot",))
            rows.append(("boot_preview",))
        rows.append(("header", "SAVE DEFAULTS PER CONSOLE"))
        for key, title in self.consoles:
            rows += [("cmode", key, title), ("ckeep", key, title),
                     ("cinit", key, title)]
        items = list(self.items_provider())
        with_saves = []
        for it in items:
            if it.kind != ContentKind.ROM:
                continue
            slots = self.saves.slots_for(it)
            if slots:
                with_saves.append((max(s.saved_at for s in slots), it, len(slots)))
        with_saves.sort(key=lambda t: t[0], reverse=True)
        rows.append(("header", f"GAMES WITH SAVES ({len(with_saves)})"))
        rows += [("game", it, n, when) for when, it, n in with_saves]
        by_id = {it.id: it for it in items}
        review = [by_id[i] for i in self.categories.needs_review() if i in by_id]
        review += [it for it in items
                   if self.categories.category_of(it.id) == UNCATEGORIZED]
        rows.append(("header", "CATEGORIES TO REVIEW — guessed by title or "
                               f"uncategorized ({len(review)})"))
        rows += [("review", it) for it in review]
        self.rows = rows
        self.idx = min(self.idx, len(rows) - 1)
        if not self._selectable(self.idx):
            self._move(1)

    def _row_text(self, row) -> tuple[str, str]:
        kind = row[0]
        if kind == "header":
            return row[1], ""
        if kind == "theme":
            key = self._shown_theme_key()
            t = self.themes.get(key)
            name = t.name if t else key
            if self._link() == "theme_follows_boot":
                name += "  (following the boot animation)"
            return "Interface theme", name
        if kind == "link":
            return "Link theme & boot animation", themes_mod.LINK_LABELS.get(self._link(), "?")
        if kind == "boot":
            if self._link() == "boot_follows_theme":
                t = self.themes.get(self.theme_get())
                if t is not None:
                    names = " / ".join(STYLE_LABELS.get(b, b)
                                       for b in themes_mod.boots_for_theme(t))
                    return "Boot animation", f"follows theme → {names}"
            return "Boot animation", CHOICE_LABELS.get(self.boot_get(), "?")
        if kind == "boot_loop":
            return "Boot animation plays", ("until a button is pressed" if self.loop_get()
                                            else "once")
        if kind == "idle_boot":
            return "Return to boot screen", idle_mod.idle_label(self.idle_get())
        if kind == "sb_display":
            return "Show scoreboard", sb_view.DISPLAY_LABELS.get(self.sb_get("scoreboard"), "?")
        if kind == "sb_entries":
            return "Scores per game", f"top {self.sb_get('scoreboard_entries')}"
        if kind == "sb_speed":
            return "Scroll speed", sb_view.SPEED_LABELS.get(self.sb_get("scoreboard_speed"), "?")
        if kind == "sb_order":
            return "Game order", sb_view.ORDER_LABELS.get(self.sb_get("scoreboard_order"), "?")
        if kind == "sb_attract":
            return "Alternate with boot animation", (
                "on (when idle)" if self.sb_get("scoreboard_attract") else "off")
        if kind == "demo_attract":
            n = self.demo_games_count
            return "Play game demos when idle", (
                f"on ({n} game{'s' if n != 1 else ''})" if self.sb_get("attract_demos")
                else "off")
        if kind == "demo_seconds":
            return "Default demo length", f"{self.demo_seconds_get()}s per game"
        if kind == "deck_profile":
            return "Deck profile", self._deck_label(self.deck_profile_get())
        if kind == "vpx_renderer":
            r = self.vpx_renderer_get()
            label = VPX_RENDERER_LABELS.get(r, r)
            if not self.vpx_renderer_installed(r):
                label += "  (not installed)"
            return "Renderer", label
        if kind == "snd_on":
            return "Menu sounds", "on" if self.snd_get("sounds") else "off"
        if kind == "snd_vol":
            return "Volume", f"{self.snd_get('sound_volume')}%"
        if kind == "snd_pack":
            return "Sound pack", self.snd_library().pack_name(self.snd_get("sound_pack"))
        if kind == "snd_scroll":
            return "Holding ▲ / ▼", snd_mod.SCROLL_LABELS.get(self.snd_get("sound_scroll"), "?")
        if kind == "snd_ev":
            lib = self.snd_library()
            ev = row[1]
            cur = self._snd_override(ev)
            if cur == "":
                now = lib.resolve(ev, self.snd_get("sound_pack"))
                value = f"pack sound ({lib.label(now)})" if now else "pack sound"
            else:
                value = lib.label(cur) if (cur == "off" or lib.exists(cur)) else "pack sound"
            return f"  {snd_mod.EVENT_LABELS[ev]}", value
        if kind == "sb_details":
            return "In game details", sb_view.DETAILS_LABELS.get(
                self.sb_get("scoreboard_details"), "?")
        if kind == "temps_pos":
            return "Show temperatures", temps_view.POSITION_LABELS.get(self.temps_get(), "?")
        if kind == "temps_units":
            return "Units", "°F (Fahrenheit)" if self.units_get() == "F" else "°C (Celsius)"
        if kind == "boot_preview":
            return "Preview boot animation  [Enter]", ""
        if kind in ("cmode", "ckeep", "cinit"):
            pol = self.saves.settings.console_policy(row[1])
            if kind == "cmode":
                return f"{row[2]}: save mode", MODE_LABELS[pol.mode]
            if kind == "ckeep":
                return f"{row[2]}: saves to keep (multiple)", str(pol.keep)
            return f"{row[2]}: ask for initials", "on" if pol.initials else "off"
        if kind == "game":
            it = row[1]
            console = it.metadata.get("console_title", it.console)
            return f"{it.title}  ({console})", f"{row[2]} saved  ·  {format_age(row[3])}"
        if kind == "review":
            return row[1].title, self.categories.category_of(row[1].id)
        return "", ""

    def _subtitle(self) -> str:
        return time.strftime("Settings are saved as you change them  ·  %a %d %b %H:%M")

    def _link(self) -> str:
        return self.link_get() if self.link_get is not None else "off"

    def _shown_theme_key(self) -> str:
        """The theme actually on screen (may come from the boot animation)."""
        if self.active_theme_get is not None:
            return self.active_theme_get()
        return self.theme_get()

    def _render_extra(self, screen, fonts, images) -> None:
        """Colour swatch strip next to the theme name."""
        import pygame
        for i, row in enumerate(self.rows):
            if row[0] != "theme" or i not in getattr(self, "_row_pos", {}):
                continue
            t = self.themes.get(self._shown_theme_key())
            if t is None:
                return
            y, x = self._row_pos[i]
            size = theme.ITEM_H - 16
            x += 24
            for c in themes_mod.swatch(t):
                pygame.draw.rect(screen, c, (x, y + 4, size, size), border_radius=4)
                pygame.draw.rect(screen, theme.TEXT_DIM, (x, y + 4, size, size), 1,
                                 border_radius=4)
                x += size + 8

    def _snd_override(self, ev: str) -> str:
        return (self.snd_get("sound_overrides") or {}).get(ev, "")

    def _snd_activate(self, row, step, is_select) -> None:
        kind = row[0]
        lib = self.snd_library()
        preview = self.snd_preview or (lambda c: None)
        pack = self.snd_get("sound_pack")
        if kind == "snd_on":
            on = not self.snd_get("sounds")
            self.snd_set("sounds", on)
            self.status = f"menu sounds {'on' if on else 'off'} (saved)"
            if on:
                preview(lib.resolve("select", pack))
        elif kind == "snd_vol":
            vol = max(0, min(100, self.snd_get("sound_volume") + 10 * step))
            if is_select and self.snd_get("sound_volume") >= 100:
                vol = 0                                 # Enter wraps 100 -> 0
            self.snd_set("sound_volume", vol)
            self.status = f"volume {vol}% (saved)"
            preview(lib.resolve("select", pack))
        elif kind == "snd_pack":
            new = _cycle(lib.pack_keys(), pack, step)
            self.snd_set("sound_pack", new)
            self.status = f"sound pack: {lib.pack_name(new)} (saved)"
            preview(lib.resolve("select", new))
        elif kind == "snd_scroll":
            new = _cycle(list(snd_mod.SCROLL_MODES), self.snd_get("sound_scroll"), step)
            self.snd_set("sound_scroll", new)
            self.status = f"while holding up/down: {snd_mod.SCROLL_LABELS[new]} (saved)"
        elif kind == "snd_ev":
            ev = row[1]
            cur = self._snd_override(ev)
            if not is_select:                           # ◀ / ▶ pick another sound
                cur = _cycle(lib.choices(ev), cur, step)
                self.snd_set(f"sound_{ev}", cur)
                self.status = (f"{snd_mod.EVENT_LABELS[ev].lower()}: {lib.label(cur)} "
                               "(saved)")
            preview(lib.resolve(ev, pack, cur))         # Enter: just listen

    def _activate(self, row, step, is_select):
        kind = row[0]
        settings = self.saves.settings
        if kind.startswith("snd_"):
            self._snd_activate(row, step, is_select)
            return None
        if kind == "theme":
            keys = list(self.themes)
            new = _cycle(keys, self.theme_get(), step)
            self.theme_set(new)
            self.status = f"theme: {self.themes[new].name} (saved)"
            return None
        if kind == "link":
            new = _cycle(list(themes_mod.LINKS), self._link(), step)
            self.link_set(new)
            self.status = f"link: {themes_mod.LINK_LABELS[new]} (saved)"
            return None
        if kind == "boot":
            new = _cycle(list(BOOT_CHOICES), self.boot_get(), step)
            self.boot_set(new)
            self.status = f"boot animation: {CHOICE_LABELS[new]} (saved)"
        elif kind == "boot_loop":
            self.loop_set(not self.loop_get())
            self.status = ("boot animation replays until a button is pressed (saved)"
                           if self.loop_get() else "boot animation plays once (saved)")
        elif kind == "sb_display":
            new = _cycle(list(sb_view.DISPLAYS), self.sb_get("scoreboard"), step)
            self.sb_set("scoreboard", new)
            self.status = f"scoreboard: {sb_view.DISPLAY_LABELS[new]} (saved)"
        elif kind == "sb_entries":
            new = _cycle([3, 4, 5], self.sb_get("scoreboard_entries"), step)
            self.sb_set("scoreboard_entries", new)
            self.status = f"scoreboard: top {new} per game (saved)"
        elif kind == "sb_speed":
            new = _cycle(list(sb_view.SPEEDS), self.sb_get("scoreboard_speed"), step)
            self.sb_set("scoreboard_speed", new)
            self.status = f"scoreboard speed: {sb_view.SPEED_LABELS[new]} (saved)"
        elif kind == "sb_order":
            new = _cycle(list(sb_view.ORDERS), self.sb_get("scoreboard_order"), step)
            self.sb_set("scoreboard_order", new)
            self.status = f"scoreboard order: {sb_view.ORDER_LABELS[new]} (saved)"
        elif kind == "sb_attract":
            new = not self.sb_get("scoreboard_attract")
            self.sb_set("scoreboard_attract", new)
            self.status = ("idle screen alternates boot animation and scoreboard (saved)"
                           if new else "idle screen shows only the boot animation (saved)")
        elif kind == "sb_details":
            new = _cycle(list(sb_view.DETAILS), self.sb_get("scoreboard_details"), step)
            self.sb_set("scoreboard_details", new)
            self.status = f"game details: {sb_view.DETAILS_LABELS[new]} (saved)"
        elif kind == "demo_attract":
            new = not self.sb_get("attract_demos")
            self.sb_set("attract_demos", new)
            self.status = ("idle screen also plays games' own demos (saved)" if new
                           else "idle screen: boot animation / scoreboard only (saved)")
        elif kind == "demo_seconds":
            new = _cycle(list(DEMO_SECONDS_CHOICES), self.demo_seconds_get(), step)
            self.demo_seconds_set(new)
            self.status = f"attract demos: {new}s per game (saved)"
        elif kind == "vpx_renderer":
            new = _cycle(list(VPX_RENDERER_LABELS), self.vpx_renderer_get(), step)
            self.vpx_renderer_set(new)
            self.status = (f"Visual Pinball renderer: {VPX_RENDERER_LABELS[new]} (saved — "
                           "next table launch)")
            if not self.vpx_renderer_installed(new):
                self.status = (f"{VPX_RENDERER_LABELS[new]} not installed — run: python3 "
                               f"scripts/fetch_vpinball.py --renderer {new}")
        elif kind == "deck_profile":
            keys = [k for k, _label in self._deck_choices()]
            new = _cycle(keys, self.deck_profile_get(), step)
            self.deck_profile_set(new)
            self.status = (f"deck profile: {self._deck_label(new)} "
                           "(saved — restart Arcadia to apply)")
        elif kind == "temps_pos":
            new = _cycle(list(temps_view.POSITIONS), self.temps_get(), step)
            self.temps_set(new)
            self.status = f"temperatures: {temps_view.POSITION_LABELS[new]} (saved)"
        elif kind == "temps_units":
            new = _cycle(list(temps_view.UNITS), self.units_get(), step)
            self.units_set(new)
            self.status = f"temperature units: °{new} (saved)"
        elif kind == "idle_boot":
            new = idle_mod.next_choice(self.idle_get(), step)
            self.idle_set(new)
            self.status = f"return to boot screen: {idle_mod.idle_label(new)} (saved)"
        elif kind == "boot_preview" and is_select:
            if self._link() == "boot_follows_theme":
                t = self.themes.get(self.theme_get())
                if t is not None:
                    return ("preview_boot", themes_mod.boot_for_theme(t))
            return ("preview_boot", self.boot_get())
        elif kind == "cmode":
            pol = settings.console_policy(row[1])
            settings.set_console(row[1], mode=_cycle(list(MODES), pol.mode, step))
            settings.save()
        elif kind == "ckeep":
            pol = settings.console_policy(row[1])
            settings.set_console(row[1], keep=max(1, min(MAX_KEEP, pol.keep + step)))
            settings.save()
        elif kind == "cinit":
            pol = settings.console_policy(row[1])
            settings.set_console(row[1], initials=not pol.initials)
            settings.save()
        elif kind in ("game", "review") and is_select:
            return ("open_game", row[1])
        return None


__all__ = ["GameOptionsScreen", "ConfigScreen", "DEFAULT_KEEP"]
