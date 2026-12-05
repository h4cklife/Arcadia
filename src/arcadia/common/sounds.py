"""Menu sounds: the built-in synthesized packs, sound packs found on disk, and
which sound plays for each menu action. pygame-free (``ui/sfx.py`` plays them).

Built-in packs are *recipes* rendered to WAV in memory by a tiny chiptune
synthesizer (square / triangle / saw / sine / noise / bell voices with pitch
sweeps), so they ship with Arcadia as code, under its own license, with no
audio files to download.

Packs on disk live in ``Sounds/<folder>/`` (``scripts/fetch_sounds.py`` installs
the free CC0 packs there; your own folders work too). A folder may carry a
``pack.toml``::

    name = "My Sounds"
    [events]
    up = "blip.wav"
    select = "zap.ogg"

Without one, files named after an action (``up.wav``, ``select.ogg``…) are used.
Any action a pack doesn't cover falls back to the Classic pack.

Every file in a folder is also offered as a per-action choice (F4 → Sounds), so a
single action can borrow a sound from any pack. Choices are written
``"<pack>:<sound>"``; ``""`` means the chosen pack's own sound and ``"off"`` silence.
"""
from __future__ import annotations

import io
import math
import struct
import wave
from dataclasses import dataclass, field
from pathlib import Path

try:                                    # Python 3.11+
    import tomllib
except ModuleNotFoundError:             # pragma: no cover
    import tomli as tomllib             # type: ignore

# Menu actions that make a sound, in F4 order.
EVENTS = ("up", "down", "left", "right", "select", "back", "launch", "favorite",
          "coin", "denied", "type")
EVENT_LABELS = {
    "up": "Up", "down": "Down", "left": "Left (previous tab)",
    "right": "Right (next tab)", "select": "Select / open", "back": "Back",
    "launch": "Game starting", "favorite": "Heart a game", "coin": "Coin inserted",
    "denied": "Not enough credits", "type": "Search typing",
}
# Played on the shared "navigation" channel: a new one cuts the last one off, so
# fast scrolling never piles sounds up.
NAV_EVENTS = frozenset({"up", "down", "left", "right", "type"})

SCROLL_MODES = ("soft", "full", "off")       # sound while holding Up/Down
SCROLL_LABELS = {"soft": "soft ticks", "full": "full volume", "off": "silent"}
SOFT_SCROLL = 0.4                            # volume factor of a soft tick
AUDIO_EXTS = (".wav", ".ogg")
DEFAULT_PACK = "classic"

SAMPLE_RATE = 22050


# ---------------------------------------------------------------------------
# Synthesizer
# ---------------------------------------------------------------------------
def _seg(w, f, d, f2=None, v=0.6, duty=0.5, decay=True, lp=0.0):
    """One note: voice ``w`` from ``f`` Hz (sweeping to ``f2``) for ``d`` seconds."""
    return {"w": w, "f": f, "f2": f if f2 is None else f2, "d": d, "v": v,
            "duty": duty, "decay": decay, "lp": lp}


def _rest(d):
    return {"w": "rest", "f": 0, "f2": 0, "d": d, "v": 0, "duty": 0.5,
            "decay": False, "lp": 0.0}


_BELL_PARTIALS = ((1.0, 1.0), (2.0, 0.45), (3.01, 0.22), (4.17, 0.12))


