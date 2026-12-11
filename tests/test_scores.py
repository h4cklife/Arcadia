"""Scoreboard: save-state readers, recipes, score history, board, view, settings."""

from __future__ import annotations

import io
import os
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from arcadia.common import config as cfgmod
from arcadia.common import saves
from arcadia.common import scores as S
from arcadia.common.categories import CategoryMap
from arcadia.common.favorites import Favorites
from arcadia.common.models import ContentItem, ContentKind
from arcadia.hw.controls import Action

ROOT = Path(__file__).resolve().parent.parent


# -- synthetic save files ------------------------------------------------------------------
def rzip(raw: bytes, chunk: int = 0x20000) -> bytes:
    out = io.BytesIO()
    out.write(b"#RZIPv\x01#" + struct.pack("<IQ", chunk, len(raw)))
    for i in range(0, len(raw), chunk):
        z = zlib.compress(raw[i:i + chunk])
        out.write(struct.pack("<I", len(z)) + z)
    return out.getvalue()


def rastate(core: bytes) -> bytes:
    pad = (8 - len(core) % 8) % 8
    return (b"RASTATE\x01" + b"MEM " + struct.pack("<I", len(core)) + core + b"\0" * pad
            + b"END " + struct.pack("<I", 0))


def nes_state(ram: bytes) -> bytes:
    core = (b"NST\x1a" + struct.pack("<I", 0) + b"CPU\x00" + struct.pack("<I", 0)
            + b"RAM\x00" + struct.pack("<I", 0x801) + b"\x00" + ram)
    return rzip(rastate(core))


def snes_state(ram: bytes) -> bytes:
    core = b"#!s9xsnp:0012\nNAM:000004:abcdCPU:000002:xxRAM:%06d:" % len(ram) + ram
    return rastate(core)                                  # uncompressed is fine too


def nes_ram(**pokes) -> bytearray:
    ram = bytearray(0x800)
    for addr, data in pokes.items():
        a = int(addr[1:], 16)
        ram[a:a + len(data)] = data
    return ram


# -- readers --------------------------------------------------------------------------------
def test_unrzip_and_passthrough():
    raw = os.urandom(300_000)
    assert S.unrzip(rzip(raw, chunk=65536)) == raw
    assert S.unrzip(b"plain") == b"plain"


def test_nes_and_snes_ram(tmp_path):
    ram = nes_ram(a053=b"\x09\x99\x02")
    p = tmp_path / "Tetris.state"
    p.write_bytes(nes_state(bytes(ram)))
    got = S.state_memory(p, "nes")
    assert len(got) == 0x800 and got[0x53:0x56] == b"\x09\x99\x02"
    sram = bytearray(131072)
    sram[0x12A3:0x12A6] = (6330).to_bytes(3, "little")
    q = tmp_path / "BreakThru.state"
    q.write_bytes(snes_state(bytes(sram)))
    assert S.state_memory(q, "snes")[0x12A3:0x12A6] == (6330).to_bytes(3, "little")
    assert S.state_memory(tmp_path / "missing.state", "nes") is None
    junk = tmp_path / "junk.state"
    junk.write_bytes(b"#RZIPv\x01#" + b"\xff" * 40)
    assert S.state_memory(junk, "nes") is None            # corrupt: no crash
    assert S.state_memory(p, "n64") is None


@pytest.mark.parametrize("enc,data,want", [
    ("digits_be", bytes([0, 0, 7, 4, 8, 0]), 7480),
    ("digits_le", bytes([0, 5, 2, 4, 1, 0]), 14250),
    ("bcd_be", bytes.fromhex("029909"), 29909),
    ("bcd_le", bytes.fromhex("70130100"), 11370),
    ("bin_le", (6330).to_bytes(3, "little"), 6330),
    ("bin_be", (6330).to_bytes(2, "big"), 6330),
])
def test_decode_encodings(enc, data, want):
    assert S.decode(data, S.Field(0, len(data), enc)) == want


def test_decode_scale_add_chars_and_bad_data():
    assert S.decode(bytes([3, 9, 4, 0]), S.Field(0, 4, "digits_le", scale=10)) == 4930
    assert S.decode(b"\x03", S.Field(0, 1, add=1)) == 4
    name = bytes([1, 19, 8, 12, 5, 25])                     # ASHLEY in Tetris' charset
    assert S.decode(name, S.Field(0, 6, "chars", charset="tetris_nes")) == "ASHLEY"
    assert S.decode(bytes([14, 0, 0]), S.Field(0, 3, "chars", charset="asteroids")) == "D"
    assert S.decode(b"\x1a", S.Field(0, 1, "bcd_be")) is None          # not BCD
    assert S.decode(b"\x0b", S.Field(0, 1, "digits_be")) is None       # not a digit
    assert S.decode(b"\x01", S.Field(5, 2)) is None                    # out of range
    table = S.Field(0, 2, "bcd_le", stride=2, scale=10)
    assert S.decode(bytes.fromhex("90040000"), table, 0) == 4900


