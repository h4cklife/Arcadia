"""Hold-to-scroll: while Up or Down is held, repeat it so menus keep moving.

Only the navigation keys repeat (not Select / Back / coin…), so holding a button
never launches a game twice. The main loop feeds it real key presses/releases and
posts the repeats it hands back as ordinary KEYDOWN events (marked ``arcadia_repeat``)
so every screen handles them exactly like a press.
"""
from __future__ import annotations

DELAY = 0.35        # seconds held before the first repeat
INTERVAL = 0.07     # seconds between repeats (~14 rows a second)


class KeyRepeater:
    def __init__(self, delay: float = DELAY, interval: float = INTERVAL):
        self.delay = delay
        self.interval = interval
        self._held: dict | None = None      # {"key", "unicode", "scancode", "next"}

    def press(self, key: int, now: float, unicode: str = "", scancode: int = 0) -> None:
        """A navigation key went down: start (or restart) its repeat clock."""
        self._held = {"key": key, "unicode": unicode, "scancode": scancode,
                      "next": now + self.delay}

    def release(self, key: int) -> None:
        if self._held is not None and self._held["key"] == key:
            self._held = None

    def reset(self) -> None:
        """Forget any held key (a game launched, a screen changed, focus lost)."""
        self._held = None

    @property
    def held(self) -> int | None:
        return None if self._held is None else self._held["key"]

    def due(self, now: float, max_burst: int = 3) -> list[dict]:
        """Repeats owed by ``now`` (at most ``max_burst`` if a frame ran long), as
        KEYDOWN attribute dicts."""
        h = self._held
        out: list[dict] = []
        if h is None:
            return out
        while now >= h["next"] and len(out) < max_burst:
            out.append({"key": h["key"], "unicode": h["unicode"], "mod": 0,
                        "scancode": h["scancode"], "arcadia_repeat": True})
            h["next"] += self.interval
        if now >= h["next"]:                 # fell far behind: don't burst-catch-up
            h["next"] = now + self.interval
        return out
