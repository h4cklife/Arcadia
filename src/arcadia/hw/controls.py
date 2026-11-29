"""Input abstraction: raw inputs -> logical actions.

Phase 1 implements the keyboard path (also the dev fallback). The USB arcade
deck's joystick/button mapping is layered on in Phase 5 without changing the
``Action`` vocabulary the UI and SDK consume.
"""

from __future__ import annotations

import enum
import tomllib
from pathlib import Path


class Action(str, enum.Enum):
    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    SELECT = "select"
    BACK = "back"
    INSERT_COIN = "insert_coin"
    SEARCH = "search"
    QUIT = "quit"
    FAVORITE = "favorite"


# Default keyboard map by pygame key *name* (K_ prefix dropped, lower-cased).
_DEFAULT_KEYMAP = {
    "up": Action.UP,
    "down": Action.DOWN,
    "left": Action.LEFT,
    "right": Action.RIGHT,
    "return": Action.SELECT,
    "escape": Action.BACK,
    "c": Action.INSERT_COIN,
    "/": Action.SEARCH,
    "q": Action.QUIT,
    "space": Action.FAVORITE,   # the X-Arcade's P1 B3 also sends space
}


# Order actions are shown in the Controls screen.
ACTION_ORDER = (
    Action.UP, Action.DOWN, Action.LEFT, Action.RIGHT,
    Action.SELECT, Action.BACK, Action.SEARCH, Action.FAVORITE,
    Action.INSERT_COIN, Action.QUIT,
)

# Human labels for the Controls screen.
ACTION_LABELS = {
    Action.UP: "Move up",
    Action.DOWN: "Move down",
    Action.LEFT: "Previous section",
    Action.RIGHT: "Next section",
    Action.SELECT: "Select / play",
    Action.BACK: "Back / cancel",
    Action.SEARCH: "Search",
    Action.INSERT_COIN: "Insert coin (dev)",
    Action.QUIT: "Quit",
    Action.FAVORITE: "Heart / unheart game",
}


def default_key_for(action: Action) -> str | None:
    """The built-in default key for an action (used by 'reset to default')."""
    for key, act in _DEFAULT_KEYMAP.items():
        if act == action:
            return key
    return None


class KeyboardControls:
    """Resolve a pygame key name to an :class:`Action` (and rebind them)."""

    def __init__(self, keymap: dict[str, Action] | None = None):
        self.keymap = keymap or dict(_DEFAULT_KEYMAP)

    def action_for_key(self, key_name: str) -> Action | None:
        return self.keymap.get(key_name.lower())

    def key_for_action(self, action: Action) -> str | None:
        """Reverse lookup: the (first) key bound to an action, or None."""
        for key, act in self.keymap.items():
            if act == action:
                return key
        return None

    def rebind(self, action: Action, key_name: str) -> tuple[bool, str]:
        """Bind ``key_name`` to ``action`` (one key -> one action).

        Removes the action's previous key and steals the key from any other
        action. Returns ``(changed, message)``.
        """
        key_name = key_name.lower().strip()
        if not key_name:
            return False, "no key given"
        stolen_from = self.keymap.get(key_name)
        # Drop the action's old binding(s).
        for key in [k for k, a in self.keymap.items() if a == action]:
            del self.keymap[key]
        self.keymap[key_name] = action
        if stolen_from and stolen_from != action:
            return True, f"'{key_name}' reassigned from {stolen_from.value}"
        return True, f"'{key_name}' bound to {action.value}"

    def to_keyboard_table(self) -> dict[str, str]:
        """``{action_value: key_name}`` for saving to TOML, in action order."""
        table: dict[str, str] = {}
        for action in ACTION_ORDER:
            key = self.key_for_action(action)
            if key:
                table[action.value] = key
        return table

    def save(self, path: str | Path) -> None:
        """Write the keyboard map back to a ``[keyboard]`` TOML section."""
        lines = ["# Arcade-deck / keyboard control map (written by Arcadia).",
                 "# input -> logical action; keyboard names are pygame key names.",
                 "", "[keyboard]"]
        for action_value, key in self.to_keyboard_table().items():
            lines.append(f'{action_value} = "{key}"')
        Path(path).write_text("\n".join(lines) + "\n")

    @classmethod
    def from_toml(cls, path: str | Path) -> "KeyboardControls":
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
        kb = raw.get("keyboard", {})
        keymap: dict[str, Action] = {}
        for action_name, key_name in kb.items():
            try:
                action = Action(action_name)
            except ValueError:
                continue
            keymap[str(key_name).lower()] = action
        if keymap:
            # Actions added after this file was written (e.g. favorite) get their
            # built-in key, unless that key is already bound to something else.
            bound = set(keymap.values())
            for key, action in _DEFAULT_KEYMAP.items():
                if action not in bound and key not in keymap:
                    keymap[key] = action
        return cls(keymap or None)
