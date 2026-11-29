import importlib.util
from pathlib import Path

import pytest

from arcadia.common.config import CreditFmt
from arcadia.common.models import ContentItem, ContentKind
from arcadia.creditd.client import CreditDaemonError
from arcadia.hw.controls import KeyboardControls
from arcadia.sdk import GameContext, GameError, load_entry

REPO = Path(__file__).resolve().parents[1]


# -- loader ---------------------------------------------------------------
def _game_item(pkg_dir, entry):
    return ContentItem(id="game:t", title="T", kind=ContentKind.GAME,
                       target=str(pkg_dir), section="Games",
                       cost_policy="wager", metadata={"entry": entry})


def test_load_entry_imports_callable(tmp_path):
    (tmp_path / "mod.py").write_text("FLAG = []\ndef main(ctx=None):\n    FLAG.append(1)\n    return 'ran'\n")
    fn = load_entry(_game_item(tmp_path, "mod:main"))
    assert fn() == "ran"


def test_load_entry_missing_module(tmp_path):
    with pytest.raises(GameError):
        load_entry(_game_item(tmp_path, "nope:main"))


def test_load_entry_missing_function(tmp_path):
    (tmp_path / "mod.py").write_text("def other():\n    pass\n")
    with pytest.raises(GameError):
        load_entry(_game_item(tmp_path, "mod:main"))


# -- GameContext credit ops ----------------------------------------------
class FakeClient:
    def __init__(self, bal):
        self._bal = bal

    def balance(self):
        return self._bal

    def debit(self, amount, reason="", ref=""):
        if amount > self._bal:
            raise CreditDaemonError("insufficient_credits")
        self._bal -= amount
        return self._bal

    def credit(self, amount, reason="", ref=""):
        self._bal += amount
        return self._bal


def _ctx(bal):
    return GameContext(game_id="g", client=FakeClient(bal), fmt=CreditFmt(),
                       controls=KeyboardControls())


def test_bet_debits_when_affordable():
    ctx = _ctx(100)
    assert ctx.bet(25) is True
    assert ctx.balance() == 75


def test_bet_refused_when_too_poor():
    ctx = _ctx(10)
    assert ctx.bet(25) is False
    assert ctx.balance() == 10  # unchanged


def test_award_credits():
    ctx = _ctx(0)
    assert ctx.award(50) == 50
    assert ctx.award(0) == 50  # no-op


# -- slot math (pure, no pygame) -----------------------------------------
def _load_slots():
    path = REPO / "Games" / "example_slots" / "slots.py"
    spec = importlib.util.spec_from_file_location("slots_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_payout_table():
    slots = _load_slots()
    assert slots.payout_multiplier(["7", "7", "7"]) == 50
    assert slots.payout_multiplier(["BAR", "BAR", "BAR"]) == 20
    assert slots.payout_multiplier(["BELL", "BELL", "BELL"]) == 10
    assert slots.payout_multiplier(["7", "7", "BAR"]) == 5
    assert slots.payout_multiplier(["CHERRY", "CHERRY", "BAR"]) == 3
    assert slots.payout_multiplier(["CHERRY", "LEMON", "BAR"]) == 1
    assert slots.payout_multiplier(["LEMON", "BELL", "BAR"]) == 0


def test_spin_returns_valid_symbols():
    import random
    slots = _load_slots()
    result = slots.spin(random.Random(1234))
    assert len(result) == 3
    assert all(s in slots.SYMBOLS for s in result)
