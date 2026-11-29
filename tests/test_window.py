"""Tests for the pure window-mode helpers (no display needed)."""

from __future__ import annotations

import types

from arcadia.ui import window


# A stand-in for the pygame module: only the flag constants the helpers read.
FAKE_PYGAME = types.SimpleNamespace(NOFRAME=0x20, FULLSCREEN=0x80, RESIZABLE=0x10)


def test_resolve_mode_windowed_shortcut_wins():
    assert window.resolve_mode("borderless", windowed=True) == "windowed"


def test_resolve_mode_cli_over_config():
    assert window.resolve_mode("exclusive", cli_mode="windowed") == "windowed"
    assert window.resolve_mode("windowed", cli_mode="borderless") == "borderless"


def test_resolve_mode_uses_config_when_no_cli():
    assert window.resolve_mode("exclusive") == "exclusive"


def test_resolve_mode_defaults_and_rejects_garbage():
    assert window.resolve_mode(None) == "borderless"
    assert window.resolve_mode("nonsense") == "borderless"


def test_flags_for_each_mode():
    assert window.flags_for("borderless", FAKE_PYGAME) == FAKE_PYGAME.NOFRAME
    assert window.flags_for("exclusive", FAKE_PYGAME) == FAKE_PYGAME.FULLSCREEN
    assert window.flags_for("windowed", FAKE_PYGAME) == 0


def test_size_for_fullscreen_uses_display():
    assert window.size_for("borderless", (1920, 1080), (1280, 720)) == (1920, 1080)
    assert window.size_for("exclusive", (2560, 1440), (1280, 720)) == (2560, 1440)


def test_size_for_windowed_uses_configured():
    assert window.size_for("windowed", (1920, 1080), (1024, 768)) == (1024, 768)


def test_size_for_fullscreen_falls_back_without_display():
    # No display size discoverable -> use the configured window size.
    assert window.size_for("borderless", None, (1280, 720)) == (1280, 720)


def _fake_pygame_displays(sizes):
    return types.SimpleNamespace(
        NOFRAME=0x20, FULLSCREEN=0x80, RESIZABLE=0x10,
        display=types.SimpleNamespace(
            get_num_displays=lambda: len(sizes),
            get_desktop_sizes=lambda: list(sizes),
        ),
    )


def test_clamp_display_in_and_out_of_range():
    pg = _fake_pygame_displays([(3440, 1440), (1080, 1920), (1366, 768)])
    assert window.clamp_display(pg, 0) == 0
    assert window.clamp_display(pg, 2) == 2
    assert window.clamp_display(pg, 5) == 0    # past the end -> 0
    assert window.clamp_display(pg, -1) == 0   # negative -> 0


def test_clamp_display_handles_missing_api():
    pg = types.SimpleNamespace(display=types.SimpleNamespace())  # no get_num_displays
    assert window.clamp_display(pg, 3) == 0


def test_display_size_picks_the_indexed_monitor():
    pg = _fake_pygame_displays([(3440, 1440), (1080, 1920), (1366, 768)])
    assert window.display_size(pg, 0) == (3440, 1440)
    assert window.display_size(pg, 1) == (1080, 1920)
    # Out-of-range index falls back to the first display.
    assert window.display_size(pg, 9) == (3440, 1440)


def test_apply_targets_the_requested_display():
    calls = {}
    sizes = [(3440, 1440), (1080, 1920), (1366, 768)]
    pg = _fake_pygame_displays(sizes)
    pg.display.set_mode = lambda size, flags, display=0: calls.update(
        size=size, flags=flags, display=display) or "surface"
    out = window.apply(pg, "exclusive", (1280, 720), display_index=1)
    assert out == "surface"
    # Sized to monitor 1 and placed on display 1.
    assert calls == {"size": (1080, 1920), "flags": pg.FULLSCREEN, "display": 1}


def _fake_pg_for_raise(get_surface, set_mode):
    grab = []
    return types.SimpleNamespace(
        NOFRAME=0x20, FULLSCREEN=0x80,
        display=types.SimpleNamespace(get_surface=get_surface, set_mode=set_mode,
                                      get_num_displays=lambda: 1,
                                      get_desktop_sizes=lambda: [(1920, 1080)]),
        event=types.SimpleNamespace(pump=lambda: None,
                                    set_grab=lambda v: grab.append(v)),
        time=types.SimpleNamespace(delay=lambda ms: None),
    ), grab


def test_raise_to_front_is_safe_with_no_surface():
    # No display surface (headless) -> must not raise.
    pg, grab = _fake_pg_for_raise(lambda: None, lambda *a, **k: None)
    window.raise_to_front(pg)
    assert grab[-1] is False  # input grab always left released


