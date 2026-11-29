"""Mini-game launcher.

Games run in-process on the shared pygame display, so the actual run logic is
supplied by the front-end as a ``runner`` callable (it closes over the screen,
fonts and credit client). The launcher keeps the dispatch uniform with ROM/Web.
"""

from __future__ import annotations

import logging
from typing import Callable

from ..common.models import ContentItem, ContentKind
from .base import LaunchResult

log = logging.getLogger("arcadia.game")


class GameLauncher:
    def __init__(self, runner: Callable[[ContentItem], LaunchResult] | None = None):
        self._runner = runner

    def can_handle(self, item: ContentItem) -> bool:
        return item.kind == ContentKind.GAME

    def launch(self, item: ContentItem) -> LaunchResult:
        if self._runner is None:
            return LaunchResult(False, "games can only run from the front-end")
        log.info("running game: %s", item.title)
        return self._runner(item)
