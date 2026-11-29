"""Shared data models and exceptions."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field


class CreditError(Exception):
    """Base class for credit/ledger errors."""


class InsufficientCredits(CreditError):
    """Raised when a debit would drive the balance negative."""


class LedgerCorruption(CreditError):
    """Raised when the ledger's running balance fails validation."""


class TxType(str, enum.Enum):
    """Kinds of ledger transactions."""

    COIN = "coin"        # coins inserted via the acceptor
    CREDIT = "credit"    # manual / administrative credit
    DEBIT = "debit"      # cost of a play
    AWARD = "award"      # a game paid credits back to the player
    WAGER = "wager"      # a bet placed within a wager game
    REDEEM = "redeem"    # credits cashed out as tickets/payout
    ADJUST = "adjust"    # administrative correction


@dataclass(frozen=True)
class Transaction:
    """One immutable row of the append-only ledger."""

    id: int
    ts: str               # ISO-8601 UTC timestamp
    type: TxType
    amount: int           # signed base units (+credit, -debit)
    balance_after: int    # base units after this row was applied
    reason: str = ""
    ref: str = ""         # free-form reference (e.g. content id)


class ContentKind(str, enum.Enum):
    ROM = "rom"
    GAME = "game"
    WEB = "web"


@dataclass(frozen=True)
class ContentItem:
    """A launchable item shown in the front-end menu."""

    id: str
    title: str
    kind: ContentKind
    target: str                     # ROM path, game package dir, or URL
    section: str                    # menu section label
    cost_policy: str = "free"       # free | per_play | wager
    cost: int = 0                   # base units (per_play)
    console: str = ""               # for ROMs
    metadata: dict = field(default_factory=dict)
