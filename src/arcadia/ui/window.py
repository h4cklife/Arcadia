"""Window mode helpers for the pygame front-end.

Three modes:
  * ``borderless`` — a frameless window sized to one display: the Chrome-F11
    look. No video-mode switch, alt-tab friendly, and the safest choice under
    WSLg (which rejects a mismatched *exclusive* fullscreen).
  * ``exclusive`` — a real ``pygame.FULLSCREEN`` video-mode switch on one display.
  * ``windowed`` — an ordinary fixed-size window.

On a multi-monitor setup we target a specific display with ``set_mode(...,
display=idx)`` and size the surface to *that* display, so fullscreen fits one
monitor instead of straddling several. ``display_index`` comes from
``[ui] display_index`` (default 0) and is clamped to what actually exists.

Everything here avoids ``pygame._sdl2`` on purpose: those window objects segfault
under WSLg's compositor and corrupt pygame's window state on X11. "Raise to front"
re-applies the current display mode with its real mode flags (a plain, crash-safe
SDL path), then on X11 asks the window manager for keyboard focus via
xdotool/wmctrl.

The flag/size/mode decisions are pure functions so they can be unit-tested
without a display; the ``apply``/``raise_to_front`` helpers wrap pygame and are
deliberately thin and best-effort.
"""

from __future__ import annotations

import shutil
import subprocess

from ..common.emulators import is_wsl

MODES = ("borderless", "exclusive", "windowed")
DEFAULT_MODE = "borderless"
DEFAULT_WINDOW_SIZE = (1280, 720)


def resolve_mode(configured: str | None, *, windowed: bool = False,
                 cli_mode: str | None = None) -> str:
    """Pick the window mode. CLI wins over config; ``--windowed`` is a shortcut.

    Unknown values fall back to the default (borderless) so a typo in config
    never leaves the cabinet in a broken state.
    """
    if windowed:
        return "windowed"
    for choice in (cli_mode, configured):
        if choice and choice in MODES:
            return choice
    return DEFAULT_MODE


def flags_for(mode: str, pygame) -> int:
    """pygame display flags for a mode."""
    if mode == "borderless":
        return pygame.NOFRAME
    if mode == "exclusive":
        return pygame.FULLSCREEN
    return 0  # windowed: fixed-size (the layout assumes a steady canvas)


def size_for(mode: str, display_size, window_size) -> tuple[int, int]:
    """Target surface size: the target display for fullscreen modes, else config."""
    if mode in ("borderless", "exclusive") and display_size:
        return (int(display_size[0]), int(display_size[1]))
    return (int(window_size[0]), int(window_size[1]))


def clamp_display(pygame, index: int) -> int:
    """Clamp a display index to the connected monitors (fall back to 0)."""
    try:
        count = int(pygame.display.get_num_displays())
    except Exception:  # noqa: BLE001 - older SDL / headless
        count = 1
    if count <= 0:
        count = 1
    if index is None or index < 0 or index >= count:
        return 0
    return index


def display_size(pygame, index: int = 0) -> tuple[int, int] | None:
    """Size of a specific display, or None if it can't be determined."""
    try:
        sizes = pygame.display.get_desktop_sizes()
        if sizes and 0 <= index < len(sizes):
            return sizes[index]
        if sizes:
            return sizes[0]
    except Exception:  # noqa: BLE001 - older SDL / headless
        pass
    try:
        info = pygame.display.Info()
        if info.current_w > 0 and info.current_h > 0:
            return (info.current_w, info.current_h)
    except Exception:  # noqa: BLE001
        pass
    return None


def _set_mode(pygame, size, flags, index):
    """set_mode on a specific display, tolerating older pygame without the kwarg."""
    try:
        return pygame.display.set_mode(size, flags, display=index)
    except TypeError:  # pragma: no cover - very old pygame
        return pygame.display.set_mode(size, flags)


