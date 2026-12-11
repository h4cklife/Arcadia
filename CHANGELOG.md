# Changelog

## v0.5.0 — Visual Pinball, control presets

- **Visual Pinball X**: a new **Visual Pinball** system for VPX tables.
  `install.sh` downloads the official, unmodified VPX 10.8.1 Linux release from
  GitHub (BGFX and OpenGL builds, pinned and SHA-256 checked; skip with
  `--no-vpinball`). F4 → Visual Pinball → Renderer picks the build: **BGFX**
  (default) can put the table's backglass on a second screen, with the score
  drawn into its DMD strip; OpenGL draws it inside the playfield. Tables go in
  `Roms/vpx/<Table name>/` (none are included), land in the **Pinball**
  category, and use the table's wheel image (or another picture in its folder)
  as box art. Arcadia re-applies borderless fullscreen and turns off VPX's
  texture cache before each launch (it froze tables while loading).
- **Deck buttons for pinball**: flippers on L2, nudges (R2 and the sticks),
  launch, fire / lockbar, left and right magna saves, Start on both Start
  buttons, and credits on the coin buttons (the boards' SE port) — typed as
  VPX's own keys through Arcadia's virtual keyboard, with VPX's own joystick
  handling switched off so nothing fires twice. Change them in F3 → **VISUAL
  PINBALL BUTTONS** (`config/vpinball_buttons.toml`). The hold-to-exit combo
  leaves a table, and quitting that way counts as a normal game (no refund).
- **VPX high scores on the Scoreboard**: each table's own high-score list (from
  `<table>/user/VPReg.ini`) shows in the Scoreboard tab, band, idle screen and
  game details. The common `HighScoreN` keys are read automatically; other
  tables get a short `source = "vpreg"` recipe (League of Legends included). A
  new entry a game adds to a table's list is also kept in Arcadia's own record,
  with the name typed into the table. Tables that run a PinMAME ROM aren't read
  yet.
- **Control presets**: ready-made control mappings in
  `config/presets/controls/` — **X-Arcade** (the default) and **DragonRise
  joysticks (Arcadia cabinet)**: two DragonRise boards with the original
  cabinet's calibration, L2/R2, coins and RetroArch joypad binds. The installer
  asks which one to use (`--controls xarcade|dragonrise|keep`), and F4 → Deck
  profile now switches between the presets (plus a generic *Joystick* and
  *None*) without losing a calibration; replaced files are kept as `*.bak`.
  `python -m arcadia.common.control_presets save <name>` turns your own mapping
  into a preset for another cabinet.
- **Coin buttons on joystick decks**: `p1_coin` / `p2_coin` controls (calibrate
  in F3) insert credits in the menu and in Visual Pinball tables.
- **Claude Code skill for installing tables**: `.claude/skills/install-vpx-table/`
  unpacks a table's downloads, picks the backglass / PuP option, and checks the
  script for missing ROMs, Linux file-name case and Windows-only code, patching
  it with a side-car script when needed. See README → Visual Pinball.

## v0.4.0 — joystick decks, attract-mode game demos

- **Native joystick / gamepad decks**: a `joystick` deck profile for arcade
  encoder boards that Linux sees as joysticks rather than keyboards (e.g.
  DragonRise / "DragonWise" boards). F4 → Deck profile switches between
  `xarcade` / `joystick` / `none`; F3 assigns which physical board is P1 / P2
  (pinned by USB port, so two identical boards stay apart), calibrates each
  button and stick by pressing it, and writes RetroArch's native joypad binds.
  The menu and the hold-to-exit combo work from the boards too. Calibration
  now waits a moment after a press and prefers the stick's analog signal when a
  board sends two at once, so a direction can't be saved as the wrong signal.
- **Pinball flippers on a joystick deck**: P1's L2 and R2 work the left
  flipper, P2's L2 and R2 the right one, through a small virtual keyboard
  (`/dev/uinput`); `install.sh` adds the udev and tmpfiles.d rules it needs.
  A button calibrated under two names (e.g. Button 7 and L2) now triggers
  both.
- **Attract-mode game demos**: during idle Arcadia can launch games so their
  own built-in demo plays, then return to the boot screen; any button goes back
  to the menu. Never costs a credit, writes a save or touches the Scoreboard.
  F5 → Attract demo adds / removes a game, F4 → Attract demos turns it on/off
  and sets the time per game (`config/attract_demos.toml`).