# -- recipes --------------------------------------------------------------------------------
def test_shipped_recipes_parse():
    recipes = {r.key: r for r in S.load_recipes(ROOT / "config" / "score_recipes.toml")}
    assert {"tetris_nes", "pacman_nes", "galaga_nes", "pacman_arcade",
            "asteroids_arcade", "breakthru_snes"} <= set(recipes)
    t = recipes["tetris_nes"]
    assert t.entries == 3 and t.t_name.charset == "tetris_nes" and t.scores[0].enc == "bcd_le"
    assert recipes["pacman_arcade"].source == "hi" and "pacman" in recipes["pacman_arcade"].romsets
    assert recipes["smb_nes"].verified is True and recipes["smb_nes"].scores[0].scale == 10
    n43 = recipes["n1943_nes"]
    assert n43.scores[0].addr == 0x0770 and n43.scores[0].length == 7 and n43.scores[0].enc == "digits_be"
    assert n43.entries == 0 and n43.t_score is None


def test_mario_scores_from_ram():
    r = {x.key: x for x in S.load_recipes(ROOT / "config" / "score_recipes.toml")}
    # Super Mario Bros.: 000200 on screen is stored as digits 0,0,0,0,2,0 (no last 0)
    mem = bytearray(0x800)
    mem[0x07DD:0x07E3] = bytes([0, 0, 0, 0, 2, 0])
    mem[0x07D7:0x07DD] = bytes([0, 0, 1, 2, 3, 4])
    assert S.current_entry(bytes(mem), r["smb_nes"]).score == 200
    assert S.table_entries(bytes(mem), r["smb_nes"])[0].score == 12340
    # Mario Bros.: player 1 at $0095 and TOP at $0091, 3 BCD bytes each
    mem = bytearray(0x800)
    mem[0x0095:0x0098] = bytes([0x01, 0x23, 0x50])
    mem[0x0091:0x0094] = bytes([0x09, 0x87, 0x65])
    assert S.current_entry(bytes(mem), r["mariobros_nes"]).score == 12350
    assert S.table_entries(bytes(mem), r["mariobros_nes"])[0].score == 98765


def test_arkanoid_score_from_ram_then_screen():
    r = {x.key: x for x in S.load_recipes(ROOT / "config" / "score_recipes.toml")}["arkanoid_nes"]
    ram = bytearray(0x800)
    ram[0x0366:0x036C] = bytes([0, 5, 0, 0, 0, 0])                 # HIGH SCORE 50000
    nmt = bytearray([0x2D]) * 0x800                                 # blank screen
    nmt[0x0064:0x0068] = bytes([6, 1, 7, 0])                        # title: 1UP "6170"
    # after GAME OVER: RAM score cleared -> read from the screen's tile map
    mem = S.MemImage(bytes(ram), nmt=bytes(nmt))
    assert S.current_entry(mem, r).score == 6170
    assert S.table_entries(mem, r)[0].score == 50000
    # while playing: RAM wins
    ram[0x0370:0x0376] = bytes([0, 0, 0, 3, 2, 0])
    assert S.current_entry(S.MemImage(bytes(ram), nmt=bytes(nmt)), r).score == 320
    # in-game screen (walls/bricks, not digits) and no tile map -> nothing
    ram[0x0370:0x0376] = bytes(6)
    assert S.current_entry(S.MemImage(bytes(ram), nmt=bytes([0x40]) * 0x800), r) is None
    assert S.current_entry(bytes(ram), r) is None


def test_nes_nametable_from_snapshot():
    import struct
    body = b"\x00" + bytes(range(256)) * 8
    ppu = b"REG\x00" + struct.pack("<I", 1) + b"\x00" + b"NMT\x00" + struct.pack("<I", len(body)) + body
    snap = b"NST\x1a" + b"PPU\x00" + struct.pack("<I", len(ppu)) + ppu
    assert S.nes_nametable(snap) == bytes(range(256)) * 8
    assert S.nes_nametable(b"NST\x1a") is None


def test_fields_list_base_and_when():
    # a list of places, tried in order; tile digits with an offset and a blank tile
    f = S.Field.list_from_raw([{"mem": "nmt", "addr": 0, "len": 4, "enc": "digits_be",
                                "base": 0x30, "blank": 0x20}, {"addr": 2, "len": 1}])
    assert len(f) == 2 and f[0].base == 0x30 and f[1].mem == "ram"
    nmt = bytes([0x20, 0x34, 0x30, 0x30])
    assert S.decode(S.MemImage(b"", nmt=nmt), f[0]) == 400
    assert S.decode(S.MemImage(b"", nmt=bytes([0x2D, 0x34, 0x30, 0x30])), f[0]) is None
    # "when": read only if RAM[when_addr] == when (whose turn, in swapping games)
    w = S.Field(0, 1, "bin_le", when_addr=1, when=0)
    assert S.decode(bytes([7, 0]), w) == 7 and S.decode(bytes([7, 1]), w) is None


