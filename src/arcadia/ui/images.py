"""Artwork loading + caching for the front-end.

``ImageCache`` loads a PNG/JPG once, scales it to fit a box (aspect preserved),
and caches the result keyed by (path, box). Missing or corrupt files degrade to
``None`` so the UI can fall back to text — a bad image never crashes the menu.

Only the loading path touches pygame; ``fit_contain`` is pure and unit-tested.
"""

from __future__ import annotations

import logging

import pygame

log = logging.getLogger("arcadia.ui.images")


def fit_contain(src_w: int, src_h: int, box_w: int, box_h: int) -> tuple[int, int]:
    """Largest (w, h) that fits in the box keeping the source aspect ratio."""
    if src_w <= 0 or src_h <= 0 or box_w <= 0 or box_h <= 0:
        return 0, 0
    scale = min(box_w / src_w, box_h / src_h)
    return max(1, round(src_w * scale)), max(1, round(src_h * scale))


class ImageCache:
    """Load + scale images on demand, caching the scaled surfaces."""

    def __init__(self) -> None:
        self._scaled: dict[tuple[str, int, int], pygame.Surface | None] = {}
        self._originals: dict[str, pygame.Surface | None] = {}

    def _load_original(self, path: str) -> pygame.Surface | None:
        if path in self._originals:
            return self._originals[path]
        surf: pygame.Surface | None = None
        try:
            surf = pygame.image.load(path)
            try:
                surf = surf.convert_alpha()
            except pygame.error:
                pass  # no video mode yet (e.g. headless) — use the raw surface
        except (pygame.error, FileNotFoundError, OSError) as exc:
            log.warning("could not load image %s: %s", path, exc)
            surf = None
        self._originals[path] = surf
        return surf

    def get(self, path: str, box: tuple[int, int]) -> pygame.Surface | None:
        """Return the image at ``path`` scaled to fit ``box``, or None."""
        if not path:
            return None
        box_w, box_h = int(box[0]), int(box[1])
        key = (path, box_w, box_h)
        if key in self._scaled:
            return self._scaled[key]
        original = self._load_original(path)
        if original is None:
            self._scaled[key] = None
            return None
        w, h = fit_contain(original.get_width(), original.get_height(), box_w, box_h)
        scaled = pygame.transform.smoothscale(original, (w, h))
        self._scaled[key] = scaled
        return scaled

    def invalidate(self, path: str) -> None:
        """Forget a cached image so it reloads from disk (e.g. after a fetch)."""
        self._originals.pop(path, None)
        for key in [k for k in self._scaled if k[0] == path]:
            del self._scaled[key]

    def clear(self) -> None:
        self._scaled.clear()
        self._originals.clear()
