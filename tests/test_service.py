import time

import pytest

from arcadia.creditd.ledger import Ledger
from arcadia.creditd.service import CreditService
from arcadia.creditd.client import CreditClient, CreditDaemonError


COIN_MAP = {1: 1, 2: 5, 4: 25}


@pytest.fixture
def service(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    sock = str(tmp_path / "creditd.sock")
    svc = CreditService(ledger, sock, COIN_MAP)
    svc.start()
    # wait for socket to be ready
    for _ in range(50):
        try:
            CreditClient(sock).ping()
            break
        except CreditDaemonError:
            time.sleep(0.02)
    yield svc, sock
    svc.stop()


def test_ping_and_balance(service):
    _svc, sock = service
    client = CreditClient(sock)
    assert client.ping() is True
    assert client.balance() == 0


def test_insert_coin_maps_pulses(service):
    _svc, sock = service
    client = CreditClient(sock)
    r = client.insert_coin(4)
    assert r["granted"] == 25
    assert client.balance() == 25


def test_unknown_coin_rejected(service):
    _svc, sock = service
    client = CreditClient(sock)
    with pytest.raises(CreditDaemonError):
        client.insert_coin(99)


def test_debit_insufficient_raises(service):
    _svc, sock = service
    client = CreditClient(sock)
    client.credit(10)
    with pytest.raises(CreditDaemonError):
        client.debit(50)
    assert client.balance() == 10


def test_history_over_socket(service):
    _svc, sock = service
    client = CreditClient(sock)
    client.insert_coin(4)
    client.debit(5, reason="play")
    hist = client.history()
    assert hist[-1]["reason"] == "play"
    assert hist[-1]["balance_after"] == 20


def test_subscribe_streams_changes(service):
    _svc, sock = service
    client = CreditClient(sock)
    seen = []
    client.subscribe(seen.append)
    time.sleep(0.1)
    client.insert_coin(2)  # +5
    deadline = time.time() + 2
    while 5 not in seen and time.time() < deadline:
        time.sleep(0.02)
    assert 5 in seen
