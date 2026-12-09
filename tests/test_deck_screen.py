"""DeckScreen's F3 joystick calibration: the identify-debounce (preferring an
axis signal over a hat blip when one physical push trips both)."""

from __future__ import annotations

from arcadia.hw.deck import builtin_profiles
from arcadia.ui.deck_screen import DeckScreen


def _screen(tmp_path, now=lambda: [0.0]):
    profile = builtin_profiles()["joystick"]
    clock_box = [0.0]
    screen = DeckScreen(profile, tmp_path / "deck.toml", imap=None,
                       source_path=tmp_path / "src.toml",
                       overlay_path=tmp_path / "overlay.cfg",
                       clock=lambda: clock_box[0])
    return screen, clock_box


def _select(screen, cid: str) -> None:
    for i, (kind, payload) in enumerate(screen.rows):
        if kind == "control" and payload.id == cid:
            screen.idx = i
            return
    raise AssertionError(f"no row for control {cid!r}")


def test_hat_then_axis_within_window_prefers_axis(tmp_path):
    screen, clock = _screen(tmp_path)
    _select(screen, "p2_up")
    screen.handle_keydown("return")             # starts capturing
    screen.handle_joy_identify("p2", "hat", "0:up")
    screen.handle_joy_identify("p2", "axis", "1:+")
    clock[0] = 10.0                              # well past the debounce window
    screen.tick()
    assert screen.profile.control("p2_up").source == "axis"
    assert screen.profile.control("p2_up").joy_code == "1:+"
    assert screen.capturing is False


def test_axis_then_hat_within_window_still_prefers_axis(tmp_path):
    # Order shouldn't matter -- axis always wins over a hat seen in the same
    # push, regardless of which raw event the kernel delivered first.
    screen, clock = _screen(tmp_path)
    _select(screen, "p2_up")
    screen.handle_keydown("return")
    screen.handle_joy_identify("p2", "axis", "1:+")
    screen.handle_joy_identify("p2", "hat", "0:up")
    clock[0] = 10.0
    screen.tick()
    assert screen.profile.control("p2_up").source == "axis"


def test_tick_before_deadline_does_not_finalize(tmp_path):
    screen, clock = _screen(tmp_path)
    _select(screen, "p2_up")
    screen.handle_keydown("return")
    screen.handle_joy_identify("p2", "hat", "0:up")
    clock[0] = 0.01                               # still inside the window
    screen.tick()
    assert screen.capturing is True
    assert screen.profile.control("p2_up").source == "hat"   # unchanged (default)


def test_hat_only_control_still_calibrates_after_debounce(tmp_path):
    # A deck with no analog stick (hat-only directions) must still work.
    screen, clock = _screen(tmp_path)
    _select(screen, "p2_up")
    screen.handle_keydown("return")
    screen.handle_joy_identify("p2", "hat", "0:up")
    clock[0] = 10.0
    screen.tick()
    assert screen.profile.control("p2_up").source == "hat"
    assert screen.profile.control("p2_up").joy_code == "0:up"


def test_plain_button_control_calibrates_after_debounce(tmp_path):
    screen, clock = _screen(tmp_path)
    _select(screen, "p1_b1")
    screen.handle_keydown("return")
    screen.handle_joy_identify("p1", "button", "3")
    clock[0] = 10.0
    screen.tick()
    assert screen.profile.control("p1_b1").joy_code == "3"


def test_escape_cancels_and_clears_buffered_candidates(tmp_path):
    screen, clock = _screen(tmp_path)
    _select(screen, "p2_up")
    before = screen.profile.control("p2_up").joy_code
    screen.handle_keydown("return")
    screen.handle_joy_identify("p2", "hat", "0:up")
    screen.handle_keydown("escape")
    clock[0] = 10.0
    screen.tick()                                 # must not resurrect the capture
    assert screen.capturing is False
    assert screen.profile.control("p2_up").joy_code == before


def test_last_joy_identify_feedback_updates_immediately_not_debounced(tmp_path):
    screen, clock = _screen(tmp_path)
    _select(screen, "p2_up")
    screen.handle_keydown("return")
    screen.handle_joy_identify("p2", "hat", "0:up")
    assert screen.last_joy == "p2 hat 0:up"        # live footer, unaffected by debounce
    assert screen.capturing is True                # but not yet finalized
