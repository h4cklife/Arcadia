"""Menu sounds: synthesizer, packs, choices, settings, player and the F4 rows."""
from __future__ import annotations

import importlib.util
import io
import sys
import wave
import zipfile
from types import SimpleNamespace

import pytest

from arcadia.common import config as cfgmod
from arcadia.common import saves
from arcadia.common import sounds as S
from arcadia.common.categories import CategoryMap
from arcadia.hw.controls import Action
from arcadia.ui.sfx import SoundPlayer

_SCRIPTS = __import__("pathlib").Path(__file__).resolve().parent.parent / "scripts"


def _fetch_sounds():
    sys.path.insert(0, str(_SCRIPTS))           # it imports fetch_pc_games
    try:
        spec = importlib.util.spec_from_file_location("fetch_sounds",
                                                      _SCRIPTS / "fetch_sounds.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["fetch_sounds"] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(str(_SCRIPTS))


# -- synthesizer / built-in packs -------------------------------------------------
def test_builtin_packs_cover_every_action_with_short_valid_wavs():
    for key, (_name, recipes) in S.BUILTIN.items():
        assert set(recipes) == set(S.EVENTS), key
        for ev, rec in recipes.items():
            with wave.open(io.BytesIO(S.render_wav(rec))) as w:
                assert (w.getnchannels(), w.getsampwidth()) == (1, 2)
                secs = w.getnframes() / w.getframerate()
                assert 0.005 < secs < 1.0, (key, ev, secs)


def test_render_is_deterministic_and_normalized():
    rec = S.BUILTIN["laser"][1]["launch"]          # includes noise
    assert S.render_wav(rec) == S.render_wav(rec)
    samples = S.render(S.BUILTIN["classic"][1]["coin"])
    with wave.open(io.BytesIO(S.to_wav(samples, peak=0.8))) as w:
        raw = w.readframes(w.getnframes())
    import struct
    vals = struct.unpack(f"<{len(raw) // 2}h", raw)
    assert max(abs(v) for v in vals) == pytest.approx(0.8 * 32767, rel=0.01)


def test_config_constants_match_sounds_module():
    assert cfgmod.SOUND_EVENTS == S.EVENTS
    assert cfgmod.SOUND_SCROLL == S.SCROLL_MODES
    assert set(S.EVENT_LABELS) == set(S.EVENTS)


# -- packs on disk ----------------------------------------------------------------
def _pack_dir(tmp_path):
    root = tmp_path / "Sounds"
    a = root / "mine"
    a.mkdir(parents=True)
    (a / "select.wav").write_bytes(b"x")
    (a / "zap.ogg").write_bytes(b"x")
    (a / "notes.txt").write_text("not audio")
    b = root / "fancy"
    (b / "sub").mkdir(parents=True)
    (b / "sub" / "blip.wav").write_bytes(b"x")
    (b / "boom.ogg").write_bytes(b"x")
    (b / "pack.toml").write_text('name = "Fancy Pack"\n[events]\nup = "sub/blip.wav"\n'
                                 'coin = "boom.ogg"\nback = "missing.wav"\nbogus = "boom.ogg"\n')
    (root / "empty").mkdir()
    (root / "classic").mkdir()                       # can't shadow a built-in
    (root / "classic" / "up.wav").write_bytes(b"x")
    return root


def test_discover_folder_packs(tmp_path):
    lib = S.Library.load(_pack_dir(tmp_path))
    assert lib.pack_keys()[:4] == ["classic", "8bit", "laser", "pinball"]
    assert "empty" not in lib.packs and lib.packs["classic"].builtin
    fancy = lib.packs["fancy"]
    assert fancy.name == "Fancy Pack"
    assert fancy.events == {"up": "sub/blip", "coin": "boom"}
    mine = lib.packs["mine"]
    assert mine.name == "Mine" and mine.events == {"select": "select"}
    assert set(mine.sounds) == {"select", "zap"}


def test_resolve_overrides_and_fallback(tmp_path):
    lib = S.Library.load(_pack_dir(tmp_path))
    assert lib.resolve("up", "fancy") == "fancy:sub/blip"
    assert lib.resolve("down", "fancy") == "classic:down"     # not in the pack
    assert lib.resolve("down", "nope") == "classic:down"      # unknown pack
    assert lib.resolve("up", "classic", "mine:zap") == "mine:zap"
    assert lib.resolve("up", "classic", "off") is None
    assert lib.resolve("up", "8bit", "gone:file") == "8bit:up"  # stale override


def test_choices_and_labels(tmp_path):
    lib = S.Library.load(_pack_dir(tmp_path))
    ch = lib.choices("coin")
    assert ch[:2] == ["", "off"]
    assert ch[2:7] == ["classic:coin", "8bit:coin", "laser:coin", "pinball:coin",
                       "fancy:boom"]
    assert "mine:zap" in ch and "fancy:sub/blip" in ch and len(ch) == len(set(ch))
    assert lib.label("") == "pack sound" and lib.label("off") == "silent"
    assert lib.label("8bit:select") == "8-Bit · select / open"
    assert lib.label("fancy:sub/blip") == "Fancy Pack · blip"
    assert isinstance(lib.source("pinball:coin"), bytes)
    assert lib.source("mine:zap").name == "zap.ogg"
    assert lib.source("mine:nope") is None


# -- settings -----------------------------------------------------------------------
def test_config_sound_settings(tmp_path):
    (tmp_path / "config").mkdir()
    p = tmp_path / "config" / "arcadia.toml"
    p.write_text("[ui]\n")
    c = cfgmod.load(root=tmp_path)
    assert (c.sounds, c.sound_volume, c.sound_pack, c.sound_scroll) == \
        (True, 60, "classic", "soft")
    assert c.sound_overrides == {} and c.sounds_dir == tmp_path / "Sounds"
    p.write_text('[ui]\nsounds = false\nsound_volume = 250\nsound_pack = "8bit"\n'
                 'sound_scroll = "loud"\nsound_coin = "pinball:coin"\nsound_up = ""\n'
                 'sound_back = "off"\n[paths]\nsounds = "/x/snd"\n')
    c = cfgmod.load(root=tmp_path)
    assert (c.sounds, c.sound_volume, c.sound_pack, c.sound_scroll) == \
        (False, 100, "8bit", "soft")
    assert c.sound_overrides == {"coin": "pinball:coin", "back": "off"}
    assert str(c.sounds_dir) == "/x/snd"
    cfgmod.set_ui_value(p, "sound_up", "laser:up")
    cfgmod.set_ui_value(p, "sound_volume", 30)
    c = cfgmod.load(root=tmp_path)
    assert c.sound_overrides["up"] == "laser:up" and c.sound_volume == 30


# -- player -------------------------------------------------------------------------
class FakeSound:
    def __init__(self, src):
        if isinstance(src, str) and src.endswith("bad.wav"):
            raise RuntimeError("unreadable")
        self.src, self.volume = src, None

    def set_volume(self, v):
        self.volume = v

    def get_length(self):
        return 0.25


class FakeChannel:
    def __init__(self, log, n):
        self.log, self.n = log, n

    def play(self, s):
        self.log.append(("play", self.n, s))

    def stop(self):
        self.log.append(("stop", self.n))


class FakeMixer:
    def __init__(self, fail=False):
        self.inited, self.fail, self.log, self.inits = False, fail, [], 0
        self.Sound = FakeSound

    def get_init(self):
        return self.inited

    def init(self, *a):
        if self.fail:
            raise RuntimeError("no audio device")
        self.inited = True
        self.inits += 1

    def quit(self):
        self.inited = False
        self.log.append(("quit",))

    def set_num_channels(self, n):
        pass

    def set_reserved(self, n):
        pass

    def Channel(self, n):
        return FakeChannel(self.log, n)

    def find_channel(self, force=False):
        return FakeChannel(self.log, 5)

    def stop(self):
        self.log.append(("stopall",))


def _cfg(**k):
    base = dict(sounds=True, sound_volume=50, sound_pack="classic", sound_scroll="soft",
                sound_overrides={})
    base.update(k)
    return SimpleNamespace(**base)


def _plays(mx):
    return [e for e in mx.log if e[0] == "play"]


def test_player_channels_volume_and_scroll_modes():
    mx = FakeMixer()
    cfg = _cfg()
    p = SoundPlayer(S.Library.load(None), cfg, mx)
    assert p.play("up") == 0.25
    ev = _plays(mx)[-1]
    assert ev[1] == 0 and ev[2].volume == pytest.approx(0.5)     # nav channel
    p.play("coin")
    assert _plays(mx)[-1][1] == 5                                 # any free channel
    p.play("down", repeat=True)
    assert _plays(mx)[-1][2].volume == pytest.approx(0.5 * S.SOFT_SCROLL)
    cfg.sound_scroll = "off"
    n = len(_plays(mx))
    assert p.play("down", repeat=True) == 0.0 and len(_plays(mx)) == n
    cfg.sound_scroll = "full"
    p.play("down", repeat=True)
    assert _plays(mx)[-1][2].volume == pytest.approx(0.5)
    cfg.sound_overrides = {"select": "off"}
    assert p.play("select") == 0.0
    cfg.sounds = False
    assert p.play("up") == 0.0
    assert p.preview("8bit:up") == 0.25                           # F4 audition still works
    assert mx.inits == 1


def test_player_suspend_and_reopen():
    mx = FakeMixer()
    p = SoundPlayer(S.Library.load(None), _cfg(), mx)
    p.play("up")
    p.suspend()
    assert ("quit",) in mx.log and not mx.inited
    p.play("up")
    assert mx.inits == 2


def test_player_without_audio_is_silent():
    mx = FakeMixer(fail=True)
    p = SoundPlayer(S.Library.load(None), _cfg(), mx)
    assert p.play("up") == 0.0 and p.play("coin") == 0.0
    assert SoundPlayer(S.Library.load(None), _cfg(), None).play("up") == 0.0


def test_player_survives_unreadable_file(tmp_path):
    d = tmp_path / "Sounds" / "broken"
    d.mkdir(parents=True)
    (d / "bad.wav").write_bytes(b"junk")
    mx = FakeMixer()
    p = SoundPlayer(S.Library.load(tmp_path / "Sounds"), _cfg(sound_overrides={"up": "broken:bad"}), mx)
    assert p.play("up") == 0.0
    assert p.play("down") == 0.25


# -- F4 rows ------------------------------------------------------------------------
def _screen(tmp_path, st, previews):
    from arcadia.ui.options_screen import ConfigScreen
    paths = saves.RetroArchPaths(tmp_path / "s", tmp_path / "v", info_dirs=[])
    mgr = saves.SaveManager(saves.SaveSettings(), saves.SaveStore(paths, lambda c: ""),
                            tmp_path / "o.cfg")
    lib = S.Library.load(None)

    def snd_set(key, value):
        ev = key[len("sound_"):]
        if ev in S.EVENTS:
            if value:
                st["sound_overrides"][ev] = value
            else:
                st["sound_overrides"].pop(ev, None)
        else:
            st[key] = value

    scr = ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                       snd_get=lambda k: st[k], snd_set=snd_set,
                       snd_library=lambda: lib, snd_preview=previews.append)
    scr.open()
    return scr


