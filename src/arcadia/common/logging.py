"""Minimal logging setup shared across entry points."""

from __future__ import annotations

import logging
import os


def setup(name: str = "arcadia") -> logging.Logger:
    level = os.environ.get("ARCADIA_LOG", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    return logging.getLogger(name)
