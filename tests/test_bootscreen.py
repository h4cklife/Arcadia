"""Boot animations: every style renders, is deterministic, skips, and is configurable."""

from __future__ import annotations

import os
import random

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
pygame = pytest.importorskip("pygame")

from arcadia.common import config as cfgmod  # noqa: E402
from arcadia.ui import bootscreen as bs  # noqa: E402

SIZE = (320, 180)       # small = fast; layout scales with height


@pytest.fixture(scope="module", autouse=True)
def _pg():
    pygame.init()
    yield


@pytest.mark.parametrize("style", bs.STYLES)
def test_every_style_renders_whole_timeline(style):
    screen = bs.BootScreen(pygame, SIZE, style)
    surf = pygame.Surface(SIZE)
    t = 0.0
    while t <= screen.duration + 0.2:      # every phase, incl. empty typed text
        screen.render(surf, t)
        t += 0.1
    assert screen.done(screen.duration)
    assert not screen.done(0.5)


@pytest.mark.parametrize("style", bs.STYLES)
def test_rendering_is_deterministic(style):
    a, b = pygame.Surface(SIZE), pygame.Surface(SIZE)
    bs.BootScreen(pygame, SIZE, style).render(a, 3.7)
    bs.BootScreen(pygame, SIZE, style).render(b, 3.7)
    assert pygame.image.tobytes(a, "RGB") == pygame.image.tobytes(b, "RGB")


def test_frames_change_over_time():
    screen = bs.BootScreen(pygame, SIZE, "hacker")
    a, b = pygame.Surface(SIZE), pygame.Surface(SIZE)
    screen.render(a, 1.0)
    screen.render(b, 4.0)
    assert pygame.image.tobytes(a, "RGB") != pygame.image.tobytes(b, "RGB")


def test_unknown_style_falls_back_to_default():
    assert bs.BootScreen(pygame, SIZE, "nope").style == bs.DEFAULT_STYLE


def test_resolve_style_random_and_off():
    assert bs.resolve_style("off") is None
    assert bs.resolve_style("neon") == "neon"
    assert bs.resolve_style("bogus") == bs.DEFAULT_STYLE
    picks = {bs.resolve_style("random", random.Random(i)) for i in range(60)}
    assert picks <= set(bs.STYLES) and len(picks) > 3


def test_config_choices_match_bootscreen():
    assert tuple(cfgmod.BOOT_CHOICES) == tuple(bs.CHOICES)


# -- player loop ------------------------------------------------------------------
def _scripted(monkeypatch, events_by_call, step_ms=100):
    clock = {"ms": 0}
    calls = {"n": 0}

    def ticks():
        clock["ms"] += step_ms
        return clock["ms"]

    def get(*_a, **_k):
        i = calls["n"]
        calls["n"] += 1
        return events_by_call.get(i, [])

    monkeypatch.setattr(pygame.time, "get_ticks", ticks)
    monkeypatch.setattr(pygame.event, "get", get)
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    class _Clock:
        def tick(self, fps=0):
            return 0

    monkeypatch.setattr(pygame.time, "Clock", _Clock)
    return calls


def test_play_boot_skips_on_key_after_grace(monkeypatch):
    screen = pygame.Surface(SIZE)
    key = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE)
    calls = _scripted(monkeypatch, {0: [key], 6: [key]})   # first one is too early
    assert bs.play_boot(pygame, screen, "hacker") is True
    assert calls["n"] == 7          # stopped at the second key, not at the first


def test_play_boot_runs_to_end_and_handles_quit(monkeypatch):
    screen = pygame.Surface(SIZE)
    calls = _scripted(monkeypatch, {}, step_ms=500)
    assert bs.play_boot(pygame, screen, "arcade") is True
    assert calls["n"] >= int(bs.DURATION["arcade"] / 0.5)
    _scripted(monkeypatch, {2: [pygame.event.Event(pygame.QUIT)]})
    assert bs.play_boot(pygame, screen, "neon") is False


# -- persisting the choice into arcadia.toml --------------------------------------
def test_set_ui_value_replaces_in_place_keeping_comments(tmp_path):
    p = tmp_path / "arcadia.toml"
    p.write_text('[general]\ntitle = "X"\n\n[ui]\n# keep me\nfullscreen_mode = "borderless"\n'
                 'boot_style = "hacker"   # the animation\n\n[credits]\nmode = "c"\n')
    cfgmod.set_ui_value(p, "boot_style", "neon")
    text = p.read_text()
    assert 'boot_style = "neon"   # the animation' in text
    assert "# keep me" in text and '[credits]\nmode = "c"' in text


def test_set_ui_value_adds_key_or_table(tmp_path):
    p = tmp_path / "a.toml"
    p.write_text('[ui]\nfullscreen_mode = "borderless"\n\n[credits]\nmode = "c"\n')
    cfgmod.set_ui_value(p, "boot_style", "bios")
    assert p.read_text().index('boot_style = "bios"') < p.read_text().index("[credits]")
    q = tmp_path / "b.toml"
    q.write_text('[general]\ntitle = "X"\n')
    cfgmod.set_ui_value(q, "boot_style", "off")
    assert q.read_text().endswith('[ui]\nboot_style = "off"\n')


def test_config_loads_and_validates_boot_style(tmp_path):
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "arcadia.toml").write_text('[ui]\nboot_style = "HUD"\n')
    assert cfgmod.load(root=root).boot_style == "hud"
    (root / "config" / "arcadia.toml").write_text('[ui]\nboot_style = "nonsense"\n')
    assert cfgmod.load(root=root).boot_style == "hacker"


# -- loop until a button (attract mode) -------------------------------------------
def test_play_boot_loop_replays_until_key_and_switches_style(monkeypatch):
    screen = pygame.Surface(SIZE)
    key = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1)
    # 0.5 s per call: the 7 s animation ends after ~15 calls; key at call 40.
    calls = _scripted(monkeypatch, {40: [key]}, step_ms=500)
    styles = iter(["neon", "bios", "hud", "vector"])
    picked = []

    def nxt():
        s = next(styles)
        picked.append(s)
        return s

    assert bs.play_boot(pygame, screen, "arcade", loop=True, next_style=nxt) is True
    assert calls["n"] == 41                 # kept replaying past the end
    assert picked[:2] == ["neon", "bios"]   # a new style for each replay


def test_play_boot_loop_key_right_after_restart_counts(monkeypatch):
    # The 0.3 s grace only applies to the very first play, not to replays.
    screen = pygame.Surface(SIZE)
    key = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE)
    calls = _scripted(monkeypatch, {16: [key]}, step_ms=500)
    assert bs.play_boot(pygame, screen, "neon", loop=True) is True
    assert calls["n"] == 17


def test_set_ui_value_writes_booleans_and_config_reads_them(tmp_path):
    (tmp_path / "config").mkdir()
    p = tmp_path / "config" / "arcadia.toml"
    p.write_text('[ui]\nboot_loop = true   # replay\n')
    cfgmod.set_ui_value(p, "boot_loop", False)
    assert "boot_loop = false   # replay" in p.read_text()
    assert cfgmod.load(root=tmp_path).boot_loop is False
    p.write_text("[ui]\n")
    assert cfgmod.load(root=tmp_path).boot_loop is True      # default: loop
