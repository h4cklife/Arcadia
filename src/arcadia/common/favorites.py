"""Favorites: hearted games, stored as content ids in ``config/favorites.toml``.

ROM files never move: a favorite is just a pointer (``rom:nes:Tetris``) to the
game in its console folder, so the same game shows in Roms and in Favorites.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path


class Favorites:
    def __init__(self, path: str | Path | None = None, ids=()):
        self.path = Path(path) if path else None
        self._ids: list[str] = list(dict.fromkeys(ids))

    @property
    def ids(self) -> list[str]:
        return list(self._ids)

    def __contains__(self, item_id: str) -> bool:
        return item_id in self._ids

    def __len__(self) -> int:
        return len(self._ids)

    def toggle(self, item_id: str) -> bool:
        """Add or remove; returns True if the game is now a favorite."""
        if item_id in self._ids:
            self._ids.remove(item_id)
            return False
        self._ids.append(item_id)
        return True

    def save(self, path: str | Path | None = None) -> None:
        target = Path(path or self.path)
        lines = ["# Arcadia favorites (hearted games). Written by Arcadia;",
                 "# each entry is a content id, e.g. \"rom:nes:Tetris\".",
                 "ids = ["]
        lines += [f"    {json.dumps(i, ensure_ascii=False)}," for i in self._ids]
        lines.append("]")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + "\n")


def load_favorites(path: str | Path) -> Favorites:
    p = Path(path)
    if not p.is_file():
        return Favorites(p)
    try:
        with open(p, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return Favorites(p)
    ids = [str(i) for i in raw.get("ids", []) if isinstance(i, str)]
    return Favorites(p, ids)
