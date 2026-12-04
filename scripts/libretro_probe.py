#!/usr/bin/env python3
"""Headless libretro runner for development: load a core + game off-screen, feed
scripted joypad input, save frames as PNG and read/write the emulated RAM.

Used to find Scoreboard recipes (where a game keeps its score) and to check that
a game loads in a core, without touching the cabinet's display (SDL "dummy"
video driver; no window, no sound).

    from libretro_probe import Core, START, A, B, RIGHT
    c = Core("/usr/lib/x86_64-linux-gnu/libretro/nestopia_libretro.so", "Roms/nes/1943.nes")
    c.run(300); c.run(5, [START]); c.run(200)
    c.png("/tmp/frame.png"); ram = c.ram()

Command line (does the game load and draw something?):
    scripts/libretro_probe.py CORE.so GAME [--frames N] [--png out.png]
"""
from __future__ import annotations

import ctypes as C
import os
import struct
import sys
import tempfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

_ENV_GET_CAN_DUPE = 3
_ENV_GET_SYSTEM_DIRECTORY = 9
_ENV_SET_PIXEL_FORMAT = 10
_ENV_GET_LOG_INTERFACE = 27
_ENV_GET_SAVE_DIRECTORY = 31
_MEMORY_SYSTEM_RAM = 2

# RETRO_DEVICE_ID_JOYPAD_*
B, Y, SELECT, START, UP, DOWN, LEFT, RIGHT, A, X, L, R = range(12)


class _GameInfo(C.Structure):
    _fields_ = [("path", C.c_char_p), ("data", C.c_void_p),
                ("size", C.c_size_t), ("meta", C.c_char_p)]


_ENV = C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p)
_VIDEO = C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t)
_AUDIO = C.CFUNCTYPE(None, C.c_int16, C.c_int16)
_AUDIO_BATCH = C.CFUNCTYPE(C.c_size_t, C.c_void_p, C.c_size_t)
_POLL = C.CFUNCTYPE(None)
_STATE = C.CFUNCTYPE(C.c_int16, C.c_uint, C.c_uint, C.c_uint, C.c_uint)
_LOG = C.CFUNCTYPE(None, C.c_int, C.c_char_p)      # printf-style; extra args ignored


class _LogCallback(C.Structure):
    _fields_ = [("log", _LOG)]


