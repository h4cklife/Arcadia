import pytest

from arcadia.creditd.ledger import Ledger
from arcadia.common.models import InsufficientCredits, LedgerCorruption, TxType


def make(tmp_path):
    return Ledger(tmp_path / "ledger.sqlite3")


def test_starts_empty(tmp_path):
    led = make(tmp_path)
    assert led.balance() == 0
    assert led.validate() == 0


def test_credit_and_debit(tmp_path):
    led = make(tmp_path)
    led.credit(100, reason="coin")
    assert led.balance() == 100
    led.debit(30, reason="play")
    assert led.balance() == 70
    assert led.validate() == 70


def test_debit_cannot_go_negative(tmp_path):
    led = make(tmp_path)
    led.credit(25)
    with pytest.raises(InsufficientCredits):
        led.debit(26)
    assert led.balance() == 25  # unchanged


def test_history_is_chronological(tmp_path):
    led = make(tmp_path)
    led.credit(10)
    led.credit(5)
    led.debit(3)
    hist = led.history()
    assert [t.amount for t in hist] == [10, 5, -3]
    assert [t.balance_after for t in hist] == [10, 15, 12]
    assert hist[0].type == TxType.CREDIT
    assert hist[-1].type == TxType.DEBIT


def test_balance_survives_reopen(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    led = Ledger(path)
    led.credit(250, reason="coins")
    led.debit(75, reason="play")
    led.close()
    reopened = Ledger(path)
    assert reopened.balance() == 175
    assert reopened.validate() == 175


def test_validate_detects_tampering(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    led = Ledger(path)
    led.credit(100)
    led.close()
    # Corrupt the stored running balance directly.
    import sqlite3
    conn = sqlite3.connect(path)
    conn.execute("UPDATE transactions SET balance_after = 999 WHERE id = 1")
    conn.commit()
    conn.close()
    with pytest.raises(LedgerCorruption):
        Ledger(path)


def test_subscribers_notified(tmp_path):
    led = make(tmp_path)
    seen = []
    led.subscribe(seen.append)
    led.credit(40)
    led.debit(10)
    assert seen == [40, 30]
