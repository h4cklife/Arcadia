from arcadia.common.models import ContentItem, ContentKind
from arcadia.launchers.base import LaunchResult
from arcadia.launchers.game import GameLauncher


def _game():
    return ContentItem(id="game:x", title="X", kind=ContentKind.GAME,
                       target="/games/x", section="Games", cost_policy="wager")


def test_can_handle_only_games():
    gl = GameLauncher()
    rom = ContentItem(id="r", title="R", kind=ContentKind.ROM, target="/x.nes",
                      section="Roms")
    assert gl.can_handle(_game()) is True
    assert gl.can_handle(rom) is False


def test_without_runner_reports_front_end_needed():
    gl = GameLauncher()
    res = gl.launch(_game())
    assert not res.ok
    assert "front-end" in res.detail


def test_delegates_to_runner():
    seen = {}

    def runner(item):
        seen["item"] = item
        return LaunchResult(True, "played")

    gl = GameLauncher(runner=runner)
    res = gl.launch(_game())
    assert res.ok and res.detail == "played"
    assert seen["item"].id == "game:x"