def test_two_player_recipes_shipped():
    R = {x.key: x for x in S.load_recipes(ROOT / "config" / "score_recipes.toml")}
    two = {k for k, r in R.items() if r.scores2}
    assert {"arkanoid_nes", "smb_nes", "mariobros_nes", "pacman_nes", "galaga_nes",
            "mspacman_nes", "pinball_nes"} <= two
    assert not R["tetris_nes"].scores2 and not R["n1943_nes"].scores2   # 1-player games
    ram = bytearray(0x800)
    # Ms. Pac-Man swaps: $00D0 = whoever plays, $03A0 = the other; $00C7 = whose turn
    ram[0x00D0:0x00D4] = bytes([0x40, 0x02, 0, 0])        # 240 (playing)
    ram[0x03A0:0x03A4] = bytes([0x80, 0x03, 0, 0])        # 380 (waiting)
    ram[0x00C7] = 1                                       # player 2's turn
    got = [(e.score, e.player) for e in S.current_entries(bytes(ram), R["mspacman_nes"])]
    assert got == [(380, 1), (240, 2)]
    ram[0x00C7] = 0
    got = [(e.score, e.player) for e in S.current_entries(bytes(ram), R["mspacman_nes"])]
    assert got == [(240, 1), (380, 2)]
    # Super Mario Bros.: Luigi right after Mario, same encoding (x10)
    ram = bytearray(0x800)
    ram[0x07E3:0x07E9] = bytes([0, 0, 5, 6, 7, 8])
    assert [(e.score, e.player) for e in S.current_entries(bytes(ram), R["smb_nes"])] == \
        [(56780, 2)]
    # Pac-Man: from the in-game panel (tiles $30-$39, $20 blank)
    nmt = bytearray([0x2D]) * 0x800
    nmt[0x0136:0x013D] = b"    400"
    nmt[0x01B6:0x01BD] = b"     50"
    got = S.current_entries(S.MemImage(bytes(0x800), nmt=bytes(nmt)), R["pacman_nes"])
    assert [(e.score, e.player) for e in got] == [(400, 1), (50, 2)]


def test_bomberman_live_score_and_title_top():
    # Bomberman (NES): HUD "TIME 199  1200  LEFT 0" live in-round (checked
    # against a real mid-round save), and the title screen's "TOP" record
    # after a game ends (checked against a real save: "TOP......2500") —
    # both read from the screen's tile map, ASCII digit tiles.
    r = {x.key: x for x in S.load_recipes(ROOT / "config" / "score_recipes.toml")}["bomberman_nes"]
    nmt = bytearray(0x800)
    nmt[0x0050:0x0054] = b"1200"
    mem = S.MemImage(bytes(0x800), nmt=bytes(nmt))
    assert S.current_entry(mem, r).score == 1200
    # Off-round (e.g. the title screen draws something else at that spot):
    # non-digit tiles there must read as nothing, not garbage.
    assert S.current_entry(S.MemImage(bytes(0x800), nmt=bytes([0xDD] * 0x800)), r) is None

    nmt2 = bytearray(0x800)
    nmt2[0x0351:0x0355] = b"2500"
    assert S.table_entries(S.MemImage(bytes(0x800), nmt=bytes(nmt2)), r)[0].score == 2500


def test_1943_score_from_ram():
    # 1943 NES keeps the score as one digit per byte at $0770-$0776 (33,300 here)
    r = {x.key: x for x in S.load_recipes(ROOT / "config" / "score_recipes.toml")}["n1943_nes"]
    mem = bytearray(0x800)
    mem[0x0770:0x0777] = bytes([0, 0, 3, 3, 3, 0, 0])
    assert S.current_entry(bytes(mem), r).score == 33300
    assert S.current_entry(bytes(0x800), r) is None          # 0 points -> nothing recorded
    assert S.load_recipes("/nonexistent.toml") == []


def _item(console, stem, ext=".nes"):
    return ContentItem(id=f"rom:{console}:{stem}", title=stem, kind=ContentKind.ROM,
                       target=f"/r/{console}/{stem}{ext}", section="Roms", console=console,
                       metadata={"console_title": console.upper()})


def test_match_by_crc_and_romset():
    recipes = S.load_recipes(ROOT / "config" / "score_recipes.toml")
    crcs = {"/r/nes/Tetris.nes": {"6C538829"}, "/r/nes/Other.nes": {"12345678"}}
    of = lambda it: crcs.get(it.target, set())
    assert S.match_recipe(_item("nes", "Tetris"), recipes, of).key == "tetris_nes"
    assert S.match_recipe(_item("nes", "Other"), recipes, of) is None
    assert S.match_recipe(_item("arcade", "pacman", ".zip"), recipes, of).key == "pacman_arcade"
    assert S.match_recipe(_item("n64", "Mario", ".z64"), recipes, of) is None