class Core:
    """One core + one game. Use a fresh process per game: cores keep global state."""

    def __init__(self, core_path: str, game_path: str | None, system_dir: str | None = None):
        self.lib = C.CDLL(os.path.abspath(core_path))
        self.fmt = 0                      # 0 = 0RGB1555, 1 = XRGB8888, 2 = RGB565
        self.frame = None                 # (bytes, width, height, pitch)
        self.pressed: set[int] = set()
        self.pressed2: set[int] = set()   # player 2 (port 2)
        self._sys = (system_dir or tempfile.mkdtemp(prefix="lrprobe-")).encode()
        self._sys_c = C.c_char_p(self._sys)
        self._cbs = [_ENV(self._env), _VIDEO(self._video), _AUDIO(lambda l, r: None),
                     _AUDIO_BATCH(lambda d, n: n), _POLL(lambda: None), _STATE(self._state)]
        self.verbose = bool(os.environ.get("LRPROBE_LOG"))
        self._log_cb = _LOG(self._log)
        self._log_struct = _LogCallback(self._log_cb)
        lib = self.lib
        lib.retro_set_environment(self._cbs[0])
        lib.retro_init()
        lib.retro_set_video_refresh(self._cbs[1])
        lib.retro_set_audio_sample(self._cbs[2])
        lib.retro_set_audio_sample_batch(self._cbs[3])
        lib.retro_set_input_poll(self._cbs[4])
        lib.retro_set_input_state(self._cbs[5])
        lib.retro_load_game.restype = C.c_bool
        lib.retro_serialize_size.restype = C.c_size_t
        lib.retro_serialize.restype = C.c_bool
        lib.retro_unserialize.restype = C.c_bool
        lib.retro_get_memory_data.restype = C.c_void_p
        lib.retro_get_memory_size.restype = C.c_size_t
        if game_path is None:
            ok = lib.retro_load_game(None)
        else:
            game_path = os.path.abspath(game_path)
            data = open(game_path, "rb").read()
            self._buf = C.create_string_buffer(data, len(data))
            info = _GameInfo(game_path.encode(), C.cast(self._buf, C.c_void_p), len(data), None)
            ok = lib.retro_load_game(C.byref(info))
        if not ok:
            raise RuntimeError(f"core refused to load {game_path}")
        # as RetroArch does: a plain joypad on port 1 (some cores set their
        # default button binds here, e.g. TyrQuake)
        lib.retro_set_controller_port_device(0, 1)

    # -- callbacks -------------------------------------------------------------------
    def _env(self, cmd, data):
        cmd &= 0xFFFF
        if cmd in (_ENV_GET_SYSTEM_DIRECTORY, _ENV_GET_SAVE_DIRECTORY):
            C.cast(data, C.POINTER(C.c_char_p))[0] = self._sys
            return True
        if cmd == _ENV_GET_LOG_INTERFACE:
            C.memmove(data, C.byref(self._log_struct), C.sizeof(self._log_struct))
            return True
        if cmd == _ENV_SET_PIXEL_FORMAT:
            self.fmt = C.cast(data, C.POINTER(C.c_int))[0]
            return True
        if cmd == _ENV_GET_CAN_DUPE:
            C.cast(data, C.POINTER(C.c_bool))[0] = True
            return True
        return False

    def _log(self, level, fmt):
        if self.verbose and fmt:
            sys.stderr.write(fmt.decode("utf-8", "replace"))

    def _video(self, data, w, h, pitch):
        if data:
            self.frame = (C.string_at(data, pitch * h), w, h, pitch)

    def _state(self, port, device, index, id_):
        held = self.pressed if port == 0 else self.pressed2 if port == 1 else ()
        return 1 if (device == 1 and id_ in held) else 0

    # -- control ---------------------------------------------------------------------
    def run(self, frames: int, buttons=(), buttons2=()) -> None:
        """Run ``frames`` frames holding ``buttons`` (joypad ids) on player 1 and
        ``buttons2`` on player 2."""
        self.pressed = set(buttons)
        self.pressed2 = set(buttons2)
        for _ in range(frames):
            self.lib.retro_run()

    def ram(self) -> bytes:
        n = self.lib.retro_get_memory_size(_MEMORY_SYSTEM_RAM)
        p = self.lib.retro_get_memory_data(_MEMORY_SYSTEM_RAM)
        return C.string_at(p, n) if p and n else b""

    def poke(self, addr: int, data: bytes) -> None:
        """Write bytes into system RAM (to test which address the game displays)."""
        p = self.lib.retro_get_memory_data(_MEMORY_SYSTEM_RAM)
        C.memmove(p + addr, data, len(data))

    def save_state(self) -> bytes:
        n = self.lib.retro_serialize_size()
        buf = C.create_string_buffer(n)
        if not self.lib.retro_serialize(buf, n):
            raise RuntimeError("serialize failed")
        return buf.raw

    def load_state(self, blob: bytes) -> bool:
        buf = C.create_string_buffer(blob, len(blob))
        return bool(self.lib.retro_unserialize(buf, len(blob)))

    def lit_fraction(self) -> float:
        """Share of sampled pixels that aren't black (0 = blank screen)."""
        if not self.frame:
            return 0.0
        raw, w, h, pitch = self.frame
        bpp = 4 if self.fmt == 1 else 2
        lit = total = 0
        for y in range(0, h, 4):
            row = raw[y * pitch:y * pitch + w * bpp]
            for x in range(0, w, 4):
                total += 1
                lit += any(row[x * bpp:x * bpp + bpp - (1 if bpp == 4 else 0)])
        return lit / max(1, total)

    def png(self, path: str, scale: int = 1) -> None:
        import pygame
        raw, w, h, pitch = self.frame
        surf = pygame.Surface((w, h))
        px = pygame.PixelArray(surf)
        for y in range(h):
            row = raw[y * pitch:(y + 1) * pitch]
            for x in range(w):
                if self.fmt == 1:
                    b, g, r, _ = row[x * 4:x * 4 + 4]
                else:
                    (v,) = struct.unpack_from("<H", row, x * 2)
                    if self.fmt == 2:
                        r, g, b = (v >> 11) << 3, ((v >> 5) & 63) << 2, (v & 31) << 3
                    else:
                        r, g, b = ((v >> 10) & 31) << 3, ((v >> 5) & 31) << 3, (v & 31) << 3
                px[x, y] = (r, g, b)
        del px
        if scale != 1:
            surf = pygame.transform.scale(surf, (w * scale, h * scale))
        pygame.image.save(surf, path)


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("core")
    ap.add_argument("game", nargs="?")
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--png")
    ap.add_argument("--system-dir")
    a = ap.parse_args(argv)
    try:
        c = Core(a.core, a.game, a.system_dir)
    except RuntimeError as e:
        print(f"LOAD-FAIL {e}")
        return 1
    c.run(a.frames)
    if a.png and c.frame:
        c.png(a.png)
    w, h = (c.frame[1], c.frame[2]) if c.frame else (0, 0)
    print(f"OK {w}x{h} lit={c.lit_fraction():.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
