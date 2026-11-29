import os

import pytest

from arcadia.ui.art import (
    CONSOLE_ART, LIBRETRO_SYSTEMS, boxart_url, is_public_domain,
    normalize_title, region_score,
)


def test_is_public_domain():
    assert is_public_domain("Public domain")
    assert is_public_domain("PD-textlogo")
    assert is_public_domain("CC0")
    assert is_public_domain(None, "", "public domain")
    assert not is_public_domain("CC BY-SA 4.0")
    assert not is_public_domain("All rights reserved")
    assert not is_public_domain(None, "")


def test_normalize_title_folds_region_and_punctuation():
    assert normalize_title("10 Yard Fight") == normalize_title("10-Yard Fight (USA).png")
    assert normalize_title("Super Mario Bros.") == "super mario bros"
    assert normalize_title("Mega Man 2 (USA) [!].png") == "mega man 2"
    assert normalize_title("") == ""


def test_region_score_prefers_world_then_usa():
    assert region_score("Game (World).png") > region_score("Game (USA).png")
    assert region_score("Game (USA).png") > region_score("Game (Europe).png")
    assert region_score("Game (Japan).png") > region_score("Game.png")


def test_boxart_url_builds_encoded_path():
    url = boxart_url("nes", "Super Mario Bros. (World)")
    assert url is not None
    assert url.startswith("https://raw.githubusercontent.com/libretro-thumbnails/")
    assert "Nintendo_-_Nintendo_Entertainment_System" in url
    assert "Super%20Mario%20Bros." in url
    assert boxart_url("unknown-console", "x") is None


def test_every_console_has_art_and_system_mapping():
    for key in ("nes", "snes", "n64", "genesis", "atari2600", "psx", "ps2"):
        assert key in CONSOLE_ART
        assert key in LIBRETRO_SYSTEMS
        assert CONSOLE_ART[key]["label"]
        assert len(CONSOLE_ART[key]["color"]) == 3


def test_render_badge_produces_sized_surface():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    import pygame
    from arcadia.ui.art import render_badge
    surf = render_badge("NES", (214, 64, 64), size=(480, 260))
    assert surf.get_size() == (480, 260)
    pygame.quit()