# -- score history ----------------------------------------------------------------------------
def test_scorebook_record_dedupe_keep_initials_hidden(tmp_path):
    book = S.ScoreBook(tmp_path / "sb.json", keep=3)
    assert book.record("g", S.Entry(100), "a@1")
    assert not book.record("g", S.Entry(100), "a@1")                 # same save: once
    for i, v in enumerate((500, 300, 50, 900)):
        (tmp_path / f"s{i}").write_bytes(b"x")
        book.record("g", S.Entry(v), S.ScoreBook.src_key(tmp_path / f"s{i}"))
    assert [e.score for e in book.entries("g")] == [900, 500, 300]  # best 3 kept
    assert book.set_initials(tmp_path / "s3", "ash")                 # that save's score
    book.set_hidden("nes:tetris_nes", True)
    book.save()
    back = S.ScoreBook.load(tmp_path / "sb.json")
    assert back.entries("g")[0].initials == "ASH" and "nes:tetris_nes" in back.hidden
    assert back.clear("g") == 3 and back.entries("g") == []
    assert S.ScoreBook.load(tmp_path / "missing.json").games == {}


def test_merge_combines_names_and_sorts():
    table = [S.Entry(29909, "ASHLEY", level=5), S.Entry(19908, "DB", level=5)]
    recs = [S.Entry(29909, initials="ASH", level=5, origin="arcadia"),
            S.Entry(40000, initials="ZZZ", origin="arcadia")]
    top = S.merge(table, recs, 5)
    assert [e.score for e in top] == [40000, 29909, 19908]
    assert top[1].label() == "ASHLEY · ASH" and top[0].label() == "ZZZ"
    assert S.Entry(5).label() == "---"
    assert len(S.merge(table, recs, 2)) == 2


# -- the board ----------------------------------------------------------------------------------
class FakeStore:
    def __init__(self, slots=None, others=None):
        self._slots, self._others = slots or {}, others or {}

    def slots(self, console, target):
        return self._slots.get(target, [])

    def other_saves(self, console, target):
        return self._others.get(target, [])


def _slot(path, n=0, initials=""):
    return SimpleNamespace(slot=n, path=Path(path), saved_at=Path(path).stat().st_mtime,
                           initials=initials)


def _board(tmp_path):
    recipes = S.load_recipes(ROOT / "config" / "score_recipes.toml")
    tetris = tmp_path / "Tetris.state"
    ram = nes_ram(a053=bytes.fromhex("091203"),                 # current 31209 (BCD LE)
                  a064=b"\x07",
                  a700=bytes([1, 19, 8, 12, 5, 25]), a730=bytes.fromhex("029909"),
                  a748=b"\x05")
    tetris.write_bytes(nes_state(bytes(ram)))
    tetris2 = tmp_path / "Tetris_copy.state"                    # same game, other file
    tetris2.write_bytes(nes_state(bytes(nes_ram(a053=bytes.fromhex("000500")))))
    hi = tmp_path / "pacman.hi"
    hi.write_bytes(bytes.fromhex("10480000") + bytes(7))
    items = [_item("nes", "Tetris"), _item("nes", "Tetris_copy"), _item("nes", "Nothing"),
             _item("arcade", "pacman", ".zip")]
    store = FakeStore(
        slots={"/r/nes/Tetris.nes": [_slot(tetris, initials="ASH")],
               "/r/nes/Tetris_copy.nes": [_slot(tetris2)]},
        others={"/r/arcade/pacman.zip": [SimpleNamespace(label="High scores", path=hi)]})
    crcs = lambda it: {"6C538829"} if "Tetris" in it.target else set()
    book = S.ScoreBook(tmp_path / "sb.json")
    return S.Scoreboard(recipes, store, book, crcs), items, book


def test_board_reads_tables_records_and_merges_duplicates(tmp_path):
    board, items, book = _board(tmp_path)
    games = {g.item_id: g for g in board.refresh(items, entries=5, order="score")}
    assert set(games) == {"nes:tetris_nes", "arcade:pacman_arcade"}
    tet = games["nes:tetris_nes"]
    assert tet.title == "Tetris"
    assert [(e.label(), e.score, e.level) for e in tet.entries] == [
        ("ASH", 31209, 7), ("ASHLEY", 29909, 5), ("---", 500, 0)]
    assert games["arcade:pacman_arcade"].entries[0].score == 4810
    assert len(book.entries("rom:nes:Tetris")) == 1                # recorded once
    board.refresh(items)
    assert len(book.entries("rom:nes:Tetris")) == 1                # still once
    assert (tmp_path / "sb.json").is_file()


def test_board_hidden_and_order(tmp_path):
    board, items, book = _board(tmp_path)
    book.set_hidden("nes:tetris_nes", True)
    assert [g.title for g in board.refresh(items, order="az")] == ["Pac-Man"]


def test_record_quit(tmp_path):
    board, items, book = _board(tmp_path)
    slot = board.store.slots("nes", "/r/nes/Tetris.nes")[0]
    assert board.record_quit(items[0], slot) is True
    assert board.record_quit(items[0], slot) is False              # same save
    assert board.record_quit(items[2], slot) is False              # no recipe
    assert board.record_quit(items[0], None) is False


