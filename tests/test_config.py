from arcadia.common.config import CreditFmt, load


def test_currency_formatting():
    fmt = CreditFmt(presentation="currency", cents_per_unit=1, currency_symbol="$")
    assert fmt.format(0) == "$0.00"
    assert fmt.format(25) == "$0.25"
    assert fmt.format(12345) == "$123.45"


def test_credits_formatting():
    fmt = CreditFmt(presentation="credits")
    assert fmt.format(0) == "0 CR"
    assert fmt.format(1500) == "1,500 CR"


def test_load_real_config_file():
    """The shipped config/arcadia.toml loads and is internally consistent."""
    cfg = load()
    assert cfg.title
    assert cfg.coin_map  # non-empty
    assert cfg.roms_dir.name == "Roms"
    assert cfg.games_dir.name == "Games"
    assert cfg.default_cost > 0
    # The dev test-coin value must map to a real coin (no "unmapped pulses").
    assert cfg.test_coin_pulses in cfg.coin_map


def test_test_coin_pulses_defaults_to_a_mapped_quarter(tmp_path):
    toml = (
        '[general]\ntitle = "X"\n'
        '[coins]\n"1" = 1\n"5" = 5\n"25" = 25\n'
    )
    p = tmp_path / "arcadia.toml"
    p.write_text(toml)
    cfg = load(path=p, root=tmp_path)
    # No explicit value -> defaults to a quarter (25), which is in the map.
    assert cfg.test_coin_pulses == 25
    assert cfg.test_coin_pulses in cfg.coin_map


def test_test_coin_pulses_falls_back_to_max_when_no_quarter(tmp_path):
    p = tmp_path / "arcadia.toml"
    p.write_text('[general]\n[coins]\n"2" = 5\n"4" = 10\n')
    cfg = load(path=p, root=tmp_path)
    assert cfg.test_coin_pulses == 4  # max mapped pulse count


def test_test_coin_pulses_explicit_override(tmp_path):
    p = tmp_path / "arcadia.toml"
    p.write_text('[general]\ntest_coin_pulses = 10\n[coins]\n"10" = 10\n"25" = 25\n')
    cfg = load(path=p, root=tmp_path)
    assert cfg.test_coin_pulses == 10
