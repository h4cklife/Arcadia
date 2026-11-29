"""Game details (year/publisher/players/…), arcade descriptions, play stats."""

from __future__ import annotations

import json
import time

from arcadia.common import gameinfo as gi
from arcadia.common.models import ContentItem, ContentKind

YEAR_DAT = '''clrmamepro (
\tname "Nintendo - Nintendo Entertainment System"
)

game (
\tcomment "Mega Man 2 (Japan)"
\treleaseyear "1988"
\trom ( crc 11111111 )
)

game (
\tcomment "Mega Man 2 (USA)"
\treleaseyear "1989"
\trom ( crc 22222222 )
)
'''
USERS_DAT = '''game (
\tcomment "Mega Man 2 (USA)"
\tusers 1
\trom ( crc 22222222 )
)
'''


def test_parse_field_dat_quoted_and_unquoted():
    assert gi.parse_field_dat(YEAR_DAT, "releaseyear")[1] == (
        "Mega Man 2 (USA)", "1989", ["22222222"])
    assert gi.parse_field_dat(USERS_DAT, "users") == [
        ("Mega Man 2 (USA)", "1", ["22222222"])]


def test_field_db_crc_first_then_title_prefers_usa():
    db = gi.FieldDB(gi.parse_field_dat(YEAR_DAT, "releaseyear"))
    assert db.lookup({"11111111"}, "whatever") == ("1988", "db")    # exact dump wins
    assert db.lookup(set(), "Megaman2") == ("1989", "title")        # USA over Japan
    assert db.lookup(set(), "Unknown Game") is None


def test_console_info_combines_fields():
    dbs = {"releaseyear": gi.FieldDB(gi.parse_field_dat(YEAR_DAT, "releaseyear")),
           "maxusers": gi.FieldDB(gi.parse_field_dat(USERS_DAT, "users"))}
    info = gi.console_info(dbs, {"22222222"}, "Megaman2")
    assert (info.year, info.players, info.source) == ("1989", 1, "db")


def test_parse_mame_xml_and_history(tmp_path):
    xml = tmp_path / "m.xml"
    xml.write_text('<?xml version="1.0"?><mame>'
                   '<game name="pacman"><description>Pac-Man (Midway)</description>'
                   '<year>1980</year><manufacturer>[Namco] (Midway license)</manufacturer>'
                   '<input players="2" buttons="0"/></game>'
                   '<game name="other"><year>1999?</year></game></mame>')
    games = gi.parse_mame_xml(xml, {"pacman"})
    assert set(games) == {"pacman"}
    p = games["pacman"]
    assert (p.year, p.publisher, p.players) == ("1980", "Namco (Midway license)", 2)

    hist = ("$info=pacman,pacmanjp,\n$bio\n\nPac-Man (c) 10/1980 Namco.\n\n\n"
            "The seminal maze game.\n\nEat all the dots.\n\n- TRIVIA -\n\nlots\n$end\n")
    h = gi.parse_history(hist, max_chars=40)
    assert h["pacman"] == "The seminal maze game. Eat all the dots."
    assert h["pacmanjp"] == h["pacman"]


def test_save_load_round_trip_skips_empty(tmp_path):
    path = tmp_path / "gameinfo.json"
    gi.save_gameinfo(path, {"a": gi.GameInfo(year="1989", players=2),
                            "b": gi.GameInfo()})
    back = gi.load_gameinfo(path)
    assert set(back) == {"a"} and back["a"].players == 2
    assert gi.load_gameinfo(tmp_path / "missing.json") == {}


def test_runtime_log_and_dir(tmp_path):
    log = tmp_path / "Arkanoid.lrtl"
    log.write_text(json.dumps({"runtime": "1:25:50", "last_played": "2026-11-26 14:36:54",
                               "play_count": "3"}))
    stats = gi.read_runtime_log(log)
    assert (stats.runtime, stats.play_count) == (5150, 3)
    assert time.localtime(stats.last_played).tm_year == 2026
    assert gi.read_runtime_log(tmp_path / "nope.lrtl") is None
    assert gi.runtime_log_dir({}, tmp_path) == tmp_path / "playlists" / "logs"
    assert gi.runtime_log_dir({"runtime_log_directory": "/x"}, tmp_path) == gi.Path("/x")


def test_info_lines():
    info = gi.GameInfo(year="1989", publisher="Capcom", developer="Capcom",
                       players=1, franchise="Mega Man", rating="E")
    stats = gi.PlayStats(play_count=12, runtime=3 * 3600 + 600, last_played=0)
    lines = gi.info_lines(info, "Platformer", stats, saves=2)
    assert lines == ["1989 · Capcom", "1 player · Platformer · Rated E",
                     "Series: Mega Man", "Played 12× · 3h 10m", "2 saves"]
    stats.last_played = time.time() - 3 * 86400
    assert gi.info_lines(info, "", stats)[-1].endswith("· 3 days ago")
    assert gi.info_lines(None, "Puzzle") == ["Puzzle"]
    assert "Developer: Konami" in gi.info_lines(
        gi.GameInfo(publisher="Ultra", developer="Konami"))


def test_info_provider_caches_and_invalidates(tmp_path):
    item = ContentItem(id="rom:nes:T", title="T", kind=ContentKind.ROM,
                       target="/r/T.nes", section="Roms", console="nes")
    infos = {"rom:nes:T": gi.GameInfo(year="1989", description="A game.")}
    prov = gi.InfoProvider(infos)
    lines, desc = prov.details(item)
    assert lines == ["1989"] and desc == "A game."
    infos["rom:nes:T"] = gi.GameInfo(year="2000")
    assert prov.details(item)[0] == ["1989"]          # cached
    prov.invalidate()
    assert prov.details(item)[0] == ["2000"]