def test_initials_only_for_the_save_just_made(tmp_path):
    import os
    st = tmp_path / "Ark.state"
    st.write_bytes(b"old")
    os.utime(st, (1000, 1000))
    book = S.ScoreBook(tmp_path / "sb.json")
    book.record("g", S.Entry(6170), S.ScoreBook.src_key(st))       # earlier game
    st.write_bytes(b"new")                                          # same file, new save
    os.utime(st, (2000, 2000))
    book.record("g", S.Entry(22660), S.ScoreBook.src_key(st))
    assert book.set_initials(st, "ash")
    e = {x.score: x.initials for x in book.entries("g")}
    assert e == {22660: "ASH", 6170: ""}


def test_two_player_scores_recorded_separately(tmp_path):
    book = S.ScoreBook(tmp_path / "sb.json")
    st = tmp_path / "Ark.state"
    st.write_bytes(b"x")
    src = S.ScoreBook.src_key(st)
    assert book.record("g", S.Entry(6170), src, initials="ash")
    assert book.record("g", S.Entry(1670, player=2), src, initials="ash")
    assert not book.record("g", S.Entry(1670, player=2), src)              # once per save
    book.set_initials(st, "db")                           # initials belong to player 1
    assert book.has_record(st, 1) and book.has_record(st, 2) and not book.has_record(st, 3)
    book.save()
    e = {x.score: x for x in S.ScoreBook.load(tmp_path / "sb.json").entries("g")}
    assert e[6170].initials == "DB" and e[6170].player == 1
    assert e[1670].initials == "" and e[1670].player == 2 and e[1670].label() == "2UP"
    top = S.merge([], list(e.values()), 5)
    assert [x.label() for x in top] == ["DB", "2UP"]
    assert book.set_initials(st, "kim", player=2)          # player 2's own prompt
    e = {x.score: x for x in book.entries("g")}
    assert e[1670].initials == "KIM" and e[6170].initials == "DB"


def test_arkanoid_two_players_from_save(tmp_path):
    r = {x.key: x for x in S.load_recipes(ROOT / "config" / "score_recipes.toml")}["arkanoid_nes"]
    ram = bytearray(0x800)
    ram[0x0370:0x0376] = bytes([0, 0, 0, 3, 5, 0])
    ram[0x0376:0x037C] = bytes([0, 0, 0, 1, 6, 0])
    assert [(e.score, e.player) for e in S.current_entries(S.MemImage(bytes(ram)), r)] == \
        [(350, 1), (160, 2)]
    # title screen after GAME OVER: both only on screen
    nmt = bytearray([0x2D]) * 0x800
    nmt[0x0064:0x0068] = bytes([6, 1, 7, 0])
    nmt[0x0079:0x007D] = bytes([1, 6, 7, 0])
    mem = S.MemImage(bytes(0x800), nmt=bytes(nmt))
    assert [(e.score, e.player) for e in S.current_entries(mem, r)] == [(6170, 1), (1670, 2)]
    # one player: no 2UP entry
    nmt[0x0079:0x007D] = bytes([0x2D] * 4)
    assert len(S.current_entries(S.MemImage(bytes(0x800), nmt=bytes(nmt)), r)) == 1
    # recipes without score2 only ever give player 1
    t = {x.key: x for x in S.load_recipes(ROOT / "config" / "score_recipes.toml")}["tetris_nes"]
    assert t.scores2 == []


# -- settings --------------------------------------------------------------------------------------
def test_config_scoreboard_settings(tmp_path):
    (tmp_path / "config").mkdir()
    p = tmp_path / "config" / "arcadia.toml"
    p.write_text("[ui]\n")
    c = cfgmod.load(root=tmp_path)
    assert (c.scoreboard, c.scoreboard_entries, c.scoreboard_speed, c.scoreboard_order,
            c.scoreboard_attract) == ("tab", 5, "normal", "recent", True)
    p.write_text('[ui]\nscoreboard = "BOTH"\nscoreboard_entries = 9\n'
                 'scoreboard_speed = "warp"\nscoreboard_attract = false\n'
                 'attract_boot_seconds = 1\n')
    c = cfgmod.load(root=tmp_path)
    assert (c.scoreboard, c.scoreboard_entries, c.scoreboard_speed,
            c.scoreboard_attract, c.attract_boot_seconds) == ("both", 5, "normal", False, 5)


# -- view ----------------------------------------------------------------------------------------
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
pygame = pytest.importorskip("pygame")
from arcadia.ui import scoreboard_view as V  # noqa: E402


@pytest.fixture(scope="module")
def fonts():
    pygame.init()
    f = lambda n, b=False: pygame.font.SysFont("dejavusansmono", n, bold=b)
    return {"small": f(20), "font": f(26), "big": f(44, True)}


def _games():
    return [S.BoardGame("nes:t", "Tetris", "NES",
                        [S.Entry(29909, "ASHLEY", level=5), S.Entry(19908, "DB", level=5)]),
            S.BoardGame("arcade:p", "Pac-Man", "Arcade", [S.Entry(4810)])]


