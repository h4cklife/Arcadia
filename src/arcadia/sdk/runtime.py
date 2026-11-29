"""Runtime context handed to a mini-game.

Games render onto the shared pygame screen and use the context's credit helpers
to place bets and award wins. ``pygame`` is passed in (not imported here) so the
SDK stays importable without a display, which keeps game logic unit-testable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..common.config import CreditFmt
from ..creditd.client import CreditClient, CreditDaemonError
from ..hw.controls import KeyboardControls


@dataclass
class GameContext:
    game_id: str
    client: CreditClient
    fmt: CreditFmt
    controls: KeyboardControls
    # Rendering handles (Any to avoid importing pygame in the SDK):
    screen: Any = None
    pygame: Any = None
    clock: Any = None
    fonts: dict | None = None

    # -- credit operations ------------------------------------------------
    def balance(self) -> int:
        return self.client.balance()

    def bet(self, amount: int) -> bool:
        """Debit a wager. Returns False if the player can't cover it."""
        if amount <= 0:
            return True
        try:
            self.client.debit(amount, reason="wager", ref=self.game_id)
            return True
        except CreditDaemonError:
            return False

    def award(self, amount: int) -> int:
        """Credit a win; returns the new balance."""
        if amount <= 0:
            return self.balance()
        return self.client.credit(amount, reason="win", ref=self.game_id)

    def insert_coin(self, pulses: int = 4) -> None:
        """Dev convenience so a player can add credits without leaving a game."""
        try:
            self.client.insert_coin(pulses)
        except CreditDaemonError:
            pass
