"""In-UI artwork fetch screen (F2).

Pick ONE console, choose box art or the console logo, optionally cap the run,
and start. The fetch runs on a background thread; covers pop into the menu's art
panel as they download — no restart. One console at a time keeps GitHub's unauth
API to a single listing call per run.
"""

from __future__ import annotations

from . import theme
from .artfetch import ArtFetchJob, run_cover_fetch, run_logo_fetch

_LIMITS = [0, 25, 50, 100]
_ACTIONS = ["Box art (covers)", "Console logo"]
_ROWS = ("console", "action", "limit", "start")


class ArtworkScreen:
    def __init__(self, cfg, model, images):
        self.cfg = cfg
        self.model = model
        self.images = images
        self.job = ArtFetchJob()
        self.active = False
        self.row_idx = 0
        self.c_idx = 0
        self.action_idx = 0
        self.limit_idx = 0
        self.status = ""
        self.last = None   # latest FetchEvent for the progress line

    # -- helpers ----------------------------------------------------------
    def _consoles(self):
        return [(g.key, g.name) for g in self.model.console_groups()]

    # -- lifecycle --------------------------------------------------------
    def open(self) -> None:
        self.active = True
        self.status = "pick a console, then Start"

    def close(self) -> None:
        self.active = False  # a running fetch keeps going in the background

    # -- input ------------------------------------------------------------
    def handle_keydown(self, key_name: str) -> None:
        name = key_name.lower()
        if name in ("escape", "f2"):
            self.close()
            return
        if name == "c" and self.job.running:
            self.job.cancel()
            self.status = "cancelling…"
            return
        if self.job.running:
            return  # lock the controls while a fetch runs (one at a time)
        if name in ("up", "w", "k"):
            self.row_idx = (self.row_idx - 1) % len(_ROWS)
        elif name in ("down", "s", "j"):
            self.row_idx = (self.row_idx + 1) % len(_ROWS)
        elif name in ("left", "right"):
            self._adjust(-1 if name == "left" else 1)
        elif name in ("return", "space"):
            if _ROWS[self.row_idx] == "start":
                self._start()

    def _adjust(self, delta: int) -> None:
        row = _ROWS[self.row_idx]
        if row == "console":
            n = len(self._consoles())
            if n:
                self.c_idx = (self.c_idx + delta) % n
        elif row == "action":
            self.action_idx = (self.action_idx + delta) % len(_ACTIONS)
        elif row == "limit":
            self.limit_idx = (self.limit_idx + delta) % len(_LIMITS)

    def _start(self) -> None:
        consoles = self._consoles()
        if not consoles:
            self.status = "no console folders under Roms/"
            return
        key = consoles[self.c_idx][0]
        self.last = None
        if self.action_idx == 0:  # covers
            limit = _LIMITS[self.limit_idx]
            started = self.job.start(run_cover_fetch, self.cfg, key, limit, False)
            self.status = f"fetching box art for {key}…" if started else "already running"
        else:                     # logo
            started = self.job.start(run_logo_fetch, self.cfg, key)
            self.status = f"fetching logo for {key}…" if started else "already running"

    # -- live updates (call every frame, even when closed) ----------------
    def apply_events(self) -> None:
        for ev in self.job.poll():
            if ev.type == "file":
                self._apply_file(ev)
            if ev.message:
                self.status = ev.message
            if ev.type in ("progress", "file", "done", "error"):
                self.last = ev

    def _apply_file(self, ev) -> None:
        if ev.kind == "cover":
            item = self.model.find_item(ev.item_id)
            if item is not None:
                item.metadata["boxart"] = ev.path
        elif ev.kind == "logo":
            group = self.model.find_group(ev.console)
            if group is not None:
                group.art = ev.path
        if ev.path:
            self.images.invalidate(ev.path)

    # -- rendering --------------------------------------------------------
    def render(self, screen, fonts) -> None:
        import pygame

        big, font, small = fonts["big"], fonts["font"], fonts["small"]
        w, h = screen.get_size()
        screen.fill(theme.BG)
        screen.blit(big.render("FETCH ARTWORK", True, theme.ACCENT),
                    (theme.MARGIN, 24))

        consoles = self._consoles()
        cname = consoles[self.c_idx][1] if consoles else "(none — add Roms/<console>)"
        limit = _LIMITS[self.limit_idx]
        values = {
            "console": cname,
            "action": _ACTIONS[self.action_idx],
            "limit": "no cap" if limit == 0 else f"{limit} max",
            "start": "► Start fetch",
        }
        labels = {"console": "Console", "action": "Fetch",
                  "limit": "Download cap", "start": ""}

        top = 130
        for i, row in enumerate(_ROWS):
            selected = (i == self.row_idx)
            color = theme.SELECT if selected else theme.TEXT
            prefix = ">" if selected else " "
            y = top + i * (theme.ITEM_H + 6)
            if labels[row]:
                screen.blit(font.render(f"{prefix} {labels[row]}", True, color),
                            (theme.MARGIN, y))
                arrows = "  ◄ {} ►" if selected else "    {}"
                screen.blit(font.render(arrows.format(values[row]), True,
                                        theme.COIN if selected else theme.TEXT_DIM),
                            (theme.MARGIN + 320, y))
            else:
                screen.blit(font.render(f"{prefix} {values[row]}", True, color),
                            (theme.MARGIN, y))

        # Progress.
        py = top + len(_ROWS) * (theme.ITEM_H + 6) + 20
        if self.job.running or self.last is not None:
            ev = self.last
            total = getattr(ev, "total", 0) or 0
            done = getattr(ev, "done", 0) or 0
            dl = getattr(ev, "downloaded", 0) or 0
            missed = getattr(ev, "missed", 0) or 0
            bar_w, bar_h = w - 2 * theme.MARGIN, 18
            pygame.draw.rect(screen, theme.PANEL, (theme.MARGIN, py, bar_w, bar_h),
                             border_radius=6)
            if total:
                fill = int(bar_w * min(done / total, 1.0))
                pygame.draw.rect(screen, theme.ACCENT,
                                 (theme.MARGIN, py, fill, bar_h), border_radius=6)
            line = f"{done}/{total}   got {dl}   missed {missed}"
            screen.blit(small.render(line, True, theme.TEXT), (theme.MARGIN, py + 26))
            cur = getattr(ev, "title", "")
            if self.job.running and cur:
                screen.blit(small.render(f"…{cur}", True, theme.TEXT_DIM),
                            (theme.MARGIN, py + 50))

        footer_bits = "↑/↓ move   ←/→ change   Enter: Start"
        if self.job.running:
            footer_bits = "C: cancel   (fetch runs in the background)"
        screen.blit(small.render(footer_bits + "   F2/Esc: close", True,
                                 theme.TEXT_DIM), (theme.MARGIN, h - 40))
        if self.status:
            screen.blit(small.render(self.status, True, theme.ACCENT),
                        (theme.MARGIN, h - 68))