def render(recipe: list[dict], rate: int = SAMPLE_RATE) -> list[float]:
    """Samples (-1..1) for a list of notes."""
    out: list[float] = []
    lfsr = 0x4A3D                                      # noise generator state
    for s in recipe:
        n = max(1, int(s["d"] * rate))
        if s["w"] == "rest":
            out.extend([0.0] * n)
            continue
        phase = 0.0
        noise_val, noise_acc = 1.0, 0.0
        prev = 0.0
        attack = max(1, int(0.003 * rate))
        release = max(1, int(0.008 * rate))
        for i in range(n):
            t = i / n
            f = s["f"] * (s["f2"] / s["f"]) ** t if s["f"] > 0 and s["f2"] > 0 else s["f"]
            w = s["w"]
            if w == "square":
                x = 1.0 if (phase % 1.0) < s["duty"] else -1.0
            elif w == "triangle":
                x = 4.0 * abs((phase % 1.0) - 0.5) - 1.0
            elif w == "saw":
                x = 2.0 * (phase % 1.0) - 1.0
            elif w == "sine":
                x = math.sin(2 * math.pi * phase)
            elif w == "noise":
                noise_acc += f / rate
                while noise_acc >= 1.0:
                    noise_acc -= 1.0
                    bit = (lfsr ^ (lfsr >> 1)) & 1
                    lfsr = (lfsr >> 1) | (bit << 14)
                    noise_val = 1.0 if lfsr & 1 else -1.0
                x = noise_val
            elif w == "bell":
                secs = i / rate
                x = sum(a * math.sin(2 * math.pi * s["f"] * m * secs) * math.exp(-secs * 9 * m)
                        for m, a in _BELL_PARTIALS) / 1.4
            else:
                x = 0.0
            phase += f / rate
            if s["lp"]:                                # soften harsh square waves
                x = prev + (1.0 - s["lp"]) * (x - prev)
                prev = x
            env = min(1.0, i / attack)
            if s["decay"] and w != "bell":
                env *= (1.0 - t) ** 1.5
            elif n - i < release:
                env *= (n - i) / release
            out.append(x * env * s["v"])
    return out


def to_wav(samples: list[float], rate: int = SAMPLE_RATE, peak: float = 0.8) -> bytes:
    """16-bit mono WAV bytes, normalized to ``peak``."""
    top = max((abs(x) for x in samples), default=0.0) or 1.0
    gain = peak / top
    frames = struct.pack(f"<{len(samples)}h",
                         *(int(max(-1.0, min(1.0, x * gain)) * 32767) for x in samples))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return buf.getvalue()


def render_wav(recipe: list[dict]) -> bytes:
    return to_wav(render(recipe))


# ---------------------------------------------------------------------------
# Built-in packs (original sounds made for Arcadia)
# ---------------------------------------------------------------------------
def _tri(f, d, **k):
    return _seg("triangle", f, d, **k)


def _sq(f, d, duty=0.5, **k):
    return _seg("square", f, d, duty=duty, **k)


def _arp(voice, notes, step, last, **k):
    return [voice(f, step, decay=False, **k) for f in notes[:-1]] + [voice(notes[-1], last, **k)]


