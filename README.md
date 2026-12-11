<div align="center">

# Arcadia

**A coin-operated arcade cabinet platform for Linux** — boots into a custom
front-end where players insert coins, build a credit balance and launch emulated
console and arcade games, classic PC games, built-in mini-games and web links.

![Version](https://img.shields.io/badge/version-0.4.0-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Linux-FCC624?logo=linux&logoColor=black)
![Raspberry Pi 5](https://img.shields.io/badge/Raspberry%20Pi%205-and%20x86__64-A22846?logo=raspberrypi&logoColor=white)
![pygame](https://img.shields.io/badge/UI-pygame-2EA44F?logo=python&logoColor=white)
![RetroArch](https://img.shields.io/badge/emulation-RetroArch-000000?logo=retroarch&logoColor=white)
![SQLite](https://img.shields.io/badge/ledger-SQLite-003B57?logo=sqlite&logoColor=white)
![Arduino](https://img.shields.io/badge/coin%20acceptor-Arduino-00878F?logo=arduino&logoColor=white)
![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC?logo=pytest&logoColor=white)

</div>

---

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Run](#run)
- [Adding games](#adding-games)
- [Using Arcadia](#using-arcadia)
- [Look and feel](#look-and-feel)
- [Saves, scores, details and categories](#saves-scores-details-and-categories)
- [Emulators](#emulators)
- [Arcade deck and controls](#arcade-deck-and-controls)
- [Credits and the coin acceptor](#credits-and-the-coin-acceptor)
- [Configuration](#configuration)
- [Development](#development)
- [Legal](#legal)

## Features

- 🪙 **Credits** — a crash-safe SQLite ledger (`creditd`) with a local socket
  API; real coins through a USB-serial coin acceptor (Arduino + DG600F) or a mock
  for development. Shown as currency or abstract credits.
- 🎮 **Emulated games** — NES, SNES, N64, Genesis, Atari 2600, arcade (MAME),
  PlayStation and more through RetroArch, one folder per console.
- 🎳 **Visual Pinball** — Visual Pinball X tables with deck buttons for
  flippers, nudges, launch, magna saves and coins, the backglass on a second
  screen, and their high scores on the Scoreboard. The installer downloads VPX;
  tables come from the VPX community.
- 🖥️ **PC games** — Doom, Freedoom, Wolfenstein 3D, Quake and DOS games; the
  installer adds the free shareware episodes and Freedoom.
- 🆓 **Free games out of the box** — 17 classic coin-ops released free by their
  owners (Robby Roto, Gridlee, the Exidy collection…) and freeware games: Cave
  Story, Mr. Boom (8-player party game), Rick Dangerous, Dinothawr.
- 🎰 **Mini-game SDK** — write your own games in Python with shared screen,
  input and credit hooks (example: *Lucky Sevens*, a 3-reel slot).
- 🌐 **Web section** — open sites in a kiosk browser.
- ⭐ **Favorites and categories** — heart games and browse by genre, without
  moving files.
- 💾 **Save system** — per game: off, single save or multiple saves with a
  picker (screenshot, date, play time, optional initials).
- 📋 **Game details** — year, publisher, players, rating, series, play stats and
  arcade descriptions next to the box art.
- 🏆 **Scoreboard** — high scores read straight from save states, MAME
  high-score files and Visual Pinball tables' own high-score lists, scrolling
  like movie credits in a Scoreboard tab, a band at the top of the menus, and on
  the idle screen. Both players of 2-player games
  are recorded, each with their own initials.
- 🔊 **Menu sounds** — four built-in arcade sound packs plus two free CC0
  packs, with a sound for every menu action, each one changeable.
- 🎨 **22 interface themes** and **14 animated boot screens**, optionally linked,
  with an idle "attract mode" that returns to the boot screen.
- 🕹️ **Arcade deck support** — X-Arcade profile, calibration, a hold-to-exit
  combo, pinball flippers on the side buttons and a PC-games layout; also a
  native joystick/gamepad profile for non-keyboard encoder boards, with
  per-player device assignment for two identical boards. Control presets
  (X-Arcade, DragonRise joysticks) are picked at install and switched in F4.
- 🌡️ **Temperatures** — CPU, GPU and SSD readout on the menu and settings
  screens.
- 🧰 **One-step installer** for apt-based Linux, with an optional
  boot-to-cabinet systemd setup.

## Requirements

- An **apt-based Linux** — Raspberry Pi OS, Debian, Ubuntu or Kali — on a
  **Raspberry Pi 5** or an **x86_64** PC, with a display (X11).
- Python **3.11+**, **RetroArch** (installed by `install.sh`).
- Optional: an arcade deck such as the **X-Arcade** (USB keyboard + mouse), a
  **DG600F** coin acceptor with an Arduino bridge, a browser for the Web section.

## Install

Clone this repository, then from its folder:

```bash
./install.sh                 # add --with-service for boot-to-cabinet autostart
```

The installer is idempotent (safe to re-run). It installs the OS packages, a
virtualenv with the Python dependencies, the RetroArch cores that aren't packaged
by your distro, the free PC, arcade and freeware games, and runs the test suite.
Useful options:

| Option | Effect |
|---|---|
| `--no-os` | skip apt; just the virtualenv, Python deps and cores |
| `--with-browser` | also install Chromium for the Web section |
| `--with-service` | install the boot-to-cabinet systemd units |
| `--no-pc-games` | don't download the free PC games (engines still installed) |
| `--no-free-games` | don't download the free arcade and freeware games |
| `--accept-mame-terms` | accept the free arcade ROMs' non-commercial terms without being asked |
| `--no-sound-packs` | don't download the free CC0 menu-sound packs (built-in sounds still work) |
| `--no-vpinball` | don't download Visual Pinball X (x86_64 only; see [Visual Pinball](#visual-pinball)) |
| `--controls <preset>` | pick the arcade controls without being asked: `xarcade` (default), `dragonrise` or `keep` (see [Control presets](#control-presets)) |
| `--harden` / `--no-harden` | apply / never offer the desktop-shortcut hardening |
| `--skip-tests` | don't run pytest at the end |

See [INSTALL.md](INSTALL.md) for a manual walkthrough and other distros.

<details><summary>Manual (just the Python side)</summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[ui,serial,dev]'   # add ,pi on a Raspberry Pi
```
</details>

## Run

```bash
bash scripts/run_ui.sh      # the front-end (starts its own credit daemon)
```

Credit daemon and CLI only (no display needed):

```bash
bash scripts/demo.sh        # scripted demo
arcadia-creditd &           # or by hand: start the daemon
arcadia-credit balance
arcadia-credit insert 25    # simulate a quarter (25 pulses)
arcadia-credit ledger
```

## Adding games

Arcadia ships **no ROMs or commercial games** — use games you own. Put ROMs in
`Roms/<console>/` (see [Roms/README.md](Roms/README.md) for folder names) and
restart Arcadia. Covers can sit next to a ROM (`<rom name>.png`) or in a
`boxart/` subfolder, or be downloaded (see [Artwork](#artwork)).

- **Arcade (MAME):** one zip per romset, named by its MAME short name
  (`pacman.zip`). Romsets are version-matched to the core — `mame2003_plus`
  expects MAME 0.78-era sets.
- **Zipped cartridge ROMs** work too; RetroArch extracts single-ROM zips.
- **Test ROM:** `scripts/fetch_test_roms.sh` adds the GPL *240p Test Suite* to
  `Roms/nes/` to check your setup.
- **Mini-games:** one folder per game in `Games/` with a `game.toml` manifest.

### Free arcade games

Some arcade makers released their original ROMs for **free, non-commercial use**,
distributed only by [mamedev.org](https://www.mamedev.org/roms/). `./install.sh`
(or `.venv/bin/python scripts/fetch_free_games.py --only arcade`) asks you to
accept those terms, then downloads them from mamedev.org into `Roms/arcade/`,
each checked against a known SHA-256:

Robby Roto, Gridlee, Super Tank, Circus, Robot Bowl, Car Polo, Side Trak, Rip
Cord, Fire One, Crash, Star Fire, Targ, Spectar, Hard Hat, Victory, Teeter
Torture and FAX.

Only sets that run in `mame2003_plus` are included (Looping, Alien Arena and Top
Gunner don't). Some Exidy games play sound effects from optional sample files,
which aren't included. *Victory* shows a one-time "CMOS RAM reset" screen on its
first start: press any button.

### Freeware games

**Roms → Freeware Games** holds free games that run on their own libretro engine.
`./install.sh` (or `.venv/bin/python scripts/fetch_free_games.py --only freeware`)
downloads them from the libretro buildbot, checked by checksum:

| Game | Engine | File in `Roms/freeware/` | Saves |
|---|---|---|---|
| Cave Story | NXEngine | `Cave Story/Doukutsu.exe` | the game's own save points |
| Dinothawr | Dinothawr | `Dinothawr/dinothawr.game` | saves progress itself |
| Rick Dangerous | XRick | `Rick Dangerous/Rick Dangerous.zip` | Arcadia save states |
| Mr. Boom (up to 8 players) | Mr.Boom | `Mr. Boom.desktop` (placeholder: the game is built into its engine) | Arcadia save states |

### PC games (Doom, Wolfenstein 3D, Quake, DOS)

**Roms → PC Games** uses four engines, picked by file type:

| Files | Engine | Games |
|---|---|---|
| `.wad` | PrBoom | Doom, Doom II, Freedoom |
| `.wl1` `.wl6` `.sod` `.sdm` `.n3d` | ECWolf | Wolfenstein 3D, Spear of Destiny |
| `.pak` (inside an `id1` folder) | TyrQuake | Quake |
| `.zip` `.dosz` | DOSBox Pure | other DOS games (one zip per game) |

`./install.sh` (or `.venv/bin/python scripts/fetch_pc_games.py`) installs, each
verified by checksum, the freely distributable **Doom shareware** (v1.9),
**Freedoom: Phase 1 + 2**, **Wolfenstein 3D shareware** (v1.4) and **Quake
shareware** (v1.06, into `Roms/pc/Quake (Shareware)/id1/`), plus the engines'
support files (`prboom.wad`, `ecwolf.pk3`) in RetroArch's system folder. Quake
can't make save states; use its own Save / Load menu.

**Full games** bought on GOG or Steam — only the data files are needed:

1. *GOG* installers unpack on Linux with `innoextract -e -d ~/gog setup_*.exe`
   (installed by `install.sh`); *Steam* games are under
   `~/.local/share/Steam/steamapps/common/`.
2. **Doom:** copy `DOOM.WAD` → `Roms/pc/doom.wad`, `DOOM2.WAD` → `Roms/pc/doom2.wad`.
3. **Wolfenstein 3D:** copy the six `*.WL6` files into `Roms/pc/Wolfenstein 3D/`,
   then add a launch file named after the folder:
   `cd "Roms/pc/Wolfenstein 3D" && ln -s VSWAP.WL6 "Wolfenstein 3D.wl6"`
   (a folder is one game; the named file keeps its saves separate).
4. **Quake:** copy `id1/pak0.pak` and `id1/pak1.pak` into `Roms/pc/Quake/id1/`,
   then add a launch file named after the folder:
   `cd Roms/pc/Quake/id1 && ln -s pak0.pak Quake.pak`
5. **Other DOS games:** zip the game's files, e.g. `Roms/pc/Commander Keen.zip`.

## Using Arcadia

Tabs: **Favorites · Categories · Roms · Games · Web**. Favorites and Categories
point at games by id, so a game stays in its console folder and also appears
hearted or in its genre folder.

| Key | Action |
|---|---|
| Arrows | navigate (◀ / ▶ switch tabs); hold ▲ / ▼ to scroll |
| Enter | play / open |
| Esc | back |
| Space (deck: P1 B3) | heart a game (Favorites) |
| `/` | type-to-search |
| A–Z | jump to a letter |
| C | insert a test coin (`[general] test_coin_pulses`) |
| F1 | controls: view and rebind menu and emulator keys |
| F2 | download box art / console logos |
| F3 | arcade deck: identify, calibrate, apply |
| F4 | configuration (themes, scoreboard, boot screen, temperatures, saves…) |
| F5 | options for the highlighted game (favorite, category, controls, saves) |
| F11 | fullscreen ↔ window |
| Q | quit |

F1–F5 are keyboard-only operator screens; players on the deck can't open them.

**Exit a game:** Esc, Esc (RetroArch), or on the deck **hold P1 Start + P2 Start
for 1.5 s** — see [Exit combo](#exit-a-game-from-the-deck).

**Window:** borderless fullscreen by default (`[ui] fullscreen_mode` =
`borderless` / `exclusive` / `windowed`, or `--windowed`). On multi-monitor
setups `[ui] display_index` (or `--display N`) picks the screen. When a game
quits, Arcadia brings itself back to the front and takes keyboard focus back
(X11, via `xdotool` / `wmctrl`).

## Look and feel

### Interface themes

22 colour schemes, switched live in **F4 → Appearance → Interface theme** or with
`[ui] theme` in `config/arcadia.toml`:

| Theme | Look | | Theme | Look |
|---|---|---|---|---|
| `classic` *(default)* | navy, teal, amber | | `bubblegum` | plum, hot pink, yellow |
| `terminal` | green-screen terminal | | `sunset` | dark brown, orange, pink |
| `amber` | 80s amber monochrome | | `lemon` | **light** yellow, red, blue |
| `synthwave` | purple, hot pink, cyan | | `purplehaze` | violet, lilac, mint |
| `cyberpunk` | black, neon yellow, cyan | | `lagoon` | teal, aqua, gold |
| `dos` | DOS blue, white, yellow | | `miami` | dark teal, hot pink, yellow |
| `handheld` | pea-green handheld | | `vaporwave` | pastel pink and cyan |
| `home8bit` | indigo 8-bit computer | | `hotline` | magenta, yellow, cyan |
| `redalert` | black and blood red | | `toxic` | black, acid lime, pink |
| `arctic` | dark slate, ice blue | | `pumpkin` | purple and orange |
| | | | `creamsicle` | **light** cream, orange, teal |
| | | | `cottoncandy` | **light** pink, purple, teal |

Add your own in `config/themes.toml` (hex colours; missing colours fall back to
Classic). Every theme is checked for readable contrast.

**Link theme and boot animation** (F4 → Appearance, or `[ui] theme_link`):
`theme_follows_boot` (the interface takes a matching theme for the animation that
was playing — never the same one twice in a row), `boot_follows_theme`, or `off`.

### Boot animation and attract mode

Arcadia opens with an animated boot screen that **replays until a button is
pressed** (`[ui] boot_loop`). Pick it in **F4 → Boot animation** (Enter on
*Preview* plays it) or `[ui] boot_style`; `random` picks a new one each replay.
Everything is drawn in code, sharp at any resolution.

| Style | Look |
|---|---|
| `hacker` *(default)* | CRT power-on, code rain, boot log, RGB-glitched title |
| `neon` | synthwave sunset, moving grid, flickering neon title |
| `arcade` | warp starfield, pixel title, HIGH SCORE / INSERT COIN |
| `mix` | synthwave world + glitch title + terminal credit |
| `vector` | phosphor wireframe tunnel, beam-traced title |
| `bios` | PC power-on self-test → `C:\> ARCADIA.EXE` → ANSI block art |
| `hud` | amber intrusion HUD: radar, hex dump, target lock |
| `loader` | 8-bit tape loader with raster bars |
| `matrix` | code rain; the title decodes letter by letter |
| `scope` | oscilloscope beam scanning the title |
| `bbs` | dial-up modem → BBS login → ANSI art |
| `terrain` | wireframe landscape flyover, chrome title |
| `vhs` | NO SIGNAL snow → tracking roll → PLAY ▶ |
| `cracktro` | demoscene copper bars, bouncing logo, sine scroller |
| `random` / `off` | a different style every time / no boot screen |

**Attract mode:** after a few minutes with no input on the menu (default 3),
Arcadia returns to the looping boot screen; any button brings the menu back.
Never during a game or while F1–F5 is open. Set it in **F4 → Boot screen →
Return to boot screen** (Off, 1–30 minutes) or `[ui] idle_boot_minutes`.

#### Attract-mode game demos

Alongside the boot animation, Arcadia can launch real games during idle so
their own **built-in demo** plays — classic titles like Super Mario Bros.,
Pac-Man and Galaga show one automatically if left alone at the title screen.
Arcadia just launches the ROM and leaves it running; it never records or
simulates input. A single keypress (or coin) returns to the menu, and it
never costs a credit, writes a save, or affects the Scoreboard — save and
state files are redirected to a scratch folder for the duration.

Add or remove a game right from the menu: highlight it and press **F5 →
Attract demo** (on/off). That's the easiest way day-to-day; it edits
`config/attract_demos.toml` for you. Turn the whole feature on/off and pick
the default dwell time (15 / 25 / 40 / 60s) in **F4 → Attract demos** — those
two rows only appear once at least one game is in the rotation.

Hand-editing `config/attract_demos.toml` still works too, and is the only way
to set a **per-game** dwell time override (F5 only adds/removes; it doesn't
offer a per-game timer):

```toml
seconds = 25                              # default dwell time per game
[[game]]
id = "rom:nes:Super Mario Bros"           # see F5 on a game, or Roms/<console>/
[[game]]
id = "rom:nes:Pacman"
seconds = 40                              # optional per-game override
```

A hand-edit to the file is picked up live — F5 additions appear in F4
immediately, but editing the file directly while Arcadia is running still
needs a restart.

**Not every game has a built-in demo** — some just sit at a static title
screen, in which case a configured game wastes a turn in the rotation; if a
game you add never shows anything moving, remove it. To check one without
tying up the cabinet, open Claude Code in the Arcadia folder and paste this,
filled in:

```text
Please check whether this game has a built-in attract-mode demo.

Game: <title, e.g. "Pac-Man">
Console: <NES / SNES / arcade>
ROM file: <e.g. Roms/nes/Pacman.nes>

Run it off-screen with scripts/libretro_probe.py, holding no input, for at
least 30-40 seconds of emulated frames, sampling a few frames along the way
(lit_fraction() or a few PNGs) to see whether the screen keeps changing on its
own after the title screen would normally go static. Tell me whether it has a
demo, and roughly how many seconds of idle it takes before the demo starts, so
I can set a sensible `seconds` in config/attract_demos.toml. Don't play sound
or show anything on the screen.
```

### Menu sounds

The menus click, blip and chime: moving up / down, switching tabs, selecting,
going back, starting a game, hearting a game, a coin going in, not enough
credits, and typing a search. On by default; **F4 → Sounds**:

- **Menu sounds** on / off, **Volume** (0–100%).
- **Sound pack** — built in: *Classic Arcade*, *8-Bit*, *Laser Blaster*,
  *Pinball Bells* (made by Arcadia's own synthesizer, no files). The installer
  adds two free CC0 packs to `Sounds/`: *Kenney Interface* (Kenney's "Interface
  Sounds") and *Retro 512* (Juhani Junkala's retro collection).
- **Holding ▲ / ▼** — the tick while holding to scroll: *soft*, *full volume* or
  *silent*.
- **One row per action** — ◀ / ▶ picks any sound from any pack (or *silent*) for
  just that action; Enter plays it. *Pack sound* follows the chosen pack.

Settings: `[ui] sounds`, `sound_volume`, `sound_pack`, `sound_scroll` and
`sound_<action> = "<pack>:<sound>"` (e.g. `sound_coin = "pinball:coin"`). Your own
packs: a folder of `.wav` / `.ogg` files in `Sounds/` (see
[Sounds/README.md](Sounds/README.md)). Arcadia lets go of the sound device while
a game runs, so menu sounds never get in a game's way.

### Screen temperatures

The menu and F4 / F5 screens show `CPU · GPU · SSD` temperatures, updated every
5 seconds — **amber** when warm, **red** when hot:

| | warm | hot |
|---|---|---|
| CPU | 75 °C | 85 °C |
| GPU | 75 °C | 83 °C |
| SSD (hottest drive) | 65 °C | 75 °C |

**F4 → Screen temperatures** (or `[ui] temps_position` / `temps_units`): *Auto*
(bottom right if it fits beside the help line, otherwise the top bar), *Top bar*,
*Under the credits*, *Bottom right* or *Off*; °F or °C. Sources: the CPU package
sensor (Intel `coretemp` / AMD `k10temp`), NVIDIA (`nvidia-smi`) or AMD GPUs, and
NVMe / SATA drives. Missing sensors are simply hidden; readings pause during games.

### Artwork

```bash
python scripts/fetch_console_art.py             # console logos -> assets/consoles/
python scripts/fetch_boxart.py --console nes --dry-run   # preview matches
python scripts/fetch_boxart.py                  # covers -> Roms/<console>/boxart/
```

Box art comes from libretro-thumbnails, matched by normalized title; or press
**F2** in the app to download per console with covers appearing live.
`config/overrides.toml` renames any game or console, or points it at another image.

## Saves, scores, details and categories

### Saves

| Mode | What happens | Default for |
|---|---|---|
| **Off** | nothing saved or loaded | Arcade (MAME keeps hi-scores itself) |
| **Single save** | one save, overwritten each time you quit | NES, SNES, N64, 2600 |
| **Multiple saves** | a new save each time, keeping the newest N (default 5) | — |

Per-console defaults in F4, per-game overrides in F5. Quitting saves
automatically; the next launch offers **Continue / Start fresh** or a **save
picker** (screenshot, date, play time, optional 3-letter initials). F5 lists and
deletes a game's saves (save states, battery saves, MAME high scores).
Arcadia never edits your `retroarch.cfg`: it applies small per-launch overlays.

### Scoreboard

High scores are read straight from the games' saves — the game's own high-score
table where it has one (e.g. Tetris names and levels, MAME's high-score files),
plus **Arcadia's own record**: every time a game is quit, its score is read from
the save just written and kept with the player's 3-letter save initials, so even
games without a high-score table get a top 5. Both names are shown when a score
appears in both (`ASHLEY · ASH`).

**2-player games** — Super Mario Bros. (Luigi), Mario Bros., Arkanoid, Pac-Man,
Ms. Pac-Man, Galaga and Pinball record both players. With **Ask for initials**
on, a 2-player game asks "PLAYER 1 — ENTER YOUR INITIALS" and then the same for
player 2 (only when player 2 scored, and only in games without their own name
entry); otherwise player 2 shows as `2UP`. One-player games ask once, as before.

- **Scoreboard tab** — the top 3–5 per game scroll like movie credits, endlessly,
  until you switch tabs.
- **Band** — one line at a time rolls through the top bar of every menu.
- **Idle screen** — the boot animation and a full-screen scoreboard take turns
  (`attract_boot_seconds` / `attract_scores_seconds`) until a button is pressed.
- **Game details** — the highlighted game's top 3 sit under its details on the
  right ("no scores yet" until it has some). NES, SNES and arcade games, and
  played VPX tables whose scores Arcadia can't find, say so when they have no
  recipe, pointing here: see [Making a score recipe](#making-a-score-recipe).

**F4 → Scoreboard**: show as *Tab*, *Band*, *Tab + band* or *Off*; scores per game
(3–5); scroll speed; game order (recently played, A–Z, highest score); alternate
with the boot animation on / off; in game details *top 3*, *top 5* or *off*
(`[ui] scoreboard`, `scoreboard_entries`, `scoreboard_speed`, `scoreboard_order`,
`scoreboard_attract`, `scoreboard_details`). **F5** on a game: hide it from the scoreboard or
clear Arcadia's recorded scores (the game's own table is never changed).

Each game needs a *recipe* in `config/score_recipes.toml` — where its score,
level and table are in memory and how they're encoded — matched by ROM checksum
(NES / SNES) or MAME romset. Included: NES Tetris, Super Mario Bros., Mario Bros., Arkanoid, Pac-Man,
1943, Galaga, Ms. Pac-Man, Pinball, Rollerball, Airwolf; SNES BreakThru!; arcade
Pac-Man and Asteroids. Scores need the game's save mode on (or MAME's high-score
saving for arcade games).

**Visual Pinball tables** keep their own high-score list in
`Roms/vpx/<table>/user/VPReg.ini`, a plain text file the table writes when a game
ends. Arcadia shows that list for each table (versions of a table, like the two
Pirates Life tables, keep separate lists). Most tables use the keys
`HighScore1` / `HighScore1Name`… and need no recipe; tables that name them
differently get a short `source = "vpreg"` recipe (League of Legends is included
as the example). When a game adds a new entry to a table's list, Arcadia also
records it, with the name typed into the table, so it stays on the Scoreboard
after the table's list pushes it out. A table only saves scores that make its
list, so a game that doesn't reach it isn't recorded. Tables that run a
PinMAME ROM (e.g. Centaur) keep their scores inside the ROM's save and aren't
read yet.

#### Making a score recipe

A recipe tells Arcadia where a game keeps its score in memory. Finding that
takes some detective work — running the game, watching its memory as the score
changes, and checking the result against real saves — which an AI coding
assistant such as [Claude Code](https://claude.com/claude-code) can do for you in
this repository. `scripts/libretro_probe.py` is the tool for it: it runs a game
off-screen in its libretro core with scripted input, saving screenshots and
reading or writing its memory (no window or sound).

Recipes work for **NES, SNES and arcade (MAME)** games. Before you ask, play the
game once with its save mode on (F5 → save mode) and quit with a score on screen,
so there's a real save to check against. Then open Claude Code in the Arcadia
folder and paste this, filled in:

```text
Please write an Arcadia Scoreboard recipe for this game.

Game: <title, e.g. "Galaxian">
Console: <NES / SNES / arcade>
ROM file: <e.g. Roms/nes/Galaxian.nes>
Players: <1 player / 2 players taking turns / 2 players at once>
Where the score shows on screen: <e.g. "top left, 1UP 004250">
High-score table: <does the game keep a top-scores list? can players enter a name?>
My save to check against: <e.g. "my latest save shows 4,250 for player 1">

Find where the game keeps the current score (and player 2's, if it has two
players) and its high-score table if it has one, using scripts/libretro_probe.py
off-screen. Add the recipe to config/score_recipes.toml following the format in
its header, add a test to tests/test_scores.py, check it against my save states,
and update the README's list of included recipes. Don't play sound or show
anything on the screen.
```

A recipe is a few lines of TOML — the format (score encodings, screen-memory
reads, 2-player fields) is documented at the top of `config/score_recipes.toml`
if you'd rather write one by hand. Some games keep no score worth reading (puzzle
games like Kickle Cubicle, party games like Mr. Boom); those are left out.

**Visual Pinball tables** need no detective work: play the table once, open
`Roms/vpx/<table>/user/VPReg.ini`, and write down the section and the key names
of its scores (and names, if any). The VPX part of `config/score_recipes.toml`
shows the format; League of Legends is the example.

### Game details

```bash
.venv/bin/python scripts/fetch_gameinfo.py --dry-run   # report coverage
.venv/bin/python scripts/fetch_gameinfo.py             # write config/gameinfo.json
```

Year, publisher, developer, players, category, age rating, series, your play
stats and save count, plus arcade descriptions from MAME's `history.dat`. Console
details come from the libretro-database. Re-run after adding ROMs.

### Categories

```bash
.venv/bin/python scripts/categorize.py --dry-run   # report
.venv/bin/python scripts/categorize.py             # write config/categories.toml
```

Arcade romsets are matched against MAME's `catver.ini`, console ROMs against the
libretro-database genres (by checksum, then title), then an optional
`scripts/category_guesses.toml` of your own. Guessed and uncategorized games are
listed in **F4 → Categories to review**; change any game with F5. Your choices are
never overwritten by a re-run.

## Emulators

RetroArch needs a **core** per console. `install.sh` installs the packaged ones
and downloads the rest (`scripts/fetch_cores.py`) into `~/.config/retroarch/cores/`:

| Console | Core |
|---|---|
| NES | `nestopia` (apt: `libretro-nestopia`) |
| SNES | `snes9x` (apt: `libretro-snes9x`) |
| Genesis | `genesis_plus_gx` (apt: `libretro-genesisplusgx`) |
| N64 | `mupen64plus_next` |
| Atari 2600 | `stella` |
| Arcade | `mame2003_plus` |
| PC: Doom / Freedoom | `prboom` |
| PC: Wolfenstein 3D | `ecwolf` |
| PC: Quake | `tyrquake` |
| PC: DOS | `dosbox_pure` |
| Freeware: Cave Story / Dinothawr / Rick Dangerous / Mr. Boom | `nxengine` / `dinothawr` / `xrick` / `mrboom` |
| PlayStation | `pcsx_rearmed` — not installed automatically: RetroArch → Online Updater; needs a BIOS |

Cores are searched in the usual x86_64 and ARM locations; a missing core is
reported by name and the play credit is refunded. Adjust consoles, extensions and
cores in `config/emulators.toml`. Games launch in borderless fullscreen on the
chosen monitor; RetroArch hotkeys that collide with deck keys are disabled per
launch.

## Arcade deck and controls

### Arcade deck

A deck like the **X-Arcade Tankstick** is a USB keyboard + mouse, so it works
without drivers. `config/deck.toml` selects a profile (`xarcade` by default): the
P1 stick navigates, **P1 B1 / Start** selects, **P1 B2** goes back, and the coin
buttons insert coins. **F3** opens the deck screen:

- **Identify** — shows which control each key press is.
- **Calibrate** — press a real button to record the key it sends.
- **Apply** — writes the RetroArch overlay (P1 + P2 sticks, buttons, trackball).

**F1** shows and rebinds Arcadia's menu keys (`config/controls.toml`) and the
emulator's player buttons (`config/emulator_input.toml` → overlay applied at launch).

### Control presets

A control preset is a ready-made control mapping for one kind of deck. The
installer asks which one your cabinet has (X-Arcade unless you pick another), and
**F4 → Deck profile** switches between them later:

| Preset | For |
|---|---|
| **X-Arcade** (`xarcade`) | the X-Arcade Tankstick or any keyboard-style deck — the default |
| **DragonRise joysticks (Arcadia cabinet)** (`dragonrise`) | two DragonRise USB encoder boards wired like the original Arcadia cabinet: calibration, L2/R2 flipper buttons, coins, and the RetroArch joypad binds |

Applying a preset copies its files from `config/presets/controls/<name>/` into
`config/` — `deck.toml`, `retroarch-input.cfg`, and `vpinball_buttons.toml` if
the preset has one (otherwise the Visual Pinball buttons go back to the shipped
defaults). The files it replaces are kept as `*.bak`. Restart Arcadia afterwards:
the deck is wired up once at start-up.

The DragonRise preset pins P1 and P2 to the original cabinet's USB ports. On
other hardware, press **F3** and redo **P1 device / P2 device** (below).

Recalibrated in F3? The row then shows the profile as *custom*. To keep your own
mapping as a preset (e.g. to set up a second cabinet the same way):

```bash
.venv/bin/python -m arcadia.common.control_presets save my-cabinet   # current files -> preset
.venv/bin/python -m arcadia.common.control_presets list
.venv/bin/python -m arcadia.common.control_presets apply my-cabinet  # on the other machine
```

### Native joystick / gamepad decks

A deck like the X-Arcade is a keyboard HID — it just types. A generic arcade
button-encoder board (e.g. a "DragonRise"-chipset board) is a **true joystick**
instead: Linux sees it as a joystick device, not a keyboard, so it sends no
keystrokes at all — pressing it does nothing in a text editor, by design.
**F4 → Deck profile** offers the [control presets](#control-presets) plus
*Joystick (calibrate in F3)* and *None* (saved immediately; takes effect on the
next restart, since the deck is wired up once at startup). Two DragonRise boards
wired like the Arcadia cabinet: pick the DragonRise preset. Any other joystick
board or USB gamepad: pick *Joystick* — **F3** then shows two extra steps:

- **P1 device / P2 device** — press Enter, then press any button on the
  physical board that should be that player. Two boards of the same model
  report the identical name/vendor/product id, so this is the only reliable
  way to tell them apart; it's pinned by physical USB port, so it survives a
  reboot as long as each board stays wired to the same port.
- **Calibrate** each control the same way as a keyboard deck, except you press
  the real button/stick instead of a keyboard key.
- **Apply** writes RetroArch's native joypad binds (not a keyboard overlay) —
  if a bind doesn't seem to take, RetroArch's own Settings → Input → Port
  Controls menu shows what it actually bound.

P1 drives the menu exactly like a keyboard deck's P1 side; P2 does not.

### Exit a game from the deck

**Hold P1 Start + P2 Start for 1.5 seconds** to quit the running game ("Hold to
exit…" appears while you hold). It quits exactly like Esc, Esc, so saves are
kept; a quick press of both Starts does nothing. Change the hold time or turn it
off on the **F3** screen or in `[exit]` of `config/deck.toml`. Requires the
`evdev` package and your user in the `input` group (both handled by `install.sh`;
log out and back in once).

### Per-game control layouts

Defined in `config/control_layouts.toml`, applied per launch only (your RetroArch
settings are never changed). Per game: **F5 → Control layout** (Auto / Standard /
a layout).

- **Pinball** — on an X-Arcade/keyboard deck, the deck's two side
  **mouse-click** buttons become the flippers for games in the Pinball
  category (NES: D-pad Left / A; SNES: L / R), added as extra bindings so
  every other button keeps working. On a joystick deck (e.g. DragonRise),
  **P1's L2 and R2 work the left flipper and P2's L2 and R2 work the right
  one** — calibrate them in F3 like any other button. Two separate boards
  can't both drive one player's native RetroArch input directly, so Arcadia
  bridges the flippers through a small virtual-keyboard device
  (`/dev/uinput`, sending Insert / Home) — `install.sh` sets up the one-time
  permission it needs. Either way, nothing about the stick's own binding is
  disturbed.
- **PC games** — B4 fires and B7 / B8 switch weapons in Doom and Wolfenstein 3D.
  In Quake, B4 fires, B8 switches weapon and B1 jumps (Quake has no
  previous-weapon button, so B7 does nothing):

| Deck | Doom / Freedoom | Wolfenstein 3D |
|---|---|---|
| Stick | move / turn | move / turn |
| **B4** | **fire** | **fire** |
| **B7 / B8** | **previous / next weapon** | **previous / next weapon** |
| B1 | strafe (hold) | use / open |
| B2 | use / open | run (hold) |
| B3 | run (hold) | show status |
| B5 / B6 | strafe left / right | strafe left / right |
| Select | automap | automap |
| Start | game menu | game menu |

### Visual Pinball

Visual Pinball X (VPX), a free, open-source pinball simulator (GPLv3+, by the
Visual Pinball team), gets its own **Visual Pinball** system. `install.sh`
downloads two builds of a pinned VPX 10.8.1 release — the official, unmodified
release from [github.com/vpinball/vpinball](https://github.com/vpinball/vpinball)
(x86_64 Linux, each checked by SHA-256) — into `Emulators/`. Skip
them with `--no-vpinball`, or run `.venv/bin/python scripts/fetch_vpinball.py`
later (`--renderer bgfx` or `--renderer gl` for just one). Choose which one plays
in **F4 → Visual Pinball → Renderer**:

- **BGFX** (default) can show a table's backglass on a second screen.
- **OpenGL** can only draw the backglass inside the playfield screen.

**Tables aren't included.** Download them from the VPX community (VPUniverse,
VPForums) and give each table its own folder:

```
Roms/vpx/<Table name>/<Table name>.vpx    # the folder name becomes the menu title
Roms/vpx/<Table name>/...                 # keep everything else from the download:
                                          #   .directb2s backglass, music/, .Flex DMD folder...
Roms/vpx/<Table name>/pinmame/roms/<rom>.zip   # only for tables that run a real machine's ROM
```

Tables land in the **Pinball** category (change it with F5). For box art,
Arcadia uses `<Table name>.png` if present, else a picture from the table folder
(a "wheel" image first). Original tables run as they are. Tables that recreate
a real machine (the script says `cGameName = "..."`) also need that machine's
PinMAME ROM in `pinmame/roms/`, which you have to supply yourself.

Buttons on a joystick deck (Arcadia types VPX's own default keys through the
same virtual keyboard used for the flippers; VPX's own joystick handling is
switched off so nothing fires twice):

| Action | Deck buttons |
|---|---|
| Left flipper | P1 L2 |
| Right flipper | P2 L2 |
| Nudge left | P1 R2, P1 stick left |
| Nudge right | P2 R2, P2 stick right |
| Nudge forward | P1 or P2 stick up |
| Launch ball | P1 Button 1, P2 Button 1 |
| Fire / lockbar | P1 Button 2, P2 Button 2 |
| Left magna save | P1 Button 3 |
| Right magna save | P2 Button 3 |
| Start game | P1 Start, P2 Start |
| Add credit | P1 Coin, P2 Coin (the boards' SE port) |
| Leave the table | hold P1 Start + P2 Start (the exit combo) |

Many modern tables use a magna save as their "action" button, e.g. to
confirm a choice picked with the flippers.

Change them on the **F3** deck screen, **VISUAL PINBALL BUTTONS** section:
select an action, press Enter, then press a deck button. That adds the button,
or removes it if the action already has it. **R** restores an action's default
buttons. Your choices are saved in `config/vpinball_buttons.toml`; to take them
to another cabinet, save them into a [control preset](#control-presets).

**Backglass on a second screen** (BGFX only): VPX picks screens by name. Find
the names in `~/.local/share/VPinballX/10.8/vpinball.log` (they look like
`DELL S2319HN 23"`), then set these in `config/vpinball.ini`:

```
PlayfieldDisplay    = <playfield screen name>
BackglassOutput     = 1
BackglassDisplay    = <backglass screen name>
BackglassFullScreen = 1
```

Tables with a DMD (score display) on a "2 screen" backglass leave a dark strip
for it. To draw the score there, also set (section `[Plugin.B2SLegacy]`):

```
BackglassDMDOverlay = 1
BackglassDMDAutoPos = 1
```

The backglass picture comes from the table's `.directb2s` file. A table without
one leaves that screen empty.

**PuP packs** (PinUP Player video packs, e.g. for The Matrix or Blizzard of Ozz)
go in `Roms/vpx/<Table name>/pupvideos/<pack name>/`. Their option `.bat` files
are Windows-only: copy the chosen option's `*.pup` files from
`PuP-Pack_Options/<option>/` into the pack folder by hand (for a playfield +
backglass cabinet, the "2 screen" option). "Desktop" options need a Windows tool
to float the videos over the table and don't work on Linux. PuP packs play a lot
of video: on a modest PC, close other programs while playing, and look for a
"Slow PC" option in the table's F12 menu.

VPX keeps its own settings in `config/vpinball.ini`. Before every launch,
Arcadia re-applies borderless fullscreen and turns off VPX's texture cache
(it froze tables while loading on the cabinet). Everything else you set in
VPX's in-game menu (F12) is kept.

#### Installing tables with Claude Code

Table downloads vary a lot — media packs, PuP packs, backglass variants, ROMs,
file names whose upper/lower case only matters on Linux, scripts that call
Windows-only features. This repository includes a [Claude Code](https://claude.com/claude-code)
skill, `.claude/skills/install-vpx-table/`, that does the whole job: it unpacks
the downloads, reads their instructions, picks the right backglass and PuP
option, checks the table's script for missing ROMs, case mismatches and
Windows-only code (fixing them without touching the table file), and tells you
what's still needed. Open Claude Code in the Arcadia folder and say, for example:

```text
I downloaded a pinball table to ~/Downloads (Table.vpx, Media Pack.zip,
Table-PuP.zip). Please check it will work on this machine and install it.
```

Known limits:
- Some tables use Windows-only script features and show a script error on
  Linux (the skill above can often patch them with a side-car script); Future
  Pinball (`.fpt`) tables don't run at all.
- Attract demos don't cover VPX tables, and the Scoreboard doesn't read tables
  that run a PinMAME ROM (see [Scoreboard](#scoreboard)).

### Cabinet hardening

Deck buttons send Ctrl / Alt / Shift and the stick sends arrows, so play can
trigger desktop shortcuts (Ctrl+Alt+Arrow switches workspaces on most desktops).
`install.sh` offers to fix this on XFCE and GNOME, or run it yourself:

```bash
./scripts/harden_cabinet.sh        # disable the colliding shortcuts (no sudo)
./scripts/harden_cabinet.sh --vt   # also block Ctrl+Alt+Fn console switching (sudo)
```

## Credits and the coin acceptor

`creditd` keeps an append-only SQLite ledger; the UI starts an embedded daemon
when none is running. `config/arcadia.toml` sets the credit unit and display,
the coin → credit map, play costs and the `[coin_acceptor]` backend:

- `mock` — development; insert coins with **C** or `arcadia-credit insert`.
- `serial` — a **DG600F** through an **Arduino** USB-serial bridge. Firmware and
  wiring guide in [firmware/](firmware/README.md); bring-up tool
  `scripts/coin_test.py`. An unplugged acceptor is reported once and picked up
  automatically when connected.

## Configuration

| File | Purpose |
|---|---|
| `config/arcadia.toml` | credits, coins, paths, play costs, coin acceptor, `[ui]` settings |
| `config/emulators.toml` | consoles → RetroArch cores / extensions |
| `config/controls.toml` | menu key map (F1) |
| `config/emulator_input.toml` | emulator player-1 buttons (F1) |
| `config/deck.toml` | arcade deck profile, calibration, exit combo, joystick device pinning (F3) |
| `config/presets/controls/` | control presets (X-Arcade, DragonRise) — installer `--controls`, F4 → Deck profile |
| `config/control_layouts.toml` | per-game control layouts (pinball, PC games, Visual Pinball buttons) |
| `config/vpinball_buttons.toml` | Visual Pinball buttons chosen in F3 (overrides the layout file) |
| `config/vpinball.ini` | Visual Pinball X's own settings |
| `config/overrides.toml` | rename games / consoles, swap artwork |
| `config/themes.toml` | your own colour themes |
| `config/score_recipes.toml` | where each game keeps its score (Scoreboard) |
| `config/attract_demos.toml` | games to launch during idle for their own built-in demo (F4) |
| `Sounds/` | menu sound packs (downloaded CC0 packs and your own) |
| `config/weblinks.toml` | your Web-section sites — copy `config/weblinks.example.toml` |

Created as you use Arcadia (kept out of git): `favorites.toml`, `saves.toml`,
`game_layouts.toml`, `categories.toml`, `gameinfo.json`, `scoreboard.json`
(recorded scores), and the per-launch RetroArch overlays.

## Development

```bash
.venv/bin/python -m pytest -q
```

```
src/arcadia/
  common/     config, models, emulators, saves, categories, game info, layouts
  creditd/    ledger, socket service, client, daemon
  hw/         coin acceptor, controls, arcade deck, exit combo, temperatures
  launchers/  web, rom (RetroArch), game (mini-games)
  sdk/        mini-game runtime
  ui/         pygame front-end, menu, screens, themes, boot animations
Roms/  Games/  Sounds/  config/  scripts/  firmware/  systemd/  tests/
```

## Legal

- **Arcadia is free software** under the [MIT License](LICENSE): use, copy,
  modify and share it, free of charge. The license covers Arcadia's own code
  only — not games, ROMs, emulator cores or the downloads listed below, which
  keep their own terms.
- **No games are included.** Use ROMs and game data you own or that are freely
  distributable. The installer only downloads the shareware episodes of Doom,
  Wolfenstein 3D and Quake (freely redistributable by their publishers),
  Freedoom (BSD license), CC0 menu sounds from OpenGameArt.org (Kenney, Juhani
  Junkala), freeware and open-source games from the libretro
  buildbot, a GPL test ROM, and — only if you accept their terms — arcade ROMs
  their owners released for free, non-commercial use, straight from mamedev.org.
- **Visual Pinball X** is free software by the Visual Pinball team (GPLv3+, with
  some older parts under its earlier license; see `docs/license.txt` in its
  folder). The installer downloads the official, unmodified Linux release from
  [github.com/vpinball/vpinball](https://github.com/vpinball/vpinball); Arcadia
  doesn't bundle or change it. **No pinball tables or PinMAME ROMs are
  included** — get tables from their authors (VPUniverse, VPForums) and use only
  ROMs you're entitled to.
- **Coin-operated and wagering features** are provided for home and hobby use.
  Check the laws where you live before operating a cabinet that takes money or
  pays out.
- Arcadia is not affiliated with or endorsed by Nintendo, Sega, Sony, Atari,
  id Software, Valve, X-Arcade, RetroArch / libretro, the Visual Pinball team or
  any other company or project named here. All trademarks belong to their owners.