def test_credit_roll_draws_and_loops(fonts):
    roll = V.CreditRoll(_games(), fonts, 1200)
    screen = pygame.Surface((1280, 720))
    for t in (0, 3.5, 60, 600):                              # any time, incl. after loops
        screen.fill((0, 0, 0))
        roll.draw(screen, (40, 150, 1200, 480), t, 40.0)
        assert screen.get_bounding_rect().height > 0     # something visible
    empty = V.CreditRoll([], fonts, 1200)
    assert empty.height > 0


def test_band_lines_and_draw(fonts):
    lines = V.band_lines(_games())
    assert lines[0].startswith("★ TETRIS") and "29,909" in lines[0] and "LV 5" in lines[0]
    screen = pygame.Surface((1280, 100))
    V.draw_band(screen, fonts["small"], lines, (300, 20, 600, 60), 7.9)
    V.draw_band(screen, fonts["small"], [], (300, 20, 600, 60), 0)


def test_play_scoreboard_times_out(fonts):
    screen = pygame.display.set_mode((320, 240))
    roll = V.CreditRoll(_games(), fonts, 240)
    assert V.play_scoreboard(pygame, screen, roll, 0.15, 40.0) == "timeout"


# -- F4 / F5 rows ----------------------------------------------------------------------------------
def _mgr(tmp_path):
    paths = saves.RetroArchPaths(tmp_path / "s", tmp_path / "v", info_dirs=[])
    return saves.SaveManager(saves.SaveSettings(), saves.SaveStore(paths, lambda c: ""),
                             tmp_path / "o.cfg")


def test_f4_scoreboard_rows(tmp_path):
    from arcadia.ui.options_screen import ConfigScreen
    st = {"scoreboard": "tab", "scoreboard_entries": 5, "scoreboard_speed": "normal",
          "scoreboard_order": "recent", "scoreboard_attract": True}
    scr = ConfigScreen(_mgr(tmp_path), CategoryMap(), [], items_provider=lambda: [],
                       sb_get=st.__getitem__, sb_set=st.__setitem__)
    scr.open()
    kinds = [r[0] for r in scr.rows]
    for kind, key, want in (("sb_display", "scoreboard", "band"),
                            ("sb_entries", "scoreboard_entries", 3),
                            ("sb_speed", "scoreboard_speed", "fast"),
                            ("sb_order", "scoreboard_order", "az"),
                            ("sb_attract", "scoreboard_attract", False)):
        scr.idx = kinds.index(kind)
        scr.handle(Action.RIGHT)
        assert st[key] == want, kind
    assert scr._row_text(scr.rows[kinds.index("sb_attract")])[1] == "off"


def test_f5_hide_and_clear(tmp_path):
    from arcadia.ui.options_screen import GameOptionsScreen
    board, items, book = _board(tmp_path)
    board.refresh(items)
    changed = []
    scr = GameOptionsScreen(_mgr(tmp_path), Favorites(), CategoryMap(), scoreboard=board,
                            on_scores_change=lambda: changed.append(1))
    scr.open(items[0])
    kinds = [r[0] for r in scr.rows]
    scr.idx = kinds.index("sb_show")
    scr.handle(Action.SELECT)
    assert "nes:tetris_nes" in book.hidden and changed
    scr.idx = [r[0] for r in scr.rows].index("sb_clear")
    scr.handle(Action.SELECT)                      # ask
    assert book.entries("rom:nes:Tetris")
    scr.handle(Action.SELECT)                      # confirm
    assert book.entries("rom:nes:Tetris") == []
    scr.open(items[2])                             # no recipe -> no scoreboard rows
    assert "sb_show" not in [r[0] for r in scr.rows]


# -- boot timer --------------------------------------------------------------------------------------
def test_play_boot_stop_after_reports_timeout():
    from arcadia.ui import bootscreen as bs
    screen = pygame.display.set_mode((320, 180))
    out = {}
    assert bs.play_boot(pygame, screen, "neon", loop=True, stop_after=0.2, outcome=out)
    assert out["why"] == "timeout"


# -- top scores in the game-details panel ------------------------------------------
def test_panel_lines_scores_empty_and_no_recipe():
    from arcadia.ui import scoreboard_view as sbv
    game = S.BoardGame("nes:arkanoid", "Arkanoid", "NES", [
        S.Entry(50000), S.Entry(22660, initials="ACE"),
        S.Entry(6170, initials="ACE"), S.Entry(1670, player=2)])
    lines = sbv.panel_lines("scores", game, 3)
    assert lines[0] == ("head", "★  HIGH SCORES  ★")
    assert [t for _s, t in lines[1:]] == ["1. 50,000  ---", "2. 22,660  ACE",
                                          "3.  6,170  ACE"]
    assert sbv.panel_lines("scores", game, 5)[-1] == ("row", "4.  1,670  2UP")
    assert sbv.panel_lines("scores", None, 3) == [("head", "★  HIGH SCORES  ★"),
                                                  ("dim", "no scores yet")]
    assert sbv.panel_lines("no_recipe") == [("dim", t) for t in sbv.NO_RECIPE_NOTE]
    assert sbv.panel_lines("scores", game, 0) == []
    assert sbv.panel_lines("no_recipe", n=0) == []
    assert sbv.panel_lines("hidden", game, 3) == []


