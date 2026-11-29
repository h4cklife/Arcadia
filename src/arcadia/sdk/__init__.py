"""Arcadia mini-game SDK.

A mini-game is a package under ``Games/<name>/`` with a ``game.toml`` manifest
pointing at an entry callable ``entry = "module:func"``. The callable receives a
:class:`GameContext` giving it the shared pygame screen, input mapping, and
credit operations (bet / award) against the credit daemon.
"""

from .runtime import GameContext
from .loader import load_entry, GameError

__all__ = ["GameContext", "load_entry", "GameError"]
