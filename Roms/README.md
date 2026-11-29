# Roms

Arcadia does **not** include any games. Put ROMs you legally own here, one
folder per console — the folder name picks the emulator (see
`config/emulators.toml`):

| Folder | Console | Typical files |
|---|---|---|
| `nes/` | Nintendo Entertainment System | `.nes` `.fds` `.zip` |
| `snes/` | Super Nintendo | `.sfc` `.smc` `.zip` |
| `n64/` | Nintendo 64 | `.z64` `.n64` `.v64` `.zip` |
| `genesis/` | Sega Genesis / Mega Drive | `.md` `.gen` `.bin` `.zip` |
| `atari2600/` | Atari 2600 | `.a26` `.bin` `.zip` |
| `arcade/` | Arcade (MAME 2003-Plus romsets) | `<shortname>.zip` |
| `psx/` | PlayStation | `.cue` `.chd` `.pbp` |
| `pc/` | PC Games (Doom, Wolfenstein 3D, DOS) | `.wad`, a game folder, `.zip` |

Box art can sit next to a ROM (`<rom name>.png`) or in a `boxart/` subfolder.
`./install.sh` puts the freely distributable PC games (Doom shareware,
Freedoom, Wolfenstein 3D shareware) in `pc/`, and `scripts/fetch_test_roms.sh`
adds a GPL homebrew test ROM to `nes/`.

Nothing in this folder is committed to git (see `.gitignore` here).
