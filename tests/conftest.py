import pytest

from arcadia.common.config import Config, CreditFmt


@pytest.fixture
def cfg(tmp_path):
    """A Config rooted in a temp dir with empty content folders."""
    roms = tmp_path / "Roms"
    games = tmp_path / "Games"
    roms.mkdir()
    games.mkdir()
    c = Config(root=tmp_path)
    c.credits = CreditFmt(presentation="currency", cents_per_unit=1, currency_symbol="$")
    c.coin_map = {1: 1, 2: 5, 3: 10, 4: 25}
    c.roms_dir = roms
    c.games_dir = games
    c.weblinks_path = tmp_path / "weblinks.toml"
    c.default_policy = "per_play"
    c.default_cost = 25
    c.ledger_db = tmp_path / "ledger.sqlite3"
    return c
