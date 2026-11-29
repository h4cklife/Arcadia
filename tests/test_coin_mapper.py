from arcadia.hw.coin import CoinMapper, MockCoinAcceptor


def test_maps_known_pulses():
    m = CoinMapper({1: 1, 2: 5, 4: 25})
    assert m.units_for(4) == 25
    assert m.units_for(1) == 1


def test_unknown_pulses_is_none():
    m = CoinMapper({4: 25})
    assert m.units_for(3) is None


def test_mock_acceptor_emits_to_callback():
    acc = MockCoinAcceptor()
    seen = []
    acc.start(seen.append)
    acc.insert(4)
    acc.insert(2)
    assert seen == [4, 2]


def test_mock_acceptor_silent_after_stop():
    acc = MockCoinAcceptor()
    seen = []
    acc.start(seen.append)
    acc.stop()
    acc.insert(4)
    assert seen == []
