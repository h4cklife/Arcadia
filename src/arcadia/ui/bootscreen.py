"""Animated boot screens (procedural — no image files; sharp at any resolution).

Styles (selectable in F4 Config / ``[ui] boot_style``; ``hacker`` is the default):
  * ``hacker``  — glitchy hacker terminal: CRT power-on, code rain, a scrolling
                  boot log, an RGB-split/slice-glitched title, a typed credit line.
  * ``neon``    — synthwave: gradient sky, striped sun, moving perspective grid,
                  neon-tube title that flickers on, chrome credit line.
  * ``arcade``  — classic 80s arcade: warp starfield, chunky pixel title that drops
                  in letter by letter with colour cycling, HIGH SCORE / INSERT COIN.
  * ``mix``     — "glitchwave": the synthwave world with the hacker glitch title
                  and terminal-typed credit line.
  * ``vector``  — vector phosphor: a wireframe tunnel with phosphor trails, then
                  a beam traces the title as glowing outline letters.
  * ``bios``    — PC power-on self-test (memory count, drive detection), a DOS
                  prompt runs ARCADIA.EXE, the title paints in as ANSI block art.
  * ``hud``     — amber intrusion HUD: radar sweep + blips, hex dump, trace route,
                  decrypt bars, then target brackets lock on and ACCESS GRANTED.
  * ``loader``  — 8-bit tape loader: raster-bar border stripes, LOAD "ARCADIA",
                  the title paints in like a loading picture.
  * ``matrix``  — heavy code rain; the title decodes letter by letter, then the
                  credit decrypts the same way.
  * ``scope``   — oscilloscope: graticule, live waveforms with persistence, the
                  beam scans the title on — SIGNAL LOCKED.
  * ``bbs``     — dial-up: modem AT commands, CONNECT 14400, a box-drawn BBS login
                  (handle + masked password), then ANSI block art.
  * ``terrain`` — cyber terrain: a cyan wireframe landscape flying underneath, a
                  chrome title, a typed credit.
  * ``vhs``     — tape: NO SIGNAL snow, a tracking roll, PLAY ▶ OSD + timestamp,
                  a wobbling colour-bleeding title and a tracking-noise band.
  * ``cracktro``— demoscene intro: copper bars, parallax stars, a bouncing chrome
                  logo and a rainbow sine scroller with greetings.

``BootScreen.render(surface, t)`` draws the frame at time ``t`` seconds. Everything
random is seeded per frame, so a given (style, t) always renders the same image —
handy for previews and tests. Overlays (scanlines, vignette, noise) and glyphs are
pre-rendered once so it stays light enough for a Raspberry Pi 5.
"""

from __future__ import annotations

import math
import random

STYLES = ("hacker", "neon", "arcade", "mix", "vector", "bios", "hud", "loader",
          "matrix", "scope", "bbs", "terrain", "vhs", "cracktro")
STYLE_LABELS = {"hacker": "Hacker terminal", "neon": "Neon synthwave",
                "arcade": "Classic arcade", "mix": "Glitchwave (mix)",
                "vector": "Vector phosphor", "bios": "BIOS / DOS",
                "hud": "Intrusion HUD", "loader": "8-bit tape loader",
                "matrix": "Matrix decode", "scope": "Oscilloscope",
                "bbs": "Dial-up BBS", "terrain": "Cyber terrain",
                "vhs": "VHS tape", "cracktro": "Cracktro (demoscene)"}
# What the owner can pick: a style, a random one each boot, or no boot screen.
CHOICES = (*STYLES, "random", "off")
CHOICE_LABELS = {**STYLE_LABELS, "random": "Random each boot", "off": "Off"}
DEFAULT_STYLE = "hacker"
DURATION = {"hacker": 7.5, "neon": 7.0, "arcade": 7.0, "mix": 7.0,
            "vector": 7.0, "bios": 7.5, "hud": 7.5, "loader": 7.5,
            "matrix": 7.5, "scope": 7.5, "bbs": 8.0, "terrain": 7.0,
            "vhs": 7.0, "cracktro": 8.0}
AMBER = (255, 176, 40)
PHOSPHOR = (110, 255, 200)

GREEN = (40, 255, 90)
GREEN_DIM = (0, 110, 60)
CYAN = (0, 240, 255)
PINK = (255, 40, 200)
YELLOW = (255, 220, 60)

BOOT_LOG = [
    "ARCADIA BIOS v5.3 .......... [ OK ]",
    "probing /dev/coin0 ......... [ OK ]",
    "mounting rom vault ......... [ OK ]",
    "decrypting 1,213 titles .... [ OK ]",
    "patching credit ledger ..... [ OK ]",
    "bypassing firewall ...... ##########  100%",
    "ACCESS GRANTED",
]


