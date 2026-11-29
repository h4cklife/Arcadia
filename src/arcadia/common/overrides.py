"""User metadata overrides for content items and consoles.

Lets the player rename a ROM/game or swap its artwork *without* touching the
files on disk. Stored in ``config/overrides.toml`` as arrays of tables so ids
with colons/spaces (e.g. ``rom:nes:Super Mario Bros``) stay readable:

    [[item]]
    id = "rom:nes:Super Mario Bros"
    title = "Super Mario Bros."
    image = "assets/art/smb.png"

    [[console]]
    key = "nes"
    title = "Nintendo"
    image = "assets/consoles/nes-custom.png"

Pure data — no pygame, fully unit-testable.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Overrides:
    """Resolved override tables keyed by item id and console key."""

    items: dict[str, dict] = field(default_factory=dict)
    consoles: dict[str, dict] = field(default_factory=dict)

    def item(self, item_id: str) -> dict:
        return self.items.get(item_id, {})

    def console(self, key: str) -> dict:
        return self.consoles.get(key, {})

    def title_for(self, item_id: str, default: str) -> str:
        return self.item(item_id).get("title") or default

    def image_for(self, item_id: str, default: str = "") -> str:
        return self.item(item_id).get("image") or default


def _clean(entry: dict, key: str) -> tuple[str, dict] | None:
    """Return ``(id, {title, image})`` for one array entry, or None if invalid."""
    ident = entry.get(key)
    if not ident:
        return None
    out: dict = {}
    title = entry.get("title")
    image = entry.get("image")
    if isinstance(title, str) and title.strip():
        out["title"] = title.strip()
    if isinstance(image, str) and image.strip():
        out["image"] = image.strip()
    if not out:
        return None
    return str(ident), out


def load_overrides(path: str | Path | None) -> Overrides:
    """Load overrides from a TOML file. Missing/invalid file -> empty overrides."""
    if not path:
        return Overrides()
    p = Path(path)
    if not p.is_file():
        return Overrides()
    try:
        with open(p, "rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return Overrides()

    items: dict[str, dict] = {}
    for entry in raw.get("item", []):
        if isinstance(entry, dict):
            cleaned = _clean(entry, "id")
            if cleaned:
                items[cleaned[0]] = cleaned[1]

    consoles: dict[str, dict] = {}
    for entry in raw.get("console", []):
        if isinstance(entry, dict):
            cleaned = _clean(entry, "key")
            if cleaned:
                consoles[cleaned[0]] = cleaned[1]

    return Overrides(items=items, consoles=consoles)