BUILTIN: dict[str, tuple[str, dict[str, list[dict]]]] = {
    "classic": ("Classic Arcade", {
        "up": [_tri(1046, 0.035)],
        "down": [_tri(880, 0.035)],
        "left": [_tri(900, 0.06, f2=600)],
        "right": [_tri(600, 0.06, f2=900)],
        "select": [_tri(784, 0.04, decay=False), _tri(1175, 0.08)],
        "back": [_tri(784, 0.04, decay=False), _tri(523, 0.08)],
        "launch": _arp(_tri, [523, 659, 784, 1046], 0.06, 0.2),
        "favorite": [_seg("sine", 1568, 0.05, decay=False), _seg("sine", 2093, 0.16)],
        "coin": [_sq(1047, 0.06, decay=False, lp=0.6, v=0.4), _sq(1568, 0.3, lp=0.6, v=0.4)],
        "denied": [_sq(196, 0.09, decay=False, lp=0.7, v=0.5), _rest(0.03),
                   _sq(147, 0.15, lp=0.7, v=0.5)],
        "type": [_tri(1400, 0.02)],
    }),
    "8bit": ("8-Bit", {
        "up": [_sq(1319, 0.04, duty=0.25, v=0.35)],
        "down": [_sq(1175, 0.04, duty=0.25, v=0.35)],
        "left": [_sq(880, 0.06, duty=0.125, f2=1320, v=0.35)],
        "right": [_sq(1320, 0.06, duty=0.125, f2=880, v=0.35)],
        "select": [_sq(1568, 0.03, decay=False, v=0.35), _sq(2093, 0.07, v=0.35)],
        "back": [_sq(1046, 0.03, decay=False, v=0.35), _sq(784, 0.07, v=0.35)],
        "launch": _arp(lambda f, d, **k: _sq(f, d, duty=0.25, v=0.35, **k),
                       [392, 523, 659, 784, 1046, 1568, 2093], 0.045, 0.22),
        "favorite": _arp(lambda f, d, **k: _sq(f, d, duty=0.125, v=0.3, **k),
                         [2637, 3136, 3951], 0.04, 0.12),
        "coin": _arp(lambda f, d, **k: _sq(f, d, v=0.3, **k), [1760, 2217, 2637], 0.05, 0.25),
        "denied": [_sq(233, 0.25, f2=110, v=0.4)],
        "type": [_sq(2000, 0.015, duty=0.25, v=0.3)],
    }),
    "laser": ("Laser Blaster", {
        "up": [_sq(2400, 0.04, f2=1600, v=0.3, lp=0.3)],
        "down": [_sq(1600, 0.04, f2=1000, v=0.3, lp=0.3)],
        "left": [_seg("saw", 300, 0.08, f2=1200, v=0.35)],
        "right": [_seg("saw", 1200, 0.08, f2=300, v=0.35)],
        "select": [_sq(3000, 0.12, f2=400, v=0.35, lp=0.3)],
        "back": [_sq(400, 0.1, f2=1500, v=0.35, lp=0.3)],
        "launch": [_seg("noise", 4000, 0.08, v=0.3), _seg("saw", 150, 0.35, f2=2400, v=0.4)],
        "favorite": [_seg("sine", 3000, 0.05, f2=4000, decay=False),
                     _seg("sine", 4000, 0.1, f2=2500)],
        "coin": [_sq(1200, 0.08, duty=0.25, f2=2400, decay=False, v=0.3),
                 _sq(2400, 0.12, duty=0.25, v=0.3)],
        "denied": [_seg("saw", 160, 0.25, f2=80, v=0.45)],
        "type": [_seg("noise", 8000, 0.015, v=0.3)],
    }),
    "pinball": ("Pinball Bells", {
        "up": [_seg("noise", 6000, 0.012, v=0.35)],
        "down": [_seg("noise", 4500, 0.012, v=0.35)],
        "left": [_seg("bell", 1319, 0.15)],
        "right": [_seg("bell", 1568, 0.15)],
        "select": [_seg("bell", 1760, 0.25)],
        "back": [_seg("bell", 1175, 0.2)],
        "launch": [_seg("noise", 800, 0.05, v=0.5), _seg("bell", 1046, 0.1),
                   _seg("bell", 1319, 0.1), _seg("bell", 1568, 0.4)],
        "favorite": [_seg("bell", 2093, 0.08), _seg("bell", 2637, 0.3)],
        "coin": [_seg("bell", 1568, 0.12), _seg("bell", 2093, 0.4)],
        "denied": [_sq(98, 0.25, lp=0.6, v=0.5)],
        "type": [_seg("noise", 7000, 0.01, v=0.3)],
    }),
}


# ---------------------------------------------------------------------------
# Packs and choices
# ---------------------------------------------------------------------------
@dataclass
class Pack:
    key: str
    name: str
    builtin: bool
    events: dict[str, str] = field(default_factory=dict)    # action -> sound name
    sounds: dict[str, object] = field(default_factory=dict)  # name -> recipe | Path


def builtin_packs() -> list[Pack]:
    return [Pack(key, name, True, {e: e for e in recipes}, dict(recipes))
            for key, (name, recipes) in BUILTIN.items()]


