"""Plays the menu sounds through pygame.mixer.

Never essential: if there is no audio device (or the mixer fails) Arcadia just
stays silent. The mixer is released while an emulator runs (``suspend``) so a game
always gets the sound device, and opened again on the next sound.
"""
from __future__ import annotations

import io
import logging

from ..common import sounds as snd

log = logging.getLogger(__name__)


class SoundPlayer:
    def __init__(self, library: snd.Library, settings, mixer=None):
        """``settings`` is the Config (sounds, sound_volume, sound_pack,
        sound_scroll, sound_overrides); ``mixer`` is ``pygame.mixer`` (or a fake)."""
        self.library = library
        self.cfg = settings
        self.mixer = mixer
        self._cache: dict[str, object] = {}
        self._ready = False
        self._failed = False
        self._nav = None

    # -- device -----------------------------------------------------------------
    def _open(self) -> bool:
        if self._ready:
            return True
        if self._failed or self.mixer is None:
            return False
        try:
            if not self.mixer.get_init():
                self.mixer.init(44100, -16, 2, 512)
            self.mixer.set_num_channels(8)
            self.mixer.set_reserved(1)
            self._nav = self.mixer.Channel(0)
            self._ready = True
        except Exception as exc:  # noqa: BLE001 - no audio device: stay silent
            log.warning("menu sounds disabled (no audio): %s", exc)
            self._failed = True
        return self._ready

    def suspend(self) -> None:
        """Release the sound device (before a game starts)."""
        if self._ready:
            try:
                self.mixer.quit()
            except Exception:  # noqa: BLE001
                pass
        self._ready = False
        self._nav = None
        self._cache.clear()                 # Sounds die with the mixer

    def invalidate(self) -> None:
        """Forget loaded sounds (the pack or a choice changed)."""
        self._cache.clear()

    def rescan(self, sounds_dir) -> None:
        self.library = snd.Library.load(sounds_dir)
        self._cache.clear()

    # -- playing ----------------------------------------------------------------
    def _sound(self, choice: str):
        if choice in self._cache:
            return self._cache[choice]
        src = self.library.source(choice)
        sound = None
        if src is not None:
            try:
                sound = self.mixer.Sound(io.BytesIO(src) if isinstance(src, bytes)
                                         else str(src))
            except Exception as exc:  # noqa: BLE001 - unreadable file
                log.warning("menu sound %s could not be loaded: %s", choice, exc)
        self._cache[choice] = sound
        return sound

    def choice_for(self, event: str) -> str | None:
        return self.library.resolve(event, self.cfg.sound_pack,
                                    self.cfg.sound_overrides.get(event, ""))

    def play(self, event: str, repeat: bool = False) -> float:
        """Play an action's sound; returns its length in seconds (0 if silent).
        ``repeat`` = an auto-repeat while Up/Down is held."""
        if not self.cfg.sounds or self.cfg.sound_volume <= 0:
            return 0.0
        factor = 1.0
        if repeat:
            if self.cfg.sound_scroll == "off":
                return 0.0
            if self.cfg.sound_scroll == "soft":
                factor = snd.SOFT_SCROLL
        choice = self.choice_for(event)
        if choice is None:
            return 0.0
        return self._play(choice, event in snd.NAV_EVENTS, factor)

    def preview(self, choice: str | None, event: str = "select") -> float:
        """Play a specific sound (F4), even if menu sounds are switched off."""
        if choice is None or self.cfg.sound_volume <= 0:
            return 0.0
        self.stop()                         # only the sound being auditioned
        return self._play(choice, True, 1.0)

    def stop(self) -> None:
        if self._ready:
            try:
                self.mixer.stop()
            except Exception:  # noqa: BLE001
                pass

    def _play(self, choice: str, nav: bool, factor: float) -> float:
        if not self._open():
            return 0.0
        sound = self._sound(choice)
        if sound is None:
            return 0.0
        try:
            sound.set_volume(max(0.0, min(1.0, self.cfg.sound_volume / 100 * factor)))
            if nav and self._nav is not None:
                self._nav.stop()
                self._nav.play(sound)
            else:
                ch = self.mixer.find_channel(True)
                if ch is not None:
                    ch.play(sound)
            return float(sound.get_length())
        except Exception as exc:  # noqa: BLE001
            log.warning("menu sound failed: %s", exc)
            return 0.0


__all__ = ["SoundPlayer"]
