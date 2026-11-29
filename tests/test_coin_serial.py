import threading
from types import SimpleNamespace

from arcadia.hw.coin import (
    GPIOCoinAcceptor,
    MockCoinAcceptor,
    SerialCoinAcceptor,
    build_acceptor,
    parse_coin_line,
)
from arcadia.creditd.ledger import Ledger
from arcadia.creditd.service import CreditService


# -- line parsing ---------------------------------------------------------
def test_parse_coin_line():
    assert parse_coin_line("C:4") == 4
    assert parse_coin_line("C:25\r\n") == 25
    assert parse_coin_line(" c:1 ") == 1          # case/space tolerant
    assert parse_coin_line("C:0") == 0
    assert parse_coin_line("READY") is None
    assert parse_coin_line("ARCADIA-COIN v1") is None
    assert parse_coin_line("C:abc") is None
    assert parse_coin_line("") is None


# -- serial acceptor over a fake port ------------------------------------
class FakeSerial:
    def __init__(self, lines):
        self._lines = list(lines)
        self.closed = False

    def readline(self):
        return self._lines.pop(0) if self._lines else b""

    def close(self):
        self.closed = True


def test_serial_acceptor_emits_coins():
    got = []
    done = threading.Event()

    def cb(pulses):
        got.append(pulses)
        if len(got) >= 2:
            done.set()

    lines = [b"ARCADIA-COIN v1\n", b"READY\n", b"C:4\n", b"noise\n", b"C:1\n"]
    acc = SerialCoinAcceptor("/dev/fake", 115200,
                             opener=lambda port, baud: FakeSerial(lines))
    acc.start(cb)
    assert done.wait(2.0)
    acc.stop()
    assert got == [4, 1]


def test_serial_acceptor_reconnects_after_open_failure():
    # First open fails, second succeeds -> still delivers the coin.
    attempts = {"n": 0}
    got = []
    done = threading.Event()

    def opener(port, baud):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise OSError("device busy")
        return FakeSerial([b"C:5\n"])

    acc = SerialCoinAcceptor("/dev/fake", 115200, opener=opener, reconnect_delay=0.05)
    acc.start(lambda p: (got.append(p), done.set()))
    assert done.wait(2.0)
    acc.stop()
    assert got == [5]
    assert attempts["n"] >= 2


# -- factory --------------------------------------------------------------
def test_build_acceptor_selects_backend():
    assert isinstance(build_acceptor("mock"), MockCoinAcceptor)
    assert isinstance(build_acceptor("serial", "/dev/ttyACM0"), SerialCoinAcceptor)
    assert isinstance(build_acceptor("gpio", gpio_pin=17), GPIOCoinAcceptor)
    assert isinstance(build_acceptor("nonsense"), MockCoinAcceptor)


# -- coin application on the service (no socket) -------------------------
def test_apply_coin_credits_ledger(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    svc = CreditService(ledger, str(tmp_path / "s.sock"), {1: 1, 4: 25})
    assert svc.apply_coin(4) == 25
    assert ledger.balance() == 25
    assert svc.apply_coin(99) is None      # unmapped pulse count
    assert ledger.balance() == 25          # unchanged


# -- embedded coin acceptor in the UI app --------------------------------
class FakeAcceptor:
    def __init__(self):
        self.callback = None
        self.started = False
        self.stopped = False

    def start(self, callback):
        self.callback = callback
        self.started = True

    def stop(self):
        self.stopped = True

    def fire(self, pulses):           # test helper: simulate a coin
        self.callback(pulses)


def _cfg(backend):
    return SimpleNamespace(coin_backend=backend, serial_port="/dev/ttyUSB0",
                           serial_baud=115200, coin_gpio_pin=17)


def test_embedded_acceptor_mock_backend_returns_none():
    from arcadia.ui import app as appmod
    # mock backend -> no hardware acceptor started (svc unused)
    assert appmod._start_embedded_acceptor(_cfg("mock"), object()) is None


def test_embedded_acceptor_credits_ledger(tmp_path, monkeypatch):
    from arcadia.ui import app as appmod

    fake = FakeAcceptor()
    monkeypatch.setattr("arcadia.hw.coin.build_acceptor", lambda *a, **k: fake)

    ledger = Ledger(tmp_path / "ledger.sqlite3")
    svc = CreditService(ledger, str(tmp_path / "s.sock"), {25: 25})

    acc = appmod._start_embedded_acceptor(_cfg("serial"), svc)
    assert acc is fake and fake.started

    fake.fire(25)                      # a quarter -> +25
    assert ledger.balance() == 25
    fake.fire(99)                      # unmapped -> no change
    assert ledger.balance() == 25

    acc.stop()
    assert fake.stopped


def test_embedded_acceptor_survives_hardware_failure(tmp_path, monkeypatch):
    from arcadia.ui import app as appmod

    class Boom:
        def start(self, cb):
            raise OSError("no such port")

    monkeypatch.setattr("arcadia.hw.coin.build_acceptor", lambda *a, **k: Boom())
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    svc = CreditService(ledger, str(tmp_path / "s.sock"), {25: 25})
    # A failed acceptor must not raise -> UI stays up with no acceptor.
    assert appmod._start_embedded_acceptor(_cfg("serial"), svc) is None


def test_unplugged_acceptor_warns_once_then_logs_reconnect(caplog):
    import logging
    import time
    attempts = {"n": 0}

    def opener(port, baud):
        attempts["n"] += 1
        if attempts["n"] <= 6:                      # unplugged for six retries
            raise FileNotFoundError("No such file or directory")
        return FakeSerial([])

    caplog.set_level(logging.DEBUG, logger="arcadia")
    acc = SerialCoinAcceptor("/dev/fake", 115200, opener=opener, reconnect_delay=0.01)
    acc.start(lambda p: None)
    deadline = time.time() + 3
    while attempts["n"] < 7 and time.time() < deadline:
        time.sleep(0.01)
    time.sleep(0.05)
    acc.stop()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert attempts["n"] >= 7
    assert len(warnings) == 1 and "not available on /dev/fake" in warnings[0].getMessage()
    assert any("coin acceptor connected" in m for m in infos)