def apply(pygame, mode: str, window_size=DEFAULT_WINDOW_SIZE, display_index: int = 0):
    """Create (or recreate) the display for ``mode`` on ``display_index``.

    Fullscreen modes are sized to the target monitor and placed on it, so on a
    multi-head desktop the window fills that one screen rather than spanning all.
    """
    idx = clamp_display(pygame, display_index)
    size = size_for(mode, display_size(pygame, idx), window_size)
    return _set_mode(pygame, size, flags_for(mode, pygame), idx)


def _x11_activate_self(pygame) -> None:
    """Force the WM to give keyboard focus to our own X11 window (best effort).

    SDL's SetWindowInputFocus is often ignored by X11 focus-stealing prevention,
    so we ask the window manager directly, by our real window id, using whichever
    of xdotool/wmctrl is installed. No-op if neither is present.
    """
    try:
        info = pygame.display.get_wm_info()
    except Exception:  # noqa: BLE001 - non-X11 / headless
        return
    wid = info.get("window") if isinstance(info, dict) else None
    if not wid:
        return
    tools = (
        ("xdotool", ["windowactivate", "--sync", str(int(wid))]),
        ("wmctrl", ["-i", "-a", f"0x{int(wid):08x}"]),
    )
    for name, args in tools:
        path = shutil.which(name)
        if not path:
            continue
        try:
            subprocess.run([path, *args], timeout=3,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except Exception:  # noqa: BLE001 - tool failed; try the next / give up
            continue


def display_is_framebuffer(pygame) -> bool | None:
    """True if the display surface is still the window's own framebuffer.

    A healthy SDL window surface carries ``PREALLOC``. If it is lost, pygame is
    drawing into a detached surface: input still works but the screen freezes
    (the post-ROM "menu stops responding" bug). ``None`` = can't tell (headless,
    or a pygame without the constant).
    """
    prealloc = getattr(pygame, "PREALLOC", None)
    try:
        surf = pygame.display.get_surface()
    except Exception:  # noqa: BLE001
        return None
    if prealloc is None or surf is None:
        return None
    return bool(surf.get_flags() & prealloc)


def raise_to_front(pygame, display_index: int = 0,
                   mode: str = DEFAULT_MODE) -> None:
    """Re-take the screen + KEYBOARD focus after an emulator/browser subprocess exits.

    ``mode`` is the window mode currently in use (borderless/exclusive/windowed).
    The window is re-mapped with that mode's *display* flags. Never pass
    ``surface.get_flags()`` back to ``set_mode``: those are *surface* flags
    (e.g. PREALLOC), and on X11 they leave pygame drawing into a detached surface,
    so the menu reacts to input but the screen never updates (and can segfault).

    Deliberately avoids ``pygame._sdl2``: ``Window.from_display_module()`` leaves a
    pointer to a temporary Python object inside the SDL window, which dangles once
    that object is freed (segfaults on WSLg, heap corruption on X11).
    All best-effort / crash-safe.
    """
    # 1) Re-map the window on the right display (also un-minimizes it), using the
    #    real mode flags and keeping the current size (matters for windowed).
    try:
        surf = pygame.display.get_surface()
        if surf is not None:
            idx = clamp_display(pygame, display_index)
            mode = mode if mode in MODES else DEFAULT_MODE
            size = size_for(mode, display_size(pygame, idx), surf.get_size())
            _set_mode(pygame, size, flags_for(mode, pygame), idx)
    except Exception:  # noqa: BLE001
        pass

    # 2) On X11 the window manager often returns keyboard focus to the TERMINAL
    #    that launched Arcadia. Force-activate our own X window via
    #    xdotool/wmctrl, which use _NET_ACTIVE_WINDOW — a request the WM honors.
    if not is_wsl():
        _x11_activate_self(pygame)

    # 3) Cross-platform nudge: briefly toggling the input grab makes SDL
    #    reacquire focus on window managers that don't hand it back by themselves.
    try:
        pygame.event.set_grab(True)
        pygame.event.pump()
        pygame.event.set_grab(False)
    except Exception:  # noqa: BLE001
        pass

    # 4) Pump a few frames so the WM's focus-in is processed before we read keys.
    try:
        for _ in range(8):
            pygame.event.pump()
            pygame.time.delay(10)
    except Exception:  # noqa: BLE001
        pass