def test_cached_recipe_never_reads_the_rom(tmp_path):
    calls = []
    sb = S.Scoreboard([], None, S.ScoreBook(tmp_path / "b.json"),
                           lambda it: calls.append(it) or set())
    it = SimpleNamespace(id="rom:nes:x", console="nes", target=str(tmp_path / "x.nes"),
                         title="X", metadata={})
    assert sb.cached_recipe(it) is S.Scoreboard._UNKNOWN and calls == []
    assert sb.recipe_for(it) is None
    assert sb.cached_recipe(it) is None


def test_scoreboard_details_setting_and_f4_row(tmp_path):
    from arcadia.common import config as cfgmod
    (tmp_path / "config").mkdir()
    p = tmp_path / "config" / "arcadia.toml"
    p.write_text("[ui]\n")
    assert cfgmod.load(root=tmp_path).scoreboard_details == 3
    for raw, want in (("5", 5), ("0", 0), ("4", 3), ('"x"', 3)):
        p.write_text(f"[ui]\nscoreboard_details = {raw}\n")
        assert cfgmod.load(root=tmp_path).scoreboard_details == want
    from arcadia.common import saves as savemod
    from arcadia.common.categories import CategoryMap
    from arcadia.hw.controls import Action
    from arcadia.ui.options_screen import ConfigScreen
    paths = savemod.RetroArchPaths(tmp_path / "s", tmp_path / "v", info_dirs=[])
    mgr = savemod.SaveManager(savemod.SaveSettings(),
                              savemod.SaveStore(paths, lambda c: ""), tmp_path / "o.cfg")
    st = {"scoreboard": "tab", "scoreboard_entries": 5, "scoreboard_speed": "normal",
          "scoreboard_order": "recent", "scoreboard_attract": True,
          "scoreboard_details": 3}
    scr = ConfigScreen(mgr, CategoryMap(), [], items_provider=lambda: [],
                       sb_get=lambda k: st[k], sb_set=lambda k, v: st.__setitem__(k, v))
    scr.open()
    scr.idx = [r[0] for r in scr.rows].index("sb_details")
    assert scr._row_text(scr.rows[scr.idx]) == ("In game details", "top 3")
    seen = []
    for _ in range(3):
        scr.handle(Action.RIGHT)
        seen.append(st["scoreboard_details"])
    assert seen == [5, 0, 3]


# -- Visual Pinball X (VPReg.ini) ---------------------------------------------------------
def _vpx_table(tmp_path, folder, ini_text=None):
    d = tmp_path / "vpx" / folder
    d.mkdir(parents=True)
    (d / f"{folder}.vpx").write_bytes(b"")
    if ini_text is not None:
        (d / "user").mkdir()
        (d / "user" / "VPReg.ini").write_text(ini_text)
    return ContentItem(id=f"rom:vpx:{folder}", title=folder, kind=ContentKind.ROM,
                       target=str(d / f"{folder}.vpx"), section="Roms", console="vpx",
                       metadata={"console_title": "Visual Pinball"})


def _hs_ini(scores, section="THE_BLIZZARD_OF_OZZ"):
    lines = ["[BlizzardOfOzz-Data]", "LUTImage=0", f"[{section}]"]
    for n, (s, name) in enumerate(scores, 1):
        lines += [f"HighScore{n}={s}", f"HighScore{n}Name={name}"]
    return "\n".join(lines + ["Credits=1", "TotalGamesPlayed=3"])   # no final newline


def test_read_vpreg_keeps_case_and_skips_junk(tmp_path):
    p = tmp_path / "VPReg.ini"
    p.write_text("﻿; comment\nstray=1\n[A]\nHS1 = 1,500\nHN1= Ace \n[B]\nx=1=2\n")
    assert S.read_vpreg(p) == {"A": {"HS1": "1,500", "HN1": "Ace"}, "B": {"x": "1=2"}}
    assert S.read_vpreg(tmp_path / "missing.ini") == {}


