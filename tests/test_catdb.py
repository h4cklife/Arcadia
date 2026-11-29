"""Category database matching (no network)."""

from __future__ import annotations

import zipfile
import zlib

from arcadia.common import catdb

DAT = '''clrmamepro (
\tname "Nintendo - Nintendo Entertainment System"
)

game (
\tcomment "Castlevania II - Simon's Quest (USA)"
\tgenre "Platform"
\trom ( crc 11111111 )
)

game (
\tcomment "Super Mario Bros. 3 (USA) (Rev 1)"
\tgenre "Platform"
\trom ( crc 22222222 )
)

game (
\tcomment "Tetris (USA)"
\tgenre "Puzzle"
\trom ( crc ABCDEF01 )
)
'''


def test_parse_dat_and_genre_mapping():
    entries = catdb.parse_dat(DAT)
    assert entries[0] == ("Castlevania II - Simon's Quest (USA)", "Platform", ["11111111"])
    assert catdb.map_console_genre("Shoot'em Up") == "Shooter"
    assert catdb.map_console_genre("Role-playing (RPG)") == "RPG"
    assert catdb.map_console_genre("Educational") == "Other"


def test_catver_parse_and_mapping():
    cv = catdb.parse_catver("[FOLDER_SETTINGS]\nRootFolderIcon mame\n[Category]\n"
                            "pacman=Maze / Collect\nffight=Platform / Fighter Scrolling\n"
                            "contra=Platform / Shooter Scrolling\nsf2=Fighter / Versus\n"
                            "x=Arcade / Pinball * Mature *\n[VerAdded]\npacman=.37b\n")
    assert cv["pacman"] == "Maze / Collect"            # [VerAdded] ignored
    assert catdb.map_catver(cv["ffight"]) == "Beat 'em up"
    assert catdb.map_catver(cv["contra"]) == "Shooter"
    assert catdb.map_catver(cv["sf2"]) == "Fighting"
    assert catdb.map_catver(cv["x"]) == "Pinball"
    assert catdb.map_catver("Platform / Run Jump") == "Platformer"
    assert catdb.map_catver("Electromechanical / Misc") == "Other"


def test_title_normalization_handles_old_filenames():
    n = catdb.normalize_title
    assert n("Super_mario_brothers3") == n("Super Mario Bros. 3 (USA) (Rev 1)")
    assert n("Wizards_n_warriors") == n("Wizards & Warriors (USA)")
    assert n("Krion_conquest") == n("Krion Conquest, The (USA)")
    assert "castlevania2" in catdb.title_keys("Castlevania II - Simon's Quest (USA)")
    assert n("1943") == "1943"


def test_console_db_crc_first_then_title():
    db = catdb.ConsoleDB(catdb.parse_dat(DAT))
    assert db.match({"ABCDEF01"}, "renamed file") == ("Puzzle", "Tetris (USA)", "crc")
    assert db.match(set(), "Castlevania2")[0] == "Platformer"
    assert db.match(set(), "Super_mario_brothers3")[2] == "title"
    assert db.match(set(), "Totally Unknown") is None


def test_rom_crcs_header_strip_byteswap_and_zip(tmp_path):
    body = bytes(range(256)) * 64
    nes = tmp_path / "g.nes"
    nes.write_bytes(b"NES\x1a" + b"\x00" * 12 + body)
    assert f"{zlib.crc32(body):08X}" in catdb.rom_crcs(nes, "nes")

    smc = tmp_path / "g.smc"
    smc.write_bytes(b"\x00" * 512 + body)
    assert f"{zlib.crc32(body):08X}" in catdb.rom_crcs(smc, "snes")

    z64 = b"\x80\x37\x12\x40" + body
    v64 = bytearray(z64)
    v64[0::2], v64[1::2] = z64[1::2], z64[0::2]
    n64 = tmp_path / "g.v64"
    n64.write_bytes(bytes(v64))
    assert f"{zlib.crc32(z64):08X}" in catdb.rom_crcs(n64, "n64")

    zp = tmp_path / "pacman.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("pacman.6e", body)
    assert f"{zlib.crc32(body):08X}" in catdb.rom_crcs(zp, "arcade")
    assert catdb.rom_crcs(tmp_path / "missing.nes", "nes") == set()
