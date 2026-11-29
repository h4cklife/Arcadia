from arcadia.hw.controls import Action, KeyboardControls


def test_defaults_and_reverse_lookup():
    kc = KeyboardControls()
    assert kc.action_for_key("up") == Action.UP
    assert kc.action_for_key("RETURN") == Action.SELECT   # case-insensitive
    assert kc.key_for_action(Action.SELECT) == "return"
    assert kc.key_for_action(Action.QUIT) == "q"


def test_rebind_replaces_old_key():
    kc = KeyboardControls()
    changed, _ = kc.rebind(Action.SELECT, "space")
    assert changed
    assert kc.action_for_key("space") == Action.SELECT
    assert kc.action_for_key("return") is None          # old binding dropped
    assert kc.key_for_action(Action.SELECT) == "space"


def test_rebind_steals_key_from_other_action():
    kc = KeyboardControls()
    # Bind 'q' (currently QUIT) to SELECT -> QUIT loses its key.
    changed, msg = kc.rebind(Action.SELECT, "q")
    assert changed
    assert "reassigned from quit" in msg
    assert kc.action_for_key("q") == Action.SELECT
    assert kc.key_for_action(Action.QUIT) is None


def test_rebind_empty_key_noop():
    kc = KeyboardControls()
    changed, _ = kc.rebind(Action.UP, "   ")
    assert not changed


def test_save_and_reload_roundtrip(tmp_path):
    kc = KeyboardControls()
    kc.rebind(Action.INSERT_COIN, "5")
    path = tmp_path / "controls.toml"
    kc.save(path)
    reloaded = KeyboardControls.from_toml(path)
    assert reloaded.action_for_key("5") == Action.INSERT_COIN
    assert reloaded.key_for_action(Action.UP) == "up"


def test_to_keyboard_table_in_action_order():
    kc = KeyboardControls()
    table = kc.to_keyboard_table()
    assert list(table)[0] == "up"
    assert table["select"] == "return"
