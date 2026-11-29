import os

import pytest

from arcadia.ui.images import ImageCache, fit_contain


def test_fit_contain_preserves_aspect():
    # Wide image into a square box -> limited by width.
    assert fit_contain(200, 100, 100, 100) == (100, 50)
    # Tall image into a square box -> limited by height.
    assert fit_contain(100, 200, 100, 100) == (50, 100)
    # Already smaller shapes still scale up to fit.
    assert fit_contain(10, 10, 100, 100) == (100, 100)


def test_fit_contain_bad_input():
    assert fit_contain(0, 10, 100, 100) == (0, 0)
    assert fit_contain(10, 10, 0, 100) == (0, 0)


@pytest.fixture
def headless_pygame():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    import pygame
    pygame.init()
    pygame.display.set_mode((64, 64))
    yield pygame
    pygame.quit()


def test_cache_missing_file_returns_none(headless_pygame):
    cache = ImageCache()
    assert cache.get("/no/such/file.png", (50, 50)) is None
    assert cache.get("", (50, 50)) is None


def test_cache_loads_and_scales(tmp_path, headless_pygame):
    pygame = headless_pygame
    src = pygame.Surface((200, 100))
    src.fill((123, 0, 0))
    path = str(tmp_path / "art.png")
    pygame.image.save(src, path)

    cache = ImageCache()
    surf = cache.get(path, (100, 100))
    assert surf is not None
    assert surf.get_size() == (100, 50)          # aspect-fit
    # Second call is cached (same object).
    assert cache.get(path, (100, 100)) is surf
    # After invalidation it reloads -> a fresh surface object.
    cache.invalidate(path)
    again = cache.get(path, (100, 100))
    assert again is not None and again is not surf
