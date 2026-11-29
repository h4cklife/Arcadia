"""Crash-safe, append-only credit ledger backed by SQLite (WAL mode).

The ledger is the single source of truth for the credit balance. Every change
is one immutable row carrying the running ``balance_after``. The authoritative
balance is the ``balance_after`` of the last row; on open we validate it against
the signed sum of all ``amount`` values and refuse to run if they disagree.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from ..common.models import (
    InsufficientCredits,
    LedgerCorruption,
    Transaction,
    TxType,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT    NOT NULL,
    type          TEXT    NOT NULL,
    amount        INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    reason        TEXT    NOT NULL DEFAULT '',
    ref           TEXT    NOT NULL DEFAULT ''
);
"""


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Ledger:
    """Transactional credit ledger. Thread-safe; a single process should own it."""

    def __init__(self, db_path: str | Path):
        self.path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        self._subscribers: list = []
        self.validate()

    # -- introspection ----------------------------------------------------
    def balance(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT balance_after FROM transactions ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return int(row["balance_after"]) if row else 0

    def validate(self) -> int:
        """Confirm the stored running balance matches the sum of amounts."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM transactions"
            ).fetchone()
            computed = int(row["total"])
            stored = self.balance()
            if computed != stored:
                raise LedgerCorruption(
                    f"ledger balance mismatch: sum(amount)={computed} "
                    f"but last balance_after={stored}"
                )
            return stored

    def history(self, limit: int = 50) -> list[Transaction]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM transactions ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_tx(r) for r in reversed(rows)]

    # -- mutation ---------------------------------------------------------
    def post(self, tx_type: TxType, amount: int, reason: str = "", ref: str = "") -> Transaction:
        """Append one transaction atomically and return it.

        ``amount`` is signed. Debits must be passed as negative values and may
        not drive the balance below zero.
        """
        with self._lock:
            current = self.balance()
            new_balance = current + amount
            if new_balance < 0:
                raise InsufficientCredits(
                    f"balance {current} cannot absorb {amount}"
                )
            ts = _utcnow()
            cur = self._conn.execute(
                "INSERT INTO transactions (ts, type, amount, balance_after, reason, ref)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (ts, tx_type.value, amount, new_balance, reason, ref),
            )
            self._conn.commit()
            tx = Transaction(
                id=int(cur.lastrowid),
                ts=ts,
                type=tx_type,
                amount=amount,
                balance_after=new_balance,
                reason=reason,
                ref=ref,
            )
        self._notify(new_balance)
        return tx

    def credit(self, amount: int, reason: str = "", ref: str = "",
               tx_type: TxType = TxType.CREDIT) -> Transaction:
        if amount < 0:
            raise ValueError("credit amount must be >= 0")
        return self.post(tx_type, amount, reason, ref)

    def debit(self, amount: int, reason: str = "", ref: str = "",
              tx_type: TxType = TxType.DEBIT) -> Transaction:
        if amount < 0:
            raise ValueError("debit amount must be >= 0")
        return self.post(tx_type, -amount, reason, ref)

    # -- pub/sub ----------------------------------------------------------
    def subscribe(self, callback) -> None:
        """Register a callback(balance:int) fired after each committed change."""
        with self._lock:
            self._subscribers.append(callback)

    def unsubscribe(self, callback) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def _notify(self, balance: int) -> None:
        for cb in list(self._subscribers):
            try:
                cb(balance)
            except Exception:  # a bad subscriber must not corrupt accounting
                pass

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row_to_tx(r: sqlite3.Row) -> Transaction:
        return Transaction(
            id=int(r["id"]),
            ts=r["ts"],
            type=TxType(r["type"]),
            amount=int(r["amount"]),
            balance_after=int(r["balance_after"]),
            reason=r["reason"],
            ref=r["ref"],
        )
