"""Idle return to the boot screen (attract mode).

After ``minutes`` with no input on the menu, Arcadia goes back to the looping
boot animation; any button then returns to the menu, as at startup. Games are
never interrupted: a launch blocks the menu loop, and the timer is restarted
when the game exits. Operator screens (F1–F5) also hold it off.
"""

from __future__ import annotations

import time

# Choices offered in F4 Config (minutes; 0 = off).
IDLE_CHOICES = (0, 1, 2, 3, 5, 10, 15, 30)
DEFAULT_MINUTES = 3


def idle_label(minutes: int) -> str:
    if minutes <= 0:
        return "never (off)"
    return f"after {minutes} minute{'s' if minutes != 1 else ''} idle"


def next_choice(current: int, step: int) -> int:
    """Cycle through IDLE_CHOICES (an off-list value snaps to the nearest)."""
    if current in IDLE_CHOICES:
        i = IDLE_CHOICES.index(current)
    else:
        i = min(range(len(IDLE_CHOICES)), key=lambda k: abs(IDLE_CHOICES[k] - current))
    return IDLE_CHOICES[(i + step) % len(IDLE_CHOICES)]


class IdleTimer:
    """Tracks the last input; ``expired()`` once ``minutes`` have passed."""

    def __init__(self, minutes_get, clock=time.monotonic) -> None:
        self._minutes_get = minutes_get     # () -> int, read live (F4 changes apply)
        self._clock = clock
        self._last = clock()

    def poke(self) -> None:
        self._last = self._clock()

    def idle_seconds(self) -> float:
        return self._clock() - self._last

    def expired(self) -> bool:
        minutes = self._minutes_get()
        return minutes > 0 and self.idle_seconds() >= minutes * 60