def _folder_pack(folder: Path) -> Pack | None:
    files = sorted(p for p in folder.rglob("*")
                   if p.is_file() and p.suffix.lower() in AUDIO_EXTS)
    if not files:
        return None
    sounds = {p.relative_to(folder).with_suffix("").as_posix(): p for p in files}
    name = folder.name.replace("-", " ").replace("_", " ").title()
    events: dict[str, str] = {}
    meta = folder / "pack.toml"
    if meta.is_file():
        try:
            raw = tomllib.loads(meta.read_text())
        except (tomllib.TOMLDecodeError, OSError, UnicodeDecodeError):
            raw = {}
        name = str(raw.get("name", name))
        for ev, fname in (raw.get("events") or {}).items():
            stem = Path(str(fname)).with_suffix("").as_posix()
            if ev in EVENTS and stem in sounds:
                events[ev] = stem
    for ev in EVENTS:                       # files named after an action
        if ev not in events and ev in sounds:
            events[ev] = ev
    return Pack(folder.name, name, False, events, sounds)


def discover(sounds_dir: Path | None) -> list[Pack]:
    """Built-in packs, then one pack per folder of audio files in ``sounds_dir``."""
    packs = builtin_packs()
    taken = {p.key for p in packs}
    if sounds_dir is not None and Path(sounds_dir).is_dir():
        for sub in sorted(Path(sounds_dir).iterdir()):
            if sub.is_dir() and not sub.name.startswith(".") and sub.name not in taken:
                pk = _folder_pack(sub)
                if pk is not None:
                    packs.append(pk)
    return packs


class Library:
    """All packs, and what each action resolves to."""

    def __init__(self, packs: list[Pack]):
        self.packs = {p.key: p for p in packs}

    @classmethod
    def load(cls, sounds_dir: Path | None) -> "Library":
        return cls(discover(sounds_dir))

    def pack_keys(self) -> list[str]:
        return list(self.packs)

    def pack_name(self, key: str) -> str:
        p = self.packs.get(key)
        return p.name if p else key

    def exists(self, choice: str) -> bool:
        pack, _, name = choice.partition(":")
        return pack in self.packs and name in self.packs[pack].sounds

    def pack_default(self, event: str, pack_key: str) -> str | None:
        for key in (pack_key, DEFAULT_PACK):
            p = self.packs.get(key)
            if p is not None and event in p.events:
                return f"{key}:{p.events[event]}"
        return None

    def resolve(self, event: str, pack_key: str, override: str = "") -> str | None:
        """The sound (``"pack:name"``) for an action, or None for silence."""
        override = (override or "").strip()
        if override == "off":
            return None
        if override and self.exists(override):
            return override
        return self.pack_default(event, pack_key)

    def choices(self, event: str) -> list[str]:
        """Per-action choices for F4: the pack's own, silent, every pack's sound
        for this action, then every other file of the packs on disk."""
        out = ["", "off"]
        for p in self.packs.values():
            if event in p.events:
                out.append(f"{p.key}:{p.events[event]}")
        for p in self.packs.values():
            if not p.builtin:
                for name in p.sounds:
                    c = f"{p.key}:{name}"
                    if c not in out:
                        out.append(c)
        return out

    def label(self, choice: str) -> str:
        if choice == "":
            return "pack sound"
        if choice == "off":
            return "silent"
        pack, _, name = choice.partition(":")
        p = self.packs.get(pack)
        if p is None:
            return choice
        if p.builtin:
            return f"{p.name} · {EVENT_LABELS.get(name, name).split(' (')[0].lower()}"
        return f"{p.name} · {name.rsplit('/', 1)[-1]}"

    def source(self, choice: str):
        """``bytes`` (rendered WAV) for a built-in sound, a ``Path`` for a file,
        or None."""
        pack, _, name = choice.partition(":")
        p = self.packs.get(pack)
        if p is None or name not in p.sounds:
            return None
        snd = p.sounds[name]
        return render_wav(snd) if p.builtin else snd


__all__ = ["EVENTS", "EVENT_LABELS", "NAV_EVENTS", "SCROLL_MODES", "SCROLL_LABELS",
           "SOFT_SCROLL", "DEFAULT_PACK", "BUILTIN", "Pack", "Library", "discover",
           "render", "render_wav", "to_wav"]