- Scoreboard recipe for NES **Bomberman** (the title screen's TOP score and the
  live in-round score).

## v0.3.0 — menu sounds, top scores in game details

- **Menu sounds**: a sound for every menu action (move, tabs, select, back,
  game start, heart, coin, not enough credits, search typing), on by default.
  Four built-in packs made by Arcadia's own synthesizer (Classic Arcade, 8-Bit,
  Laser Blaster, Pinball Bells) plus two free CC0 packs installed into `Sounds/`
  by `scripts/fetch_sounds.py` (Kenney Interface Sounds, Juhani Junkala's retro
  collection); your own `.wav` / `.ogg` folders work too. F4 → Sounds: on/off,
  volume, pack, hold-to-scroll ticks, and any sound for any single action.
  `install.sh --no-sound-packs`.
- **Top scores in the game details**: the highlighted game's top 3 (or 5, F4 →
  Scoreboard → In game details) under its details on the right; "no scores yet"
  for games with a recipe but no scores, and a pointer to the README's new
  *Making a score recipe* section (with a ready-to-paste request for Claude Code)
  for NES / SNES / arcade games without one.

## v0.2.0 — scoreboard, 2-player scores, free games

- **Hold to scroll**: holding Up or Down keeps scrolling through games, menus
  and option lists (after a short pause), instead of one step per press.
- **Scoreboard**: high scores read from NES (Nestopia) and SNES (Snes9x) save
  states and MAME `.hi` files via per-game recipes (`config/score_recipes.toml`),
  plus Arcadia's own score record on every quit (with save initials). Shown as a
  scrolling credit roll in a Scoreboard tab, a one-line band at the top of the
  menus, and alternating with the boot animation on the idle screen; F4 / F5
  settings.
- Scoreboard recipes for NES 1943: The Battle of Midway, Mario Bros. and
  Arkanoid (read from the screen's tile map after GAME OVER). Initials typed
  after a game now go only on that game's score, not on older scores from the
  same save file; Super Mario Bros. corrected (scores were read 10x too low) and
  verified.
- **2-player scores**: player 2 is recorded in Super Mario Bros., Mario Bros.,
  Arkanoid, Pac-Man, Ms. Pac-Man, Galaga and Pinball, with a second "PLAYER 2 —
  ENTER YOUR INITIALS" prompt when Ask for initials is on (otherwise player 2
  shows as "2UP"). Pac-Man / Ms. Pac-Man
  no longer credit player 2's score to player 1 when a game is quit on player
  2's turn. Recipes gained lists of places, tile-digit offsets and "only when"
  conditions.
- **Free games**: 17 classic arcade games released free by their owners
  (downloaded from mamedev.org after accepting their non-commercial terms), a new
  **Freeware Games** console (Cave Story, Dinothawr, Rick Dangerous, Mr. Boom) and
  Quake shareware in PC Games (B4 fires); `scripts/fetch_free_games.py`,
  `install.sh --no-free-games / --accept-mame-terms`.
- Folder games can keep their launch file one folder down (Quake's `id1/`).
- `scripts/libretro_probe.py`: run a game off-screen in its core for
  development (screenshots, RAM, scripted input).

## v0.1.0 — first public release

- Credit system: `creditd` SQLite ledger with socket API, CLI, mock and
  USB-serial (Arduino + DG600F) coin acceptors.
- pygame front-end: Favorites · Categories · Roms · Games · Web, search,
  letter jump, box art and game details, borderless fullscreen, focus recovery.
- RetroArch integration for NES, SNES, N64, Genesis, Atari 2600, arcade (MAME)
  and PlayStation; PC games via PrBoom, ECWolf and DOSBox Pure, with the free
  Doom / Wolfenstein 3D shareware and Freedoom installed automatically.
- Save system (off / single / multiple with picker and initials), favorites,
  genre categories, game details from the libretro-database and MAME.
- 22 interface themes, 14 animated boot screens, theme ↔ boot linking, idle
  attract mode, CPU / GPU / SSD temperature readout.
- Arcade deck support: X-Arcade profile and calibration, hold P1+P2 Start to
  exit a game, pinball flippers on the side buttons, PC-games button layout,
  desktop-shortcut hardening.
- Mini-game SDK with the *Lucky Sevens* example.
- One-step installer for apt-based Linux (Raspberry Pi 5 / x86_64).