def test_f4_sound_rows(tmp_path):
    st = {"sounds": True, "sound_volume": 60, "sound_pack": "classic",
          "sound_scroll": "soft", "sound_overrides": {}}
    previews: list = []
    scr = _screen(tmp_path, st, previews)
    kinds = [r[0] for r in scr.rows]
    assert kinds.count("snd_ev") == len(S.EVENTS)
    scr.idx = kinds.index("snd_on")
    scr.handle(Action.SELECT)
    assert st["sounds"] is False and previews == []
    scr.handle(Action.SELECT)
    assert st["sounds"] is True and previews[-1] == "classic:select"
    scr.idx = kinds.index("snd_vol")
    for _ in range(6):
        scr.handle(Action.RIGHT)
    assert st["sound_volume"] == 100
    scr.handle(Action.SELECT)
    assert st["sound_volume"] == 0                      # Enter wraps
    scr.handle(Action.LEFT)
    assert st["sound_volume"] == 0
    scr.idx = kinds.index("snd_pack")
    scr.handle(Action.RIGHT)
    assert st["sound_pack"] == "8bit" and previews[-1] == "8bit:select"
    assert scr._row_text(scr.rows[scr.idx])[1] == "8-Bit"
    scr.idx = kinds.index("snd_scroll")
    scr.handle(Action.RIGHT)
    assert st["sound_scroll"] == "full"
    # per action: ◀/▶ change it (and play it); Enter only plays it
    coin = kinds.index("snd_ev") + S.EVENTS.index("coin")
    scr.idx = coin
    assert scr._row_text(scr.rows[coin])[1] == "pack sound (8-Bit · coin inserted)"
    scr.handle(Action.RIGHT)
    assert st["sound_overrides"] == {"coin": "off"}
    assert scr._row_text(scr.rows[coin])[1] == "silent"
    scr.handle(Action.RIGHT)
    assert st["sound_overrides"] == {"coin": "classic:coin"}
    assert previews[-1] == "classic:coin"
    previews.clear()
    scr.handle(Action.SELECT)
    assert st["sound_overrides"] == {"coin": "classic:coin"} and previews == ["classic:coin"]
    scr.handle(Action.LEFT)
    scr.handle(Action.LEFT)
    assert "coin" not in st["sound_overrides"]          # back to the pack's sound