def _ease_out(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def _seg(t: float, start: float, end: float) -> float:
    """0..1 progress of ``t`` through [start, end]."""
    if end <= start:
        return 1.0 if t >= end else 0.0
    return max(0.0, min(1.0, (t - start) / (end - start)))


def resolve_style(choice: str, rng: random.Random | None = None) -> str | None:
    """A concrete style for a configured choice (``random`` picks one), or None
    for ``off``."""
    if choice == "off":
        return None
    if choice == "random":
        return (rng or random).choice(STYLES)
    return choice if choice in STYLES else DEFAULT_STYLE


def play_boot(pygame, screen, style: str, title: str = "ARCADIA", fps: int = 60,
              loop: bool = False, next_style=None, on_style=None,
              stop_after: float | None = None, outcome: dict | None = None) -> bool:
    """Play a boot animation on ``screen`` in real time. Any key, deck/joystick
    button or mouse click ends it (after a short grace period so a key still held
    from launching doesn't). With ``loop`` it replays — attract-mode style — until
    then; ``next_style()`` (if given) picks the style for each replay, e.g. a new
    random one. ``on_style(style)`` is called whenever a style starts playing, so
    the caller knows which one was on screen when the button was pressed.
    Returns False if the window was closed. ``stop_after`` (seconds) ends it on a
    timer (used to alternate with the scoreboard); ``outcome["why"]`` then tells
    the caller what ended it: "key", "timeout", "end" or "quit"."""
    if outcome is None:
        outcome = {}
    began = pygame.time.get_ticks()
    boot = BootScreen(pygame, screen.get_size(), style, title=title)
    if on_style is not None:
        on_style(boot.style)
    clock = pygame.time.Clock()
    first = True
    skip_types = {pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN,
                  getattr(pygame, "JOYBUTTONDOWN", -1)}
    pygame.event.clear()
    start = pygame.time.get_ticks()
    while True:
        t = (pygame.time.get_ticks() - start) / 1000
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                outcome["why"] = "quit"
                return False
            if event.type in skip_types and (t > 0.3 or not first):
                pygame.event.clear()
                outcome["why"] = "key"
                return True
        if stop_after is not None and (pygame.time.get_ticks() - began) / 1000 >= stop_after:
            outcome["why"] = "timeout"
            return True
        if boot.done(t):
            if not loop:
                break
            first = False
            if next_style is not None:
                style = next_style() or style
                if style != boot.style:
                    boot = BootScreen(pygame, screen.get_size(), style, title=title)
                    if on_style is not None:
                        on_style(boot.style)
            start = pygame.time.get_ticks()
            continue
        boot.render(screen, t)
        pygame.display.flip()
        clock.tick(fps)
    pygame.event.clear()
    outcome["why"] = "end"
    return True


class BootScreen:
    def __init__(self, pygame, size, style: str = DEFAULT_STYLE,
                 title: str = "ARCADIA", credit: str = "Developed by h4cklife",
                 seed: int = 1337):
        self.pg = pygame
        self.w, self.h = int(size[0]), int(size[1])
        self.style = style if style in STYLES else DEFAULT_STYLE
        self.title = title
        self.credit = credit
        self.seed = seed
        self.duration = DURATION[self.style]
        pygame.font.init()
        s = self.h / 1080
        self.scale = s
        mono = "dejavusansmono"
        self.f_title = pygame.font.SysFont(mono, int(230 * s), bold=True)
        self.f_big = pygame.font.SysFont(mono, int(64 * s), bold=True)
        self.f_mid = pygame.font.SysFont(mono, int(40 * s), bold=True)
        self.f_log = pygame.font.SysFont(mono, int(30 * s))
        self.f_rain = pygame.font.SysFont(mono, int(24 * s), bold=True)
        self.f_pixel = pygame.font.SysFont(mono, 14, bold=True)   # upscaled = chunky
        self._build_overlays()
        self._build_rain()
        self._build_stars()
        self._title_cache: dict = {}
        if self.style in ("neon", "mix"):
            self._build_synth_sky()

    # -- pre-rendered layers ------------------------------------------------------
    def _build_overlays(self) -> None:
        pg, w, h = self.pg, self.w, self.h
        self.scanlines = pg.Surface((w, h), pg.SRCALPHA)
        step = max(2, int(3 * self.scale))
        for y in range(0, h, step):
            pg.draw.line(self.scanlines, (0, 0, 0, 70), (0, y), (w, y))
        small = pg.Surface((64, 36), pg.SRCALPHA)
        for y in range(36):
            for x in range(64):
                d = math.hypot((x - 31.5) / 32, (y - 17.5) / 18)
                small.set_at((x, y), (0, 0, 0, int(max(0, min(1, (d - 0.55) / 0.6)) * 230)))
        self.vignette = pg.transform.smoothscale(small, (w, h))
        if self.style in ("arcade", "bios", "loader", "bbs", "cracktro"):
            self.vignette.set_alpha(110)
        rng = random.Random(self.seed)
        self.noise = []
        for _ in range(4):
            n = pg.Surface((w // 4, h // 4), pg.SRCALPHA)
            for _ in range(1400):
                v = rng.randint(120, 255)
                n.fill((v, v, v, rng.randint(30, 110)),
                       (rng.randrange(w // 4), rng.randrange(h // 4), 2, 1))
            self.noise.append(pg.transform.scale(n, (w, h)))

    def _build_rain(self) -> None:
        pg = self.pg
        chars = "0123456789ABCDEF<>/\\$#*+=%{}[]"
        self.rain_glyphs = []
        for i, shade in enumerate(((180, 255, 200), (0, 200, 90), (0, 120, 50),
                                   (0, 60, 25))):
            self.rain_glyphs.append([self.f_rain.render(c, True, shade) for c in chars])
        rng = random.Random(self.seed + 1)
        cw = self.f_rain.size("0")[0] + 6
        self.rain_cols = [(x, rng.uniform(140, 420) * self.scale, rng.uniform(0, 3),
                           rng.randint(8, 22))
                          for x in range(0, self.w, cw) if rng.random() < 0.55]

    def _build_stars(self) -> None:
        rng = random.Random(self.seed + 2)
        self.stars = [(rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(0.05, 1))
                      for _ in range(420)]

    def _build_synth_sky(self) -> None:
        pg, w, h = self.pg, self.w, self.h
        self.horizon = int(h * 0.62)
        sky = pg.Surface((w, h))
        top, mid, low = (8, 2, 30), (70, 10, 90), (255, 60, 140)
        for y in range(h):
            if y < self.horizon:
                k = y / self.horizon
                c = [int(top[i] + (mid[i] - top[i]) * min(1, k * 1.2)) for i in range(3)]
                if k > 0.6:
                    j = (k - 0.6) / 0.4
                    c = [int(c[i] + (low[i] - c[i]) * j * 0.6) for i in range(3)]
            else:
                c = (12, 0, 24)
            pg.draw.line(sky, c, (0, y), (w, y))
        rng = random.Random(self.seed + 3)
        self.sky_stars = [(rng.randrange(w), rng.randrange(int(self.horizon * 0.8)),
                           rng.random()) for _ in range(160)]
        self.sky = sky
        r = int(h * 0.19)
        sun = pg.Surface((2 * r, 2 * r), pg.SRCALPHA)
        for y in range(2 * r):
            k = y / (2 * r)
            c = (255, int(230 - 170 * k), int(80 + 100 * k))
            half = int(math.sqrt(max(0, r * r - (y - r) ** 2)))
            pg.draw.line(sun, c, (r - half, y), (r + half, y))
        self.sun = sun
        self.sun_r = r

    # -- helpers ------------------------------------------------------------------
    def _glow(self, surf, text_surf, pos, passes=(4, 10), strength=2) -> None:
        """Additive bloom: blurred copies of a text-on-black surface."""
        pg = self.pg
        tw, th = text_surf.get_size()
        if tw < 2 or th < 2:      # e.g. a typed line that is still empty
            return
        for k in passes:
            small = pg.transform.smoothscale(text_surf, (max(1, tw // k), max(1, th // k)))
            blur = pg.transform.smoothscale(small, (tw, th))
            for _ in range(strength):
                surf.blit(blur, pos, special_flags=pg.BLEND_RGB_ADD)

    def _text_on_black(self, font, text, color):
        """Text on an opaque black 24-bit surface (blendable + smooth-scalable)."""
        src = font.render(text, True, color, (0, 0, 0))
        out = self.pg.Surface(src.get_size())
        out.blit(src, (0, 0))
        return out

    def _rng(self, t: float, salt: int = 0) -> random.Random:
        return random.Random(self.seed * 7919 + int(t * 30) * 31 + salt)

    def _glitch_title(self, surf, t, center, colors=(GREEN, (150, 0, 40), (0, 90, 150)),
                      intensity=1.0) -> None:
        """RGB-split + horizontal-slice displacement + occasional tearing."""
        pg = self.pg
        main, red, blue = colors
        key = ("glitch", colors)
        if key not in self._title_cache:
            self._title_cache[key] = (
                *(self._text_on_black(self.f_title, self.title, c) for c in (main, red, blue)),
                self.f_title.render(self.title, True, main))      # solid (alpha) layer
        s_main, s_red, s_blue, s_solid = self._title_cache[key]
        tw, th = s_main.get_size()
        x0, y0 = center[0] - tw // 2, center[1] - th // 2
        rng = self._rng(t, 5)
        spike = rng.random() < 0.18
        amp = intensity * (1.0 if spike else 0.35)
        split = int((6 + 26 * amp) * self.scale)
        surf.blit(s_red, (x0 - split, y0 + rng.randint(-2, 2)), special_flags=pg.BLEND_RGB_ADD)
        surf.blit(s_blue, (x0 + split, y0 + rng.randint(-2, 2)), special_flags=pg.BLEND_RGB_ADD)
        # Main layer in bands, some shifted sideways.
        bands = 9
        bh = th // bands + 1
        for i in range(bands):
            y = i * bh
            if y >= th:
                break
            hh = min(bh, th - y)
            shift = 0
            if rng.random() < 0.35 * amp + 0.05:
                shift = int(rng.uniform(-90, 90) * amp * self.scale)
            surf.blit(s_solid, (x0 + shift, y0 + y), area=pg.Rect(0, y, tw, hh))
        self._glow(surf, s_main, (x0, y0), passes=(6,), strength=1)
        if spike:   # tear: a bright band and a block of noise
            ty = y0 + rng.randint(0, th)
            surf.fill((200, 255, 220), (x0 - 40, ty, tw + 80, max(2, int(4 * self.scale))),
                      special_flags=pg.BLEND_RGB_ADD)

    def _typed(self, text: str, t: float, start: float, cps: float) -> str:
        n = int(max(0.0, t - start) * cps)
        return text[:n]

    def _cursor(self, t: float) -> str:
        return "█" if int(t * 2.5) % 2 == 0 else " "

    def _post(self, surf, t, noise=0.0) -> None:
        pg = self.pg
        if noise > 0:
            layer = self.noise[int(t * 30) % len(self.noise)]
            layer.set_alpha(int(255 * min(1.0, noise)))
            surf.blit(layer, (0, 0))
            layer.set_alpha(None)
        surf.blit(self.scanlines, (0, 0))
        surf.blit(self.vignette, (0, 0))
        # Fade out at the end.
        fade = _seg(t, self.duration - 0.5, self.duration)
        if fade > 0:
            veil = pg.Surface((self.w, self.h))
            veil.set_alpha(int(255 * fade))
            surf.blit(veil, (0, 0))

    def _crt_on(self, surf, t, length=0.5) -> None:
        """CRT power-on over the already-drawn scene: a bright line stretches
        across, then the picture opens vertically behind a fading white flash."""
        pg = self.pg
        if t >= length:
            return
        cx, cy = self.w // 2, self.h // 2
        line_end = 0.16
        if t < line_end:
            k = _ease_out(t / line_end)
            surf.fill((0, 0, 0))
            lw, lh = int(self.w * k), max(2, int(4 * self.scale))
            glow = pg.Surface((lw + 40, lh * 9))
            glow.fill((0, 0, 0))
            glow.fill((120, 255, 190), (20, lh * 4, lw, lh))
            self._glow(surf, glow, (cx - lw // 2 - 20, cy - lh * 4 - lh // 2),
                       passes=(4, 10), strength=2)
            surf.fill((235, 255, 245), (cx - lw // 2, cy - lh // 2, lw, lh))
            return
        k = _ease_out((t - line_end) / (length - line_end))
        hh = max(4, int(self.h * k))
        top = cy - hh // 2
        surf.fill((0, 0, 0), (0, 0, self.w, max(0, top)))
        surf.fill((0, 0, 0), (0, top + hh, self.w, self.h))
        flash = pg.Surface((self.w, hh))
        flash.fill((200, 255, 225))
        flash.set_alpha(int(230 * (1 - k)))
        surf.blit(flash, (0, top))

    # -- public -------------------------------------------------------------------
    def done(self, t: float) -> bool:
        return t >= self.duration

    def render(self, surf, t: float) -> None:
        getattr(self, f"_render_{self.style}")(surf, t)

    # -- styles -------------------------------------------------------------------
    def _render_rain(self, surf, t, alpha_scale=1.0) -> None:
        gh = self.f_rain.get_linesize()
        for x, speed, phase, length in self.rain_cols:
            head = ((t + phase) * speed) % (self.h + length * gh) - length * gh * 0.2
            rng = random.Random(int(x) * 131 + int(t * 12))
            for k in range(length):
                y = head - k * gh
                if y < -gh or y > self.h:
                    continue
                shade = 0 if k == 0 else (1 if k < 3 else (2 if k < length * 0.6 else 3))
                if alpha_scale < 1 and shade < 2:
                    shade += 1
                glyphs = self.rain_glyphs[min(3, shade)]
                surf.blit(glyphs[rng.randrange(len(glyphs))], (x, y))

    def _render_hacker(self, surf, t) -> None:
        pg = self.pg
        surf.fill((0, 6, 2))
        self._render_rain(surf, t, alpha_scale=0.6)
        dim = pg.Surface((self.w, self.h))
        dim.set_alpha(150)
        surf.blit(dim, (0, 0))

        # Boot log (0.5 .. 3.2s), scrolls up as lines arrive.
        lh = self.f_log.get_linesize()
        x, y = int(140 * self.scale), int(120 * self.scale)
        log_t = t - 0.5
        if log_t > 0:
            shown = []
            per_line = 0.36
            for i, line in enumerate(BOOT_LOG):
                lt = log_t - i * per_line
                if lt <= 0:
                    break
                if "####" in line:
                    k = _seg(lt, 0, 0.5)
                    bar = "#" * int(10 * k) + "." * (10 - int(10 * k))
                    line = f"bypassing firewall ...... {bar}  {int(100 * k):3d}%"
                shown.append(line[: int(lt * 90)] if lt < 0.3 else line)
            fade = 1 - _seg(t, 3.4, 3.9)
            for i, line in enumerate(shown):
                color = (255, 60, 80) if line.startswith("ACCESS") else GREEN
                if line.startswith("ACCESS"):
                    color = GREEN if int(t * 8) % 2 else (200, 255, 220)
                s = self.f_log.render("> " + line, True, color)
                s.set_alpha(int(255 * fade))
                surf.blit(s, (x, y + i * lh))
            if fade > 0 and len(shown) < len(BOOT_LOG):
                surf.blit(self.f_log.render(self._cursor(t), True, GREEN),
                          (x, y + len(shown) * lh))

        # Title glitches in (3.4s ->), settles but keeps twitching.
        cx, cy = self.w // 2, int(self.h * 0.42)
        if t >= 3.4:
            intensity = 1.0 - 0.7 * _seg(t, 3.4, 5.0)
            self._glitch_title(surf, t, (cx, cy), intensity=intensity)
            # Credit line typed like a command.
            line = "> " + self._typed(self.credit, t, 4.6, 24)
            if t >= 4.6:
                s = self.f_mid.render(line + self._cursor(t), True, GREEN)
                surf.blit(s, s.get_rect(midtop=(cx, cy + int(150 * self.scale))))
            if t >= 5.9 and int(t * 2) % 2 == 0:
                s = self.f_mid.render("[ PRESS START ]", True, (200, 255, 220))
                surf.blit(s, s.get_rect(center=(cx, int(self.h * 0.86))))
        rng = self._rng(t, 9)
        noise = 0.15 + (0.6 if rng.random() < 0.08 else 0) + 0.5 * (1 - _seg(t, 3.4, 3.8)) * (t > 3.4)
        self._post(surf, t, noise=noise)
        self._crt_on(surf, t)

    def _draw_synth_world(self, surf, t) -> None:
        pg = self.pg
        surf.blit(self.sky, (0, 0))
        for x, y, p in self.sky_stars:
            tw = 0.5 + 0.5 * math.sin(t * 3 + p * 20)
            v = int(120 + 135 * tw * p)
            surf.fill((v, v, min(255, v + 30)), (x, y, 2, 2))
        # Striped sun sinking behind the horizon.
        sx, sy = self.w // 2, self.horizon - int(self.sun_r * 0.12)
        surf.blit(self.sun, (sx - self.sun_r, sy - self.sun_r))
        for i in range(7):   # stripes widen toward the horizon and drift down
            gap = int((3 + i * 3) * self.scale)
            yy = sy - int(self.sun_r * (0.62 - i * 0.11)) + int((t * 18) % (14 * self.scale))
            if yy < self.horizon:
                surf.fill(self.sky.get_at((0, min(self.h - 1, yy))), (sx - self.sun_r, yy,
                                                                     2 * self.sun_r, gap))
        # Perspective grid.
        grid = pg.Surface((self.w, self.h - self.horizon))
        gh = self.h - self.horizon
        vx = self.w // 2
        for i in range(-22, 23):
            pg.draw.line(grid, PINK, (vx + i * int(18 * self.scale), 0),
                         (vx + i * int(260 * self.scale), gh), max(1, int(2 * self.scale)))
        for k in range(14):
            z = ((k + (t * 1.6) % 1) / 14) ** 2.2
            pg.draw.line(grid, PINK, (0, int(z * gh)), (self.w, int(z * gh)),
                         max(1, int(2 * self.scale)))
        surf.blit(grid, (0, self.horizon))
        self._glow(surf, grid, (0, self.horizon), passes=(6,), strength=1)
        surf.fill((255, 150, 220), (0, self.horizon - 1, self.w, max(2, int(3 * self.scale))))

    def _neon_title(self, surf, t, center, on: float) -> None:
        pg = self.pg
        key = "neon"
        if key not in self._title_cache:
            core = self.f_title.render(self.title, True, (255, 150, 235))
            tube = self._text_on_black(self.f_title, self.title, PINK)
            halo = self._text_on_black(self.f_title, self.title, (0, 150, 255))
            self._title_cache[key] = (core, tube, halo)
        core, tube, halo = self._title_cache[key]
        if on <= 0:
            dark = self._text_on_black(self.f_title, self.title, (20, 40, 50))
            surf.blit(dark, dark.get_rect(center=center), special_flags=pg.BLEND_RGB_ADD)
            return
        r = core.get_rect(center=center)
        self._glow(surf, halo, r.topleft, passes=(16, 28), strength=1)
        self._glow(surf, tube, r.topleft, passes=(3, 7), strength=2 if on >= 1 else 1)
        surf.blit(core, r)

    def _chrome_text(self, font, text):
        pg = self.pg
        base = font.render(text, True, (255, 255, 255))
        grad = pg.Surface(base.get_size(), pg.SRCALPHA)
        h = base.get_height()
        for y in range(h):
            k = y / h
            if k < 0.5:
                c = (int(200 + 55 * k), int(220 + 35 * k), 255)
            else:
                c = (int(255 - 80 * (k - 0.5)), int(120 + 60 * (k - 0.5)), int(60 + 100 * (k - 0.5)))
            pg.draw.line(grad, (*c, 255), (0, y), (base.get_width(), y))
        base.blit(grad, (0, 0), special_flags=pg.BLEND_RGBA_MULT)
        return base

    def _render_neon(self, surf, t) -> None:
        self._draw_synth_world(surf, t)
        cx, cy = self.w // 2, int(self.h * 0.20)
        # Ignition flicker 0.8 .. 2.2s, then steady with a rare blink.
        pattern = [0, 1, 0, 0, 1, 1, 0, 1, 0.5, 1]
        if t < 0.8:
            on = 0
        elif t < 2.2:
            on = pattern[int((t - 0.8) / 0.14) % len(pattern)]
        else:
            on = 0.5 if self._rng(t, 3).random() < 0.03 else 1
        self._neon_title(surf, t, (cx, cy), on)
        if t >= 2.6:
            k = _ease_out(_seg(t, 2.6, 3.4))
            chrome = self._chrome_text(self.f_big, self.credit)
            chrome.set_alpha(int(255 * k))
            surf.blit(chrome, chrome.get_rect(center=(cx, cy + int(170 * self.scale)
                                                      + int((1 - k) * 40 * self.scale))))
        if t >= 4.2 and int(t * 2) % 2 == 0:
            s = self.f_mid.render("PRESS START", True, (255, 230, 250))
            self._glow(surf, self._text_on_black(self.f_mid, "PRESS START", PINK),
                       s.get_rect(center=(cx, int(self.h * 0.9))).topleft, passes=(4,))
            surf.blit(s, s.get_rect(center=(cx, int(self.h * 0.9))))
        self._post(surf, t, noise=0.0)

    def _pixel_text(self, text, color, scale):
        s = self.f_pixel.render(text, False, color)
        return self.pg.transform.scale(s, (s.get_width() * scale, s.get_height() * scale))

    def _render_arcade(self, surf, t) -> None:
        pg = self.pg
        surf.fill((0, 0, 8))
        # Warp starfield, accelerating then cruising.
        speed = 0.25 + 1.6 * _ease_out(_seg(t, 0, 1.2)) - 1.2 * _seg(t, 1.2, 2.4)
        cx, cy = self.w // 2, self.h // 2
        for x, y, z0 in self.stars:
            z = min(1.0, (z0 - t * speed * 0.35) % 1 + 0.02)
            px, py = cx + x / z * self.w * 0.25, cy + y / z * self.h * 0.25
            z2 = z + 0.03 * speed
            qx, qy = cx + x / z2 * self.w * 0.25, cy + y / z2 * self.h * 0.25
            if 0 <= px < self.w and 0 <= py < self.h:
                v = int(255 * (1 - z) ** 0.6)
                pg.draw.line(surf, (v, v, min(255, v + 40)), (qx, qy), (px, py),
                             max(1, int(3 * (1 - z) * self.scale)))
        pscale = max(2, int(13 * self.scale))
        # Header like a real cabinet.
        hue = lambda i: [(255, 60, 60), (255, 160, 0), (255, 240, 0), (0, 230, 90),
                         (0, 200, 255), (160, 90, 255), (255, 80, 200)][i % 7]
        top = int(30 * self.scale)
        hs = self._pixel_text("HIGH SCORE", (255, 60, 60), max(2, pscale // 3))
        surf.blit(hs, hs.get_rect(midtop=(cx, top)))
        hv = self._pixel_text("999990", (255, 255, 255), max(2, pscale // 3))
        surf.blit(hv, hv.get_rect(midtop=(cx, top + hs.get_height() + 4)))
        up = self._pixel_text("1UP", (255, 60, 60), max(2, pscale // 3))
        if int(t * 3) % 2 == 0:
            surf.blit(up, (int(80 * self.scale), top))
        surf.blit(self._pixel_text("    00", (255, 255, 255), max(2, pscale // 3)),
                  (int(80 * self.scale), top + up.get_height() + 4))
        # Title letters drop in with a bounce, colour-cycling.
        letters = list(self.title)
        widths = [self._pixel_text(c, (0, 0, 0), pscale).get_width() for c in letters]
        total = sum(widths) + (len(letters) - 1) * int(6 * self.scale)
        x = cx - total // 2
        ty = int(self.h * 0.36)
        for i, c in enumerate(letters):
            start = 1.0 + i * 0.16
            k = _seg(t, start, start + 0.45)
            if k <= 0:
                x += widths[i] + int(6 * self.scale)
                continue
            bounce = abs(math.sin(k * math.pi * 2.2)) * (1 - k) * 160 * self.scale
            y = ty - (1 - _ease_out(k)) * self.h * 0.5 - bounce
            col = hue(i + int(t * 6)) if t > 3.0 else hue(i)
            shadow = self._pixel_text(c, (60, 0, 80), pscale)
            surf.blit(shadow, (x + pscale, y + pscale))
            surf.blit(self._pixel_text(c, col, pscale), (x, y))
            x += widths[i] + int(6 * self.scale)
        if t >= 2.6:
            cr = self._pixel_text(self.credit.upper(), (255, 255, 255), max(2, pscale // 2))
            surf.blit(cr, cr.get_rect(center=(cx, int(self.h * 0.62))))
        if t >= 3.2 and int(t * 2.5) % 2 == 0:
            ic = self._pixel_text("INSERT COIN", (255, 240, 0), max(2, int(pscale * 0.6)))
            surf.blit(ic, ic.get_rect(center=(cx, int(self.h * 0.78))))
        cp = self._pixel_text("(C) 2026 H4CKLIFE", (0, 200, 255), max(2, pscale // 3))
        surf.blit(cp, cp.get_rect(midbottom=(cx, self.h - int(30 * self.scale))))
        self._post(surf, t, noise=0.0)

    def _render_mix(self, surf, t) -> None:
        pg = self.pg
        self._draw_synth_world(surf, t)
        cx, cy = self.w // 2, int(self.h * 0.20)
        if t >= 1.0:
            intensity = 1.0 - 0.6 * _seg(t, 1.0, 3.0)
            self._glitch_title(surf, t, (cx, cy), colors=(CYAN, (150, 0, 110), (60, 0, 150)),
                               intensity=intensity)
        if t >= 2.6:
            line = "> " + self._typed(self.credit, t, 2.6, 22) + self._cursor(t)
            s = self.f_mid.render(line, True, GREEN)
            panel = pg.Surface((s.get_width() + int(40 * self.scale),
                                s.get_height() + int(20 * self.scale)))
            panel.set_alpha(170)
            pr = panel.get_rect(center=(cx, cy + int(175 * self.scale)))
            surf.blit(panel, pr)
            surf.blit(s, s.get_rect(center=pr.center))
        if t >= 4.4 and int(t * 2) % 2 == 0:
            s = self.f_mid.render("[ PRESS START ]", True, (255, 230, 250))
            surf.blit(s, s.get_rect(center=(cx, int(self.h * 0.9))))
        rng = self._rng(t, 11)
        self._post(surf, t, noise=0.08 + (0.5 if rng.random() < 0.07 else 0))
        self._crt_on(surf, t)

    # -- extra helpers ------------------------------------------------------------
    def _outline_text(self, font, text, color, thick=3):
        """Hollow (outline-only) text on black — the vector-monitor look."""
        pg = self.pg
        base = font.render(text, True, color)
        w, h = base.get_width() + 2 * thick, base.get_height() + 2 * thick
        out = pg.Surface((w, h))
        for dx in range(-thick, thick + 1):
            for dy in range(-thick, thick + 1):
                if dx * dx + dy * dy <= thick * thick and (dx or dy):
                    out.blit(base, (thick + dx, thick + dy))
        out.blit(font.render(text, True, (0, 0, 0)), (thick, thick))
        return out

    def _block_cells(self, text):
        """Pixel positions of ``text`` in the tiny pixel font (for block art)."""
        key = ("cells", text)
        if key not in self._title_cache:
            tiny = self.f_pixel.render(text, False, (255, 255, 255), (0, 0, 0))
            cells = [(x, y) for y in range(tiny.get_height())
                     for x in range(tiny.get_width()) if tiny.get_at((x, y))[0] > 127]
            self._title_cache[key] = (cells, tiny.get_width(), tiny.get_height())
        return self._title_cache[key]

    def _project(self, x, y, z, cx, cy, fov):
        z = max(0.05, z)
        return cx + x * fov / z, cy + y * fov / z

    # -- vector phosphor ----------------------------------------------------------
    def _tunnel(self, surf, t, intensity):
        pg = self.pg
        cx, cy = self.w // 2, self.h // 2
        fov = self.h * 0.55
        sides, rings = 8, 10
        rot = t * 0.6
        lw = max(1, int(2 * self.scale))
        col = tuple(int(c * intensity) for c in PHOSPHOR)
        pts_prev = None
        for r in range(rings):
            z = ((r - (t * 2.2) % 1) / rings) * 6 + 0.25
            if z < 0.3:          # behind / at the viewer: skip
                pts_prev = None
                continue
            ring = []
            for k in range(sides):
                a = rot + k * 2 * math.pi / sides + z * 0.15
                ring.append(self._project(math.cos(a) * 1.4, math.sin(a), z, cx, cy, fov))
            fade = max(0.15, min(1.0, 1 - z / 6))
            c = tuple(min(255, int(v * fade)) for v in col)
            pg.draw.lines(surf, c, True, ring, lw)
            if pts_prev is not None:
                for a, b in zip(ring, pts_prev):
                    pg.draw.line(surf, c, a, b, lw)
            pts_prev = ring

    def _render_vector(self, surf, t) -> None:
        pg = self.pg
        surf.fill((0, 0, 0))
        layer = pg.Surface((self.w, self.h))
        tunnel_on = 1 - 0.75 * _seg(t, 2.0, 3.0)
        # Phosphor persistence: older positions, dimmer.
        for k, dim in ((3, 0.18), (2, 0.3), (1, 0.5), (0, 1.0)):
            self._tunnel(layer, max(0, t - k * 0.035), dim * tunnel_on * _seg(t, 0, 0.6))
        surf.blit(layer, (0, 0), special_flags=pg.BLEND_RGB_ADD)
        self._glow(surf, layer, (0, 0), passes=(6,), strength=1)

        cx, cy = self.w // 2, int(self.h * 0.42)
        key = "vector_title"
        if key not in self._title_cache:
            self._title_cache[key] = self._outline_text(self.f_title, self.title, PHOSPHOR,
                                                        max(2, int(4 * self.scale)))
        title = self._title_cache[key]
        if t >= 2.0:
            k = _ease_out(_seg(t, 2.0, 3.4))
            tw, th = title.get_size()
            x0, y0 = cx - tw // 2, cy - th // 2
            jitter = self._rng(t, 21).randint(-1, 1)
            reveal = int(tw * k)
            if reveal > 0:
                surf.blit(title, (x0 + jitter, y0), area=pg.Rect(0, 0, reveal, th),
                          special_flags=pg.BLEND_RGB_ADD)
                self._glow(surf, title, (x0, y0), passes=(4, 10), strength=1)
            if k < 1:   # the drawing beam
                bx = x0 + reveal
                beam = pg.Surface((int(30 * self.scale), th))
                beam.fill((0, 0, 0))
                pg.draw.line(beam, (220, 255, 240), (beam.get_width() // 2, 0),
                             (beam.get_width() // 2, th), max(2, int(3 * self.scale)))
                self._glow(surf, beam, (bx - beam.get_width() // 2, y0), passes=(3, 8))
        if t >= 3.6:
            line = self._typed(self.credit.upper(), t, 3.6, 26)
            s = self._text_on_black(self.f_mid, line, PHOSPHOR)
            r = s.get_rect(midtop=(cx, cy + int(150 * self.scale)))
            surf.blit(s, r, special_flags=pg.BLEND_RGB_ADD)
            self._glow(surf, s, r.topleft, passes=(4,))
        if t >= 5.2 and int(t * 2) % 2 == 0:
            s = self._text_on_black(self.f_mid, "PUSH START", (255, 255, 255))
            r = s.get_rect(center=(cx, int(self.h * 0.85)))
            surf.blit(s, r, special_flags=pg.BLEND_RGB_ADD)
            self._glow(surf, s, r.topleft, passes=(4,))
        self._post(surf, t, noise=0.0)

    # -- BIOS / DOS ---------------------------------------------------------------
    def _render_bios(self, surf, t) -> None:
        pg = self.pg
        grey, white, yellow, cyan = (170, 170, 170), (255, 255, 255), (255, 255, 85), (85, 255, 255)
        surf.fill((0, 0, 0))
        f = self.f_log
        lh = f.get_linesize()
        x0, y0 = int(70 * self.scale), int(60 * self.scale)
        cursor_on = int(t * 3) % 2 == 0
        if t < 0.25:
            self._post(surf, t)
            return
        if t < 3.0:
            mem = int(65536 * _seg(t, 0.6, 1.7)) // 64 * 64
            lines = [
                (0.25, white, f"ARCADIA BIOS v5.3   (C) 2026 {self.credit.split()[-1]}"),
                (0.35, grey, "Main Processor : ARC-64 Turbo @ 4.77 MHz"),
                (0.6, grey, f"Memory Testing : {mem:>6}K " + ("OK" if t >= 1.7 else "")),
                (1.85, grey, "Detecting Primary Master ..... ROM VAULT (1,213 titles)"),
                (2.1, grey, "Detecting Primary Slave  ..... SAVE STATES"),
                (2.3, grey, "Detecting COM1 ............... COIN ACCEPTOR"),
                (2.5, grey, "Detecting LPT1 ............... X-ARCADE DECK"),
            ]
            for i, (start, col, text) in enumerate(lines):
                if t >= start:
                    surf.blit(f.render(text, True, col), (x0, y0 + i * lh * 1.25))
            # Logo box, top right.
            box = ["+--------------+", "|  ARCADIA  64 |", "|  //// ////   |",
                   "+--------------+"]
            for i, row in enumerate(box):
                surf.blit(f.render(row, True, yellow),
                          (self.w - int(420 * self.scale), y0 + i * lh))
            surf.blit(f.render("Press DEL to enter SETUP", True, grey),
                      (x0, self.h - int(90 * self.scale)))
        else:
            # DOS prompt, then ANSI block title painted line by line.
            prompt = "C:\\> " + self._typed("ARCADIA.EXE", t, 3.1, 14)
            if t < 3.95:
                surf.blit(f.render(prompt + ("_" if cursor_on else ""), True, grey), (x0, y0))
            else:
                surf.blit(f.render("C:\\> ARCADIA.EXE", True, grey), (x0, y0))
                cells, cw, ch = self._block_cells(self.title)
                cell = max(4, int(self.w * 0.8 / cw))
                bx = self.w // 2 - cw * cell // 2
                by = int(self.h * 0.40) - ch * cell // 2
                rows_shown = int(ch * _seg(t, 3.95, 4.9))
                cga = [(85, 255, 255), (85, 255, 255), (255, 85, 255), (255, 85, 255),
                       (255, 255, 255), (255, 255, 85), (255, 255, 85), (255, 85, 85)]
                for (x, y) in cells:
                    if y >= rows_shown:
                        continue
                    c = cga[min(len(cga) - 1, y * len(cga) // ch)]
                    shade = tuple(v // 3 for v in c)
                    surf.fill(shade, (bx + x * cell + cell // 3, by + y * cell + cell // 3,
                                      cell, cell))
                    surf.fill(c, (bx + x * cell, by + y * cell, cell - 1, cell - 1))
                if t >= 5.0:
                    s = self.f_mid.render(self.credit, True, cyan)
                    surf.blit(s, s.get_rect(midtop=(self.w // 2, by + ch * cell
                                                    + int(40 * self.scale))))
                if t >= 5.6:
                    s = f.render("Press any key to continue . . ." + ("_" if cursor_on else ""),
                                 True, grey)
                    surf.blit(s, s.get_rect(midtop=(self.w // 2, int(self.h * 0.82))))
        self._post(surf, t, noise=0.0)

    # -- intrusion HUD ------------------------------------------------------------
    def _render_hud(self, surf, t) -> None:
        pg = self.pg
        surf.fill((10, 6, 0))
        amber, dim, red = AMBER, (110, 70, 10), (255, 60, 50)
        lw = max(1, int(2 * self.scale))
        # Faint grid.
        step = int(60 * self.scale)
        for x in range(0, self.w, step):
            pg.draw.line(surf, (28, 18, 4), (x, 0), (x, self.h))
        for y in range(0, self.h, step):
            pg.draw.line(surf, (28, 18, 4), (0, y), (self.w, y))
        cx, cy = self.w // 2, int(self.h * 0.46)
        R = int(self.h * 0.3)
        radar_k = 1 - 0.6 * _seg(t, 3.6, 4.4)
        rc = tuple(int(c * radar_k) for c in amber)
        rd = tuple(int(c * radar_k) for c in dim)
        for k in (1, 2, 3):
            pg.draw.circle(surf, rd, (cx, cy), R * k // 3, lw)
        pg.draw.line(surf, rd, (cx - R, cy), (cx + R, cy), 1)
        pg.draw.line(surf, rd, (cx, cy - R), (cx, cy + R), 1)
        ang = t * 2.4
        for i in range(24):               # fading sweep wedge
            a = ang - i * 0.03
            v = (1 - i / 24) ** 2
            c = tuple(int(x * v * radar_k) for x in amber)
            pg.draw.line(surf, c, (cx, cy), (cx + R * math.cos(a), cy + R * math.sin(a)), lw)
        rng = random.Random(self.seed + 40)
        for _ in range(9):                # blips light up as the sweep passes
            ba, br = rng.uniform(0, 2 * math.pi), rng.uniform(0.2, 0.95) * R
            since = (ang - ba) % (2 * math.pi)
            v = max(0.0, 1 - since / 2.2) * radar_k
            if v > 0:
                pg.draw.circle(surf, tuple(int(x * v) for x in (255, 220, 120)),
                               (int(cx + br * math.cos(ba)), int(cy + br * math.sin(ba))),
                               max(3, int(6 * self.scale)))
        # Left: scrolling hex dump.
        f = self.f_log
        lh = f.get_linesize()
        rng2 = random.Random(self.seed + 41)
        base = int(t * 12)
        for i in range(int(self.h * 0.8 // lh)):
            n = base + i
            r = random.Random(n * 977 + 3)
            row = f"{0x7f3a0000 + n * 16:08X}  " + " ".join(f"{r.randrange(256):02X}"
                                                         for _ in range(6))
            surf.blit(f.render(row, True, dim), (int(30 * self.scale),
                                                 int(80 * self.scale) + i * lh))
        # Right: trace route + decrypt bars.
        xr = self.w - int(520 * self.scale)
        hops = int(t * 2.2)
        surf.blit(f.render("TRACE ROUTE", True, amber), (xr, int(80 * self.scale)))
        for i in range(min(hops, 7)):
            ip = f"{rng2.randint(10, 223)}.{rng2.randint(0, 255)}.{rng2.randint(0, 255)}." \
                 f"{rng2.randint(1, 254)}"
            surf.blit(f.render(f"{i + 1:>2} {ip:<16}{rng2.randint(4, 90):>3}ms", True, dim),
                      (xr, int(80 * self.scale) + (i + 1) * lh))
        for i, name in enumerate(("DECRYPT KEY", "BYPASS ICE", "ROOT SHELL")):
            k = _seg(t, 0.8 + i * 0.7, 2.6 + i * 0.7)
            y = int(self.h * 0.55) + i * lh * 2
            surf.blit(f.render(f"{name}  {int(k * 100):>3}%", True, amber), (xr, y))
            bw = int(440 * self.scale)
            pg.draw.rect(surf, dim, (xr, y + lh, bw, int(10 * self.scale)), 1)
            surf.fill(amber, (xr, y + lh, int(bw * k), int(10 * self.scale)))
        # Target lock on the title.
        if t >= 3.6:
            k = _ease_out(_seg(t, 3.6, 4.3))
            veil = pg.Surface((self.w, self.h))
            veil.set_alpha(int(185 * k))
            surf.blit(veil, (0, 0))
            key = "hud_title"
            if key not in self._title_cache:
                big = self._text_on_black(self.f_title, self.title, amber)
                self._title_cache[key] = pg.transform.smoothscale(
                    big, (int(big.get_width() * 0.72), int(big.get_height() * 0.72)))
            title = self._title_cache[key]
            tr = title.get_rect(center=(cx, cy))
            if k > 0.3:
                surf.blit(title, tr, special_flags=pg.BLEND_RGB_ADD)
                self._glow(surf, title, tr.topleft, passes=(6,), strength=1)
            pad = int((40 + (1 - k) * 380) * self.scale)
            box = tr.inflate(pad * 2, pad)
            arm = int(50 * self.scale)
            bc = red if k < 1 else amber
            w3 = max(2, int(4 * self.scale))
            for (px, py, dx, dy) in ((box.left, box.top, 1, 1), (box.right, box.top, -1, 1),
                                     (box.left, box.bottom, 1, -1),
                                     (box.right, box.bottom, -1, -1)):
                pg.draw.line(surf, bc, (px, py), (px + dx * arm, py), w3)
                pg.draw.line(surf, bc, (px, py), (px, py + dy * arm), w3)
            label = "TARGET ACQUIRED" if t < 4.8 else "ACCESS GRANTED"
            col = red if t < 4.8 else (120, 255, 120)
            if t < 4.8 or int(t * 4) % 2 == 0 or t > 5.6:
                s = self.f_mid.render(label, True, col)
                surf.blit(s, s.get_rect(midbottom=(cx, box.top - int(12 * self.scale))))
            if t >= 5.0:
                s = self.f_mid.render(self.credit, True, amber)
                surf.blit(s, s.get_rect(midtop=(cx, box.bottom + int(18 * self.scale))))
            if t >= 5.8 and int(t * 2) % 2 == 0:
                s = self.f_mid.render("[ PRESS ANY BUTTON ]", True, amber)
                surf.blit(s, s.get_rect(center=(cx, int(self.h * 0.88))))
        self._post(surf, t, noise=0.05)

    # -- 8-bit tape loader --------------------------------------------------------
    def _render_loader(self, surf, t) -> None:
        pg = self.pg
        border, inner, text = (124, 112, 218), (64, 50, 133), (175, 165, 255)
        palette = [(0, 0, 0), (255, 255, 255), (136, 57, 50), (103, 182, 189),
                   (139, 63, 150), (85, 160, 73), (64, 49, 141), (191, 206, 114),
                   (139, 84, 41), (87, 66, 0), (184, 105, 98), (80, 80, 80)]
        loading = 2.4 <= t < 5.0
        if loading:   # raster-bar stripes in the border
            rng = self._rng(t, 50)
            y = 0
            while y < self.h:
                hgt = rng.randint(2, int(26 * self.scale))
                surf.fill(rng.choice(palette), (0, y, self.w, hgt))
                y += hgt
        else:
            surf.fill(border)
        mx, my = int(self.w * 0.09), int(self.h * 0.1)
        surf.fill(inner, (mx, my, self.w - 2 * mx, self.h - 2 * my))
        f = self.f_log
        lh = f.get_linesize()
        x0, y0 = mx + int(30 * self.scale), my + int(30 * self.scale)
        cur = "█" if int(t * 2.5) % 2 == 0 else " "
        lines = ["    **** ARCADIA 64 BASIC V5.3 ****",
                 " 65535 ARCADE BYTES FREE", "", "READY."]
        rows = list(lines)
        if t >= 0.9:
            rows.append('LOAD "ARCADIA",8,1' if t >= 1.9 else
                        self._typed('LOAD "ARCADIA",8,1', t, 0.9, 18))
        if t >= 2.1:
            rows += ["", "SEARCHING FOR ARCADIA"]
        if t >= 2.4:
            rows.append("LOADING")
        if t >= 5.0:
            rows += ["READY.", "RUN"]
        show_title = t >= 2.6
        if not show_title:
            for i, r in enumerate(rows):
                surf.blit(f.render(r, True, text), (x0, y0 + i * lh))
            if t < 2.4:
                surf.blit(f.render(cur, True, text), (x0, y0 + len(rows) * lh))
        else:
            # Loading picture: the title paints in row by row (top-down).
            cells, cw, ch = self._block_cells(self.title)
            cell = max(4, int((self.w - 2 * mx) * 0.78 / cw))
            bx = self.w // 2 - cw * cell // 2
            by = int(self.h * 0.40) - ch * cell // 2
            rows_shown = int(ch * _seg(t, 2.6, 4.8))
            rainbow = [(255, 85, 85), (255, 170, 60), (255, 240, 80), (120, 230, 90),
                       (90, 200, 255), (160, 120, 255), (255, 120, 220)]
            for (x, y) in cells:
                if y < rows_shown:
                    surf.fill(rainbow[(y + int(t * 8)) % len(rainbow)] if t >= 5.0
                              else rainbow[y * len(rainbow) // ch],
                              (bx + x * cell, by + y * cell, cell - 1, cell - 1))
            if y0 and t >= 5.0:
                s = self.f_mid.render(self.credit.upper(), True, (255, 255, 255))
                surf.blit(s, s.get_rect(midtop=(self.w // 2, by + ch * cell
                                                + int(40 * self.scale))))
            if t >= 5.6:
                s = f.render("READY." if int(t * 2) % 2 else "READY. " + cur, True, text)
                surf.blit(s, (x0, self.h - my - int(70 * self.scale)))
            if t >= 5.8 and int(t * 2) % 2 == 0:
                s = self.f_mid.render("PRESS ANY BUTTON", True, (255, 240, 120))
                surf.blit(s, s.get_rect(center=(self.w // 2, int(self.h * 0.74))))
        self._post(surf, t, noise=0.0)

    # -- shared prompt --------------------------------------------------------------
    def _prompt(self, surf, t, start, color, text="PRESS ANY BUTTON", y=0.88) -> None:
        if t >= start and int(t * 2) % 2 == 0:
            s = self.f_mid.render(text, True, color)
            surf.blit(s, s.get_rect(center=(self.w // 2, int(self.h * y))))

    # -- matrix decode ----------------------------------------------------------------
    def _decode_line(self, surf, font, text, t, start, step, center, bright, dim,
                     glow=True) -> None:
        """Characters cycle through random glyphs, locking in left to right."""
        pg = self.pg
        glyphs = "0123456789ABCDEF#$%&*+=<>/\\"
        widths = [font.size(c)[0] for c in text]
        x = center[0] - sum(widths) // 2
        for i, ch in enumerate(text):
            lock = start + i * step
            if t < start - 0.6:
                x += widths[i]
                continue
            if ch == " ":
                x += widths[i]
                continue
            if t < lock:
                rng = random.Random(int(t * 18) * 131 + i * 7 + self.seed)
                c, col = glyphs[rng.randrange(len(glyphs))], dim
            else:
                c = ch
                flash = 1 - _seg(t, lock, lock + 0.25)
                col = tuple(min(255, int(v + (255 - v) * flash)) for v in bright)
            g = self._text_on_black(font, c, col)
            r = g.get_rect(midleft=(x, center[1]))
            surf.blit(g, r, special_flags=pg.BLEND_RGB_ADD)
            if glow and t >= lock:
                self._glow(surf, g, r.topleft, passes=(5,), strength=1)
            x += widths[i]

    def _render_matrix(self, surf, t) -> None:
        pg = self.pg
        surf.fill((0, 3, 0))
        self._render_rain(surf, t * 1.25)
        self._render_rain(surf, t * 0.8 + 7.0, alpha_scale=0.5)
        cx, cy = self.w // 2, int(self.h * 0.42)
        band = pg.Surface((self.w, int(self.h * 0.42)))
        band.set_alpha(int(200 * _seg(t, 0.8, 1.6)))
        surf.blit(band, (0, cy - int(self.h * 0.21)))
        self._decode_line(surf, self.f_title, self.title, t, 1.6, 0.32, (cx, cy),
                          (90, 255, 140), (0, 120, 50))
        self._decode_line(surf, self.f_mid, self.credit, t, 4.3, 0.06,
                          (cx, cy + int(150 * self.scale)), (180, 255, 200), (0, 110, 50),
                          glow=False)
        self._prompt(surf, t, 6.0, (180, 255, 200))
        self._post(surf, t, noise=0.06)

    # -- oscilloscope -----------------------------------------------------------------
    def _render_scope(self, surf, t) -> None:
        pg = self.pg
        green, dimg = (90, 255, 150), (20, 70, 40)
        surf.fill((0, 10, 5))
        gx, gy = int(self.w * 0.1), int(self.h * 0.12)
        gw, gh = self.w - 2 * gx, int(self.h * 0.66)
        for i in range(11):
            x = gx + gw * i // 10
            pg.draw.line(surf, dimg, (x, gy), (x, gy + gh), 1)
        for j in range(9):
            y = gy + gh * j // 8
            pg.draw.line(surf, dimg, (gx, y), (gx + gw, y), 1)
        midy = gy + gh // 2
        for i in range(51):      # minor ticks on the centre axes
            x = gx + gw * i // 50
            pg.draw.line(surf, dimg, (x, midy - 5), (x, midy + 5), 1)
        layer = pg.Surface((self.w, self.h))
        amp = gh * 0.32 * (1 - _seg(t, 2.6, 3.2))
        lw = max(2, int(3 * self.scale))
        for k, dimk in ((2, 0.25), (1, 0.5), (0, 1.0)):
            tt = t - k * 0.04
            freq = 2.0 + 1.5 * math.sin(tt * 0.9)
            pts = []
            for i in range(0, gw + 1, max(2, gw // 320)):
                u = i / gw
                y = (math.sin(2 * math.pi * freq * u + tt * 6)
                     + 0.35 * math.sin(2 * math.pi * freq * 3 * u - tt * 9)) * amp * 0.75
                pts.append((gx + i, midy + y))
            pg.draw.lines(layer, tuple(int(v * dimk) for v in green), False, pts, lw)
        surf.blit(layer, (0, 0), special_flags=pg.BLEND_RGB_ADD)
        self._glow(surf, layer, (0, 0), passes=(5,), strength=1)
        f = self.f_log
        hz = 1.21 + 0.4 * math.sin(t * 0.9)
        surf.blit(f.render("CH1  2.00 V/div   TIME 5 ms/div   TRIG ▲ AUTO", True, green),
                  (gx, gy + gh + int(14 * self.scale)))
        r = f.render(f"FREQ {hz:4.2f} kHz   Vpp {2 * amp / (gh / 8) * 2:4.2f} V", True, green)
        surf.blit(r, r.get_rect(topright=(gx + gw, gy + gh + int(14 * self.scale))))
        if t >= 3.2:
            key = "scope_title"
            if key not in self._title_cache:
                self._title_cache[key] = self._outline_text(self.f_title, self.title, green,
                                                            max(2, int(4 * self.scale)))
            title = self._title_cache[key]
            tw, th = title.get_size()
            x0, y0 = self.w // 2 - tw // 2, midy - th // 2
            k = _ease_out(_seg(t, 3.2, 4.4))
            reveal = int(tw * k)
            if reveal > 0:
                surf.blit(title, (x0, y0), area=pg.Rect(0, 0, reveal, th),
                          special_flags=pg.BLEND_RGB_ADD)
                self._glow(surf, title, (x0, y0), passes=(4, 10), strength=1)
            if k < 1:
                bx = x0 + reveal
                pg.draw.line(surf, (220, 255, 230), (bx, gy), (bx, gy + gh), lw)
        if t >= 4.6:
            s = f.render("SIGNAL LOCKED", True, (220, 255, 230) if int(t * 4) % 2 else green)
            surf.blit(s, s.get_rect(topright=(gx + gw - 10, gy + 10)))
            s = self.f_mid.render(self.credit, True, green)
            surf.blit(s, s.get_rect(midtop=(self.w // 2, gy + gh - int(70 * self.scale))))
        self._prompt(surf, t, 5.8, green, y=0.93)
        self._post(surf, t, noise=0.03)

    # -- dial-up BBS ------------------------------------------------------------------
    def _render_bbs(self, surf, t) -> None:
        pg = self.pg
        grey, white, cyan, yellow, mag = (170, 170, 170), (255, 255, 255), (85, 255, 255), \
            (255, 255, 85), (255, 85, 255)
        surf.fill((0, 0, 0))
        f = self.f_log
        lh = int(f.get_linesize() * 1.15)
        x0, y0 = int(70 * self.scale), int(60 * self.scale)
        handle = self.credit.split()[-1]
        cur = "_" if int(t * 3) % 2 == 0 else " "
        if t < 2.4:
            seq = [(0.1, "ATZ"), (0.35, "OK"), (0.55, "ATDT 1-800-ARCADIA"),
                   (1.1, "RINGING..."), (1.45, "~~~~ handshake ~~~~"),
                   (2.0, "CONNECT 14400/ARQ/V42BIS")]
            for i, (start, line) in enumerate(seq):
                if t < start:
                    break
                if line.startswith("~"):
                    rng = self._rng(t, 70)
                    line = "".join(rng.choice("~^-_=*#%") for _ in range(46))
                    col = (90, 90, 90)
                elif line.startswith("ATDT") or line == "ATZ":
                    line = self._typed(line, t, start, 30)
                    col = white
                else:
                    col = (120, 255, 120) if line.startswith(("OK", "CONNECT")) else grey
                surf.blit(f.render(line, True, col), (x0, y0 + i * lh))
            self._post(surf, t)
            return
        # Box-drawn BBS screen.
        bw = self.w - 2 * x0
        cols = max(20, bw // f.size("─")[0])
        top = "┌" + "─" * (cols - 2) + "┐"
        bot = "└" + "─" * (cols - 2) + "┘"
        surf.blit(f.render(top, True, cyan), (x0, y0))
        rows = int((self.h - 2 * y0) // lh) - 1
        right_x = x0 + f.size(top)[0] - f.size("┐")[0]   # under the ┐ corner
        bar = f.render("│", True, cyan)
        for r in range(1, rows):
            surf.blit(bar, (x0, y0 + r * lh))
            surf.blit(bar, (right_x, y0 + r * lh))
        surf.blit(f.render(bot, True, cyan), (x0, y0 + rows * lh))
        head = f" ARCADIA BBS  ·  node 1  ·  14400 baud  ·  {1213:,} files online "
        hs = f.render(head, True, yellow, (0, 0, 120))
        surf.blit(hs, hs.get_rect(midtop=(self.w // 2, y0)))
        ix = x0 + int(40 * self.scale)
        iy = y0 + lh * 2
        login = [(2.5, "Handle   : ", handle, 14), (3.3, "Password : ", "*" * 8, 18)]
        for i, (start, label, value, cps) in enumerate(login):
            if t >= start:
                typed = self._typed(value, t, start + 0.15, cps)
                done = len(typed) == len(value)
                line = label + typed + ("" if done and t > start + 0.9 else cur)
                surf.blit(f.render(line, True, grey), (ix, iy + i * lh))
        if t >= 4.0:
            surf.blit(f.render(f"Access   : SYSOP  —  welcome back, {handle}", True,
                               (120, 255, 120)), (ix, iy + 2 * lh))
        if t >= 4.2:
            cells, cw, ch = self._block_cells(self.title)
            cell = max(4, int(bw * 0.7 / cw))
            bx = self.w // 2 - cw * cell // 2
            by = int(self.h * 0.52) - ch * cell // 2
            rows_shown = int(ch * _seg(t, 4.2, 5.1))
            palette = [cyan, cyan, mag, mag, white, yellow, yellow, (255, 85, 85)]
            for (x, y) in cells:
                if y < rows_shown:
                    c = palette[min(len(palette) - 1, y * len(palette) // ch)]
                    surf.fill(tuple(v // 3 for v in c), (bx + x * cell + cell // 3,
                                                         by + y * cell + cell // 3, cell, cell))
                    surf.fill(c, (bx + x * cell, by + y * cell, cell - 1, cell - 1))
            if t >= 5.2:
                s = self.f_mid.render(self.credit, True, cyan)
                surf.blit(s, s.get_rect(midtop=(self.w // 2, by + ch * cell
                                                + int(30 * self.scale))))
        self._prompt(surf, t, 5.9, yellow, text="[ PRESS ANY BUTTON ]", y=0.86)
        self._post(surf, t)

    # -- cyber terrain ----------------------------------------------------------------
    def _height(self, x, z):
        return (math.sin(x * 0.9 + z * 0.35) * 0.6 + math.sin(x * 0.37 - z * 0.8) * 0.9
                + math.sin(x * 2.1 + z * 1.3) * 0.18)

    def _render_terrain(self, surf, t) -> None:
        pg = self.pg
        key = "terrain_sky"
        if key not in self._title_cache:
            sky = pg.Surface((self.w, self.h))
            for y in range(self.h):
                k = y / self.h
                pg.draw.line(sky, (int(4 + 10 * k), int(6 + 30 * k), int(20 + 70 * k)),
                             (0, y), (self.w, y))
            self._title_cache[key] = sky
        surf.blit(self._title_cache[key], (0, 0))
        rng = random.Random(self.seed + 80)
        for _ in range(140):
            x, y = rng.randrange(self.w), rng.randrange(int(self.h * 0.45))
            v = int(110 + 120 * (0.5 + 0.5 * math.sin(t * 2 + x)))
            surf.fill((v, v, 255), (x, y, 2, 2))
        layer = pg.Surface((self.w, self.h))
        cx, horizon = self.w // 2, int(self.h * 0.50)
        fov = self.h * 0.9
        cam_h = 2.2
        travel = t * 2.4
        ncols, nrows = 34, 22
        lw = max(1, int(2 * self.scale))
        grid = []
        for r in range(nrows):
            zf = r + 1 - (travel % 1)          # rows glide toward the viewer…
            z = zf * 0.9
            world_z = (r + 1 + math.floor(travel)) * 0.9   # …each keeping its own terrain
            row = []
            for c in range(ncols):
                x = (c - ncols / 2) * 0.8
                hgt = self._height(x * 0.5, world_z * 0.5) * (0.4 + abs(x) * 0.12)
                px = cx + x * fov / (z + 1.5)
                py = horizon + (cam_h - hgt) * fov / (z + 1.5) * 0.55
                row.append((px, py))
            grid.append((z, row))
        for z, row in grid:
            fade = max(0.08, 1 - z / (nrows * 0.9))
            col = (0, int(220 * fade), int(255 * fade))
            pg.draw.lines(layer, col, False, row, lw)
        for c in range(ncols):
            pts = [row[c] for _, row in grid]
            pg.draw.lines(layer, (0, 120, 160), False, pts, 1)
        surf.blit(layer, (0, 0), special_flags=pg.BLEND_RGB_ADD)
        self._glow(surf, layer, (0, 0), passes=(6,), strength=1)
        tcy = int(self.h * 0.20)
        if t >= 1.2:
            k = _ease_out(_seg(t, 1.2, 2.2))
            key2 = "terrain_title"
            if key2 not in self._title_cache:
                self._title_cache[key2] = self._chrome_text(self.f_title, self.title)
            title = self._title_cache[key2]
            w2 = max(2, int(title.get_width() * (0.6 + 0.4 * k)))
            h2 = max(2, int(title.get_height() * (0.6 + 0.4 * k)))
            ts = pg.transform.smoothscale(title, (w2, h2))
            ts.set_alpha(int(255 * k))
            glow = self._text_on_black(self.f_title, self.title, (0, 150, 255))
            gr = glow.get_rect(center=(self.w // 2, tcy))
            if k >= 1:
                self._glow(surf, glow, gr.topleft, passes=(8, 18), strength=1)
            surf.blit(ts, ts.get_rect(center=(self.w // 2, tcy)))
        if t >= 2.8:
            line = "> " + self._typed(self.credit, t, 2.8, 24) + self._cursor(t)
            s = self.f_mid.render(line, True, (140, 230, 255))
            surf.blit(s, s.get_rect(midtop=(self.w // 2, tcy + int(140 * self.scale))))
        self._prompt(surf, t, 4.6, (200, 245, 255), text="[ PRESS ANY BUTTON ]", y=0.43)
        self._post(surf, t)

    # -- VHS --------------------------------------------------------------------------
    def _render_vhs(self, surf, t) -> None:
        pg = self.pg
        if t < 1.1:      # NO SIGNAL snow
            surf.fill((20, 20, 30))
            for i in range(3):
                layer = self.noise[(int(t * 30) + i) % len(self.noise)]
                surf.blit(layer, (0, 0))
            s = self.f_big.render("NO SIGNAL", True, (255, 255, 255))
            box = s.get_rect(center=(self.w // 2, self.h // 2)).inflate(40, 20)
            surf.fill((0, 0, 140), box)
            surf.blit(s, s.get_rect(center=box.center))
            self._post(surf, t)
            return
        surf.fill((8, 6, 24))
        # Gentle colour wash.
        for i in range(6):
            y = int(self.h * (i / 6))
            c = (int(20 + 15 * math.sin(i + t)), 8, int(40 + 25 * math.cos(i * 0.7 + t)))
            surf.fill(c, (0, y, self.w, self.h // 6 + 1))
        roll = _seg(t, 1.1, 1.6)
        yshift = int((1 - _ease_out(roll)) * self.h * 0.6)
        key = "vhs_title"
        if key not in self._title_cache:
            self._title_cache[key] = (
                self.f_title.render(self.title, True, (255, 255, 255)),
                self._text_on_black(self.f_title, self.title, (255, 0, 160)),
                self._text_on_black(self.f_title, self.title, (0, 200, 255)))
        white, magenta, cyan = self._title_cache[key]
        tw, th = white.get_size()
        x0 = self.w // 2 - tw // 2
        y0 = int(self.h * 0.40) - th // 2 + yshift
        surf.blit(magenta, (x0 - int(10 * self.scale), y0), special_flags=pg.BLEND_RGB_ADD)
        surf.blit(cyan, (x0 + int(10 * self.scale), y0), special_flags=pg.BLEND_RGB_ADD)
        bands = 14
        bh = th // bands + 1
        for i in range(bands):    # horizontal wobble per band
            y = i * bh
            if y >= th:
                break
            dx = int(math.sin(t * 7 + i * 0.7) * 6 * self.scale)
            surf.blit(white, (x0 + dx, y0 + y), area=pg.Rect(0, y, tw, min(bh, th - y)))
        # Tracking-noise band drifting down the screen.
        band_y = int((t * 0.25 % 1) * (self.h + 200)) - 100
        band = self.noise[int(t * 30) % len(self.noise)]
        surf.blit(band, (0, band_y), area=pg.Rect(0, band_y, self.w, int(60 * self.scale)))
        surf.fill((90, 90, 110), (0, band_y + int(20 * self.scale), self.w, 2),
                  special_flags=pg.BLEND_RGB_ADD)
        # OSD.
        osd = self.f_big
        if int(t * 1.5) % 2 == 0 or t > 2.5:
            p = osd.render("PLAY ▶", True, (255, 255, 255))
            surf.blit(osd.render("PLAY ▶", True, (0, 0, 0)), (int(70 * self.scale) + 4,
                                                              int(60 * self.scale) + 4))
            surf.blit(p, (int(70 * self.scale), int(60 * self.scale)))
        secs = int(t)
        stamp = f"JAN 01 1987   00:00:{secs:02d}"
        st = self.f_mid.render(stamp, True, (255, 255, 255))
        surf.blit(self.f_mid.render(stamp, True, (0, 0, 0)), (int(70 * self.scale) + 3,
                                                               self.h - int(110 * self.scale) + 3))
        surf.blit(st, (int(70 * self.scale), self.h - int(110 * self.scale)))
        sp = self.f_mid.render("SP", True, (255, 255, 255))
        surf.blit(sp, sp.get_rect(topright=(self.w - int(70 * self.scale), int(70 * self.scale))))
        if t >= 2.4:
            s = self.f_mid.render(self.credit.upper(), True, (255, 255, 255))
            surf.blit(s, s.get_rect(midtop=(self.w // 2, y0 + th + int(20 * self.scale))))
        self._prompt(surf, t, 4.0, (255, 255, 255), y=0.80)
        rng = self._rng(t, 90)
        self._post(surf, t, noise=0.12 + (0.35 if rng.random() < 0.1 else 0))

    # -- cracktro ---------------------------------------------------------------------
    def _render_cracktro(self, surf, t) -> None:
        pg = self.pg
        surf.fill((0, 0, 0))
        rng = random.Random(self.seed + 95)
        for layer_i, (speed, size, v) in enumerate(((60, 1, 90), (140, 2, 160), (300, 3, 255))):
            for _ in range(70):
                x0, y = rng.uniform(0, self.w), rng.uniform(0, self.h)
                x = (x0 - t * speed * self.scale) % self.w
                surf.fill((v, v, v), (x, y, size * 2, size))
        key = "copper"
        if key not in self._title_cache:
            bars = []
            bh = int(46 * self.scale)
            for hue in ((255, 60, 60), (60, 255, 120), (80, 140, 255), (255, 200, 40)):
                bar = pg.Surface((self.w, bh))
                for y in range(bh):
                    k = 1 - abs(y - bh / 2) / (bh / 2)
                    pg.draw.line(bar, tuple(int(c * k) for c in hue), (0, y), (self.w, y))
                bars.append(bar)
            self._title_cache[key] = bars
        bars = self._title_cache[key]
        for i, bar in enumerate(bars):
            y = int(self.h * 0.34 + math.sin(t * 1.8 + i * 0.9) * self.h * 0.16)
            surf.blit(bar, (0, y - bar.get_height() // 2), special_flags=pg.BLEND_RGB_ADD)
        key2 = "crack_logo"
        if key2 not in self._title_cache:
            self._title_cache[key2] = self._chrome_text(self.f_title, self.title)
        logo = self._title_cache[key2]
        k = _ease_out(_seg(t, 0.4, 1.4))
        bounce = abs(math.sin(t * 2.2)) * 40 * self.scale
        ly = int(self.h * 0.30 - bounce - (1 - k) * self.h * 0.5)
        shadow = self.f_title.render(self.title, True, (0, 0, 0))
        surf.blit(shadow, shadow.get_rect(center=(self.w // 2 + 8, ly + 8)))
        surf.blit(logo, logo.get_rect(center=(self.w // 2, ly)))
        sub = self.f_mid.render(self.credit.upper(), True, (255, 255, 255))
        if t >= 1.6:
            surf.blit(sub, sub.get_rect(midtop=(self.w // 2, int(self.h * 0.30)
                                                + int(130 * self.scale))))
        # Sine scroller.
        msg = ("     *** ARCADIA ***  " + self.credit.upper() + "  ***  GREETINGS TO EVERY "
               "ARCADE ROOM, CODER AND HACKER OUT THERE  ***  1,213 GAMES LOADED  ***  "
               "PRESS ANY BUTTON TO ENTER  ***     ")
        f = self.f_big
        cw = f.size("M")[0]
        offset = t * 420 * self.scale
        rainbow = [(255, 70, 70), (255, 160, 40), (255, 240, 60), (90, 240, 90),
                   (60, 200, 255), (140, 110, 255), (255, 90, 220)]
        key3 = "scroll_glyphs"
        if key3 not in self._title_cache:
            self._title_cache[key3] = {}
        cache = self._title_cache[key3]
        base_y = int(self.h * 0.80)
        first = int(offset // cw)
        for i in range(self.w // cw + 2):
            idx = first + i
            ch = msg[idx % len(msg)]
            x = i * cw - (offset % cw)
            y = base_y + math.sin(x * 0.006 + t * 3.5) * 45 * self.scale
            ci = (idx // 2) % len(rainbow)
            g = cache.get((ch, ci))
            if g is None:
                g = cache[(ch, ci)] = f.render(ch, True, rainbow[ci])
            surf.blit(g, (x, y))
        self._post(surf, t)
