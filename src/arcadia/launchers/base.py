"""Launcher protocol shared by ROM, Game and Web content."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..common.models import ContentItem


@dataclass
class LaunchResult:
    ok: bool
    detail: str = ""


class Launcher(Protocol):
    def can_handle(self, item: ContentItem) -> bool: ...

    def launch(self, item: ContentItem) -> LaunchResult: ...