# -- CC0 pack installer -----------------------------------------------------------
def _fake_zip(spec, extra=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Pack/" + spec["license"], "CC0 license text")
        for fn in spec["events"].values():
            zf.writestr(f"Pack/{spec['folders'][0]}/{fn}", b"RIFF")
        for name in extra:
            zf.writestr(name, b"RIFF")
    return buf.getvalue()


def test_fetch_sounds_install(tmp_path, monkeypatch):
    F = _fetch_sounds()
    spec = dict(F.PACKS["retro-512"])
    data = _fake_zip(spec, extra=[f"Pack/{spec['folders'][1]}/extra.wav",
                                  f"Pack/{spec['folders'][1]}/thing_loop.wav",
                                  "Pack/Explosions/boom.wav"])
    spec["sha256"] = F.sha256(data)
    monkeypatch.setitem(F.PACKS, "retro-512", spec)
    r = F.install_pack("retro-512", tmp_path, get=lambda url: data)
    assert r.status == "installed"
    folder = tmp_path / "retro-512"
    assert (folder / "extra.wav").is_file()
    assert not (folder / "thing_loop.wav").exists() and not (folder / "boom.wav").exists()
    assert "CC0 license text" in (folder / "LICENSE.txt").read_text()
    lib = S.Library.load(tmp_path)
    assert lib.packs["retro-512"].name == "Retro 512"
    assert set(lib.packs["retro-512"].events) == set(S.EVENTS)
    assert F.install_pack("retro-512", tmp_path, get=lambda url: b"").status == "exists"


def test_fetch_sounds_rejects_bad_download(tmp_path):
    F = _fetch_sounds()
    r = F.install_pack("kenney-interface", tmp_path, get=lambda url: b"not the zip")
    assert r.status == "FAILED" and "SHA-256" in r.detail
    assert not (tmp_path / "kenney-interface").exists()


def test_fetch_sounds_packs_map_every_action():
    F = _fetch_sounds()
    for spec in F.PACKS.values():
        assert set(spec["events"]) == set(S.EVENTS)
        assert spec["url"].startswith("https://opengameart.org/")
