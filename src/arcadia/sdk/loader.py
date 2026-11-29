"""Load a mini-game's entry callable from its package directory.

Games live outside the installed package tree (under ``Games/``), so they're
loaded by file path via importlib rather than normal imports. This avoids
polluting ``sys.path`` and keeps game module names from colliding.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Callable

from ..common.models import ContentItem


class GameError(RuntimeError):
    pass


def load_entry(item: ContentItem) -> Callable:
    pkg = Path(item.target)
    entry = (item.metadata or {}).get("entry") or "game:main"
    mod_name, _, func_name = entry.partition(":")
    func_name = func_name or "main"

    mod_path = pkg / f"{mod_name}.py"
    if not mod_path.is_file():
        raise GameError(f"game module not found: {mod_path}")

    unique = f"arcadia_game__{pkg.name}__{mod_name}"
    spec = importlib.util.spec_from_file_location(unique, mod_path)
    if spec is None or spec.loader is None:
        raise GameError(f"could not load game module: {mod_path}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - surface import-time errors clearly
        raise GameError(f"error importing {mod_path}: {exc}") from exc

    fn = getattr(module, func_name, None)
    if not callable(fn):
        raise GameError(f"{mod_name}.py has no callable '{func_name}'")
    return fn