class _SurfaceWithSurfaceFlags:
    """A display surface whose get_flags() carries SURFACE flags (PREALLOC etc.)."""

    def __init__(self, size=(1280, 720), flags=0x1000022):
        self._size, self._flags = size, flags

    def get_size(self): return self._size
    def get_flags(self): return self._flags


def _capture_set_mode(calls):
    def set_mode(size, flags, display=0):
        calls.update(size=size, flags=flags, display=display)
    return set_mode


def test_raise_to_front_reapplies_mode_flags_not_surface_flags():
    # Regression (2026-11-17): passing surface.get_flags() (0x1000022, incl.
    # PREALLOC) back to set_mode left pygame drawing into a detached surface on
    # X11 -> menu took input but the screen froze after a ROM, then segfaulted.
    calls = {}
    pg, grab = _fake_pg_for_raise(lambda: _SurfaceWithSurfaceFlags(),
                                  _capture_set_mode(calls))
    window.raise_to_front(pg, 0, "borderless")
    assert calls["flags"] == pg.NOFRAME          # the mode's flags, nothing else
    assert calls["size"] == (1920, 1080)         # borderless = the display's size
    assert grab[-1] is False                     # grab released at the end


def test_raise_to_front_exclusive_uses_fullscreen_flag():
    calls = {}
    pg, _ = _fake_pg_for_raise(lambda: _SurfaceWithSurfaceFlags(),
                               _capture_set_mode(calls))
    window.raise_to_front(pg, 0, "exclusive")
    assert calls == {"size": (1920, 1080), "flags": pg.FULLSCREEN, "display": 0}


def test_raise_to_front_windowed_keeps_current_size():
    # F11 windowed: re-map at the window's own size, with no fullscreen flags.
    calls = {}
    pg, _ = _fake_pg_for_raise(lambda: _SurfaceWithSurfaceFlags(size=(1280, 720)),
                               _capture_set_mode(calls))
    window.raise_to_front(pg, 0, "windowed")
    assert calls["size"] == (1280, 720) and calls["flags"] == 0


def test_raise_to_front_unknown_mode_falls_back_to_borderless():
    calls = {}
    pg, _ = _fake_pg_for_raise(lambda: _SurfaceWithSurfaceFlags(),
                               _capture_set_mode(calls))
    window.raise_to_front(pg, 0, "nonsense")
    assert calls["flags"] == pg.NOFRAME


def test_raise_to_front_never_touches_pygame_sdl2(monkeypatch):
    # pygame._sdl2's Window.from_display_module() leaves a dangling pointer in
    # the SDL window (segfaults). raise_to_front swallows errors, so record any
    # import attempt instead of raising.
    import builtins
    real_import = builtins.__import__
    attempts = []

    def guarded(name, *a, **k):
        if name.startswith("pygame._sdl2"):
            attempts.append(name)
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", guarded)
    monkeypatch.setattr(window, "is_wsl", lambda: False)   # take the X11 path
    activated = []
    monkeypatch.setattr(window, "_x11_activate_self", lambda pg: activated.append(pg))
    pg, _ = _fake_pg_for_raise(lambda: _SurfaceWithSurfaceFlags(),
                               _capture_set_mode({}))
    window.raise_to_front(pg, 0, "borderless")
    assert attempts == []
    assert activated == [pg]   # X11 focus still requested via xdotool/wmctrl


def test_display_is_framebuffer():
    def pg_with(flags, prealloc=0x01000000):
        ns = types.SimpleNamespace(
            display=types.SimpleNamespace(
                get_surface=lambda: _SurfaceWithSurfaceFlags(flags=flags)))
        if prealloc is not None:
            ns.PREALLOC = prealloc
        return ns

    assert window.display_is_framebuffer(pg_with(0x1000022)) is True
    assert window.display_is_framebuffer(pg_with(0x22)) is False   # detached
    assert window.display_is_framebuffer(pg_with(0x22, prealloc=None)) is None
    headless = types.SimpleNamespace(
        PREALLOC=0x01000000,
        display=types.SimpleNamespace(get_surface=lambda: None))
    assert window.display_is_framebuffer(headless) is None


def test_raise_to_front_swallows_errors():
    # A window-manager failure inside set_mode must never crash the UI.
    def boom(*a, **k):
        raise RuntimeError("wm said no")

    pg, _ = _fake_pg_for_raise(boom, boom)
    window.raise_to_front(pg)  # no exception = pass
