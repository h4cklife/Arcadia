"""Open a Web content item in a browser.

On a desktop/WSL dev box the Python ``webbrowser`` module is used. On the
cabinet, set ``[web].browser_cmd`` to something like
``chromium-browser --kiosk --incognito {url}`` and this launches that process.
"""

from __future__ import annotations

import logging
import shlex
import subprocess
import webbrowser

from ..common.models import ContentItem, ContentKind
from .base import LaunchResult

log = logging.getLogger("arcadia.web")

_ALLOWED_SCHEMES = ("http://", "https://")


class WebLauncher:
    def __init__(self, browser_cmd: str = "", runner=subprocess.Popen,
                 opener=webbrowser.open):
        self.browser_cmd = browser_cmd
        self._runner = runner
        self._opener = opener

    def can_handle(self, item: ContentItem) -> bool:
        return item.kind == ContentKind.WEB

    def launch(self, item: ContentItem) -> LaunchResult:
        url = item.target
        if not url.startswith(_ALLOWED_SCHEMES):
            return LaunchResult(False, f"refusing non-http(s) url: {url!r}")
        try:
            if self.browser_cmd:
                cmd = [part.format(url=url) for part in shlex.split(self.browser_cmd)]
                log.info("launching browser: %s", cmd)
                self._runner(cmd)
            else:
                log.info("opening %s via webbrowser", url)
                self._opener(url)
            return LaunchResult(True, url)
        except Exception as exc:  # noqa: BLE001 - surface any launch failure
            return LaunchResult(False, f"failed to open {url}: {exc}")