def test_vpx_builtin_reader_and_recipe(tmp_path):
    recipes = S.load_recipes(ROOT / "config" / "score_recipes.toml")
    blizz = _vpx_table(tmp_path, "Blizzard of Ozz",
                       _hs_ini([(1290857, "DAB"), (259435, "DAB"), ("1E+05", "AAA"),
                                (0, "BBB")]))
    r = S.match_recipe(blizz, recipes, lambda it: set())
    assert (r.key, r.section, r.entries) == ("auto:THE_BLIZZARD_OF_OZZ",
                                             "THE_BLIZZARD_OF_OZZ", 4)
    got = S.vpreg_entries(S.read_vpreg(S.vpreg_path(blizz)), r)
    assert [(e.score, e.name) for e in got] == [(1290857, "DAB"), (259435, "DAB"),
                                                (100000, "AAA")]          # 0 skipped
    lol = _vpx_table(tmp_path, "LoL", "[lol_pinball]\nHS1=9785000\nHN1=AAA\n"
                                      "HS2=6180000\nHN2=BBB\n")
    r = S.match_recipe(lol, recipes, lambda it: set())
    assert r.key == "lol_pinball_vpx" and r.entries == 5
    assert [(e.score, e.name) for e in S.vpreg_entries(
        S.read_vpreg(S.vpreg_path(lol)), r)] == [(9785000, "AAA"), (6180000, "BBB")]
    odd = _vpx_table(tmp_path, "Odd", "[x]\nTopScore=5\n")
    never = _vpx_table(tmp_path, "Never")                          # never played
    assert S.match_recipe(odd, recipes, lambda it: set()) is None
    assert S.match_recipe(never, recipes, lambda it: set()) is None


def test_vpx_recipe_by_table_name(tmp_path):
    p = tmp_path / "r.toml"
    p.write_text('[game.t]\ntitle = "T"\nconsole = "vpx"\nsource = "vpreg"\n'
                 'section = "S"\nvpx = ["My Table"]\n'
                 '[game.t.table]\nentries = 2\nscore = "Best{n}"\n')
    recipes = S.load_recipes(p)
    it = _vpx_table(tmp_path, "My Table", "[S]\nBest1=10\nBest2=5\n")
    r = S.match_recipe(it, recipes, lambda i: set())
    assert r.key == "t" and r.key_name == ""
    assert [(e.score, e.name) for e in S.vpreg_entries(
        S.read_vpreg(S.vpreg_path(it)), r)] == [(10, ""), (5, "")]


def test_new_entries_counts_duplicates():
    E = S.Entry
    before = [E(500, "AAA"), E(300, "DAB"), E(300, "DAB")]
    after = [E(900, "DAB"), E(500, "AAA"), E(300, "DAB"), E(300, "DAB"), E(300, "DAB")]
    assert [(e.score, e.name) for e in S.new_entries(before, after)] == [
        (900, "DAB"), (300, "DAB")]


def test_vpx_board_and_record_new_entries(tmp_path):
    import os
    recipes = S.load_recipes(ROOT / "config" / "score_recipes.toml")
    blizz = _vpx_table(tmp_path, "Blizzard of Ozz",
                       _hs_ini([(400000, "AAA"), (100000, "BBB")]))
    epic = _vpx_table(tmp_path, "Pirates Life - Epic Metal",
                      _hs_ini([(2000, "AAA")], section="PiratesLife2.0"))
    split = _vpx_table(tmp_path, "Pirates Life - Split Enz",
                       _hs_ini([(1000, "CCC")], section="PiratesLife2.0"))
    never = _vpx_table(tmp_path, "BrainScan")
    book = S.ScoreBook(tmp_path / "sb.json")
    board = S.Scoreboard(recipes, FakeStore(), book, lambda it: set())
    items = [blizz, epic, split, never]
    games = {g.item_id: g for g in board.refresh(items)}
    # one board entry per table folder (versions of a table stay separate)
    assert set(games) == {blizz.id, epic.id, split.id}
    assert games[split.id].title == "Pirates Life - Split Enz"
    assert [e.score for e in games[epic.id].entries] == [2000]

    ini = S.vpreg_path(blizz)
    board.before_launch(blizz)
    ini.write_text(_hs_ini([(1290857, "DAB"), (400000, "AAA"), (100000, "BBB")]))
    os.utime(ini, (5000, 5000))
    assert board.record_quit(blizz, None) is True
    assert [(e.score, e.initials) for e in book.entries(blizz.id)] == [(1290857, "DAB")]
    assert board.record_quit(blizz, None) is False              # no snapshot: once
    top = {g.item_id: g for g in board.refresh(items)}[blizz.id].entries
    assert [(e.label(), e.score) for e in top] == [("DAB", 1290857), ("AAA", 400000),
                                                   ("BBB", 100000)]   # merged, not twice
    # a game that doesn't make the list records nothing
    board.before_launch(blizz)
    os.utime(ini, (6000, 6000))
    assert board.record_quit(blizz, None) is False


def test_vpx_first_game_only_reads_the_list(tmp_path):
    recipes = S.load_recipes(ROOT / "config" / "score_recipes.toml")
    t = _vpx_table(tmp_path, "New")                            # no VPReg.ini yet
    book = S.ScoreBook(tmp_path / "sb.json")
    board = S.Scoreboard(recipes, FakeStore(), book, lambda it: set())
    board.before_launch(t)
    assert board.recipe_for(t) is None
    (S.vpreg_path(t).parent).mkdir()
    S.vpreg_path(t).write_text(_hs_ini([(100000, "AAA")]))   # the table's defaults
    assert board.record_quit(t, None) is False and book.entries(t.id) == []
    assert board.recipe_for(t).section == "THE_BLIZZARD_OF_OZZ"   # matched again
    assert [g.item_id for g in board.refresh([t])] == [t.id]
