---
name: install-vpx-table
description: Install a Visual Pinball X table (zip/rar/7z downloads, plus optional media pack / PuP pack / ROM) into Arcadia's Roms/vpx/. Use when the user says things like "install [table] found in [path]", "add this pinball table", "install the table in ~/Downloads", "will this table work?", or hands over .vpx / .directb2s / table zip files.
---

# Install a Visual Pinball X table into Arcadia

Goal: the table appears in Arcadia's **Visual Pinball** menu, launches, and its
backglass, music, DMD / score display and PuP videos work — on Linux
(case-sensitive file names) with VPX standalone, which Arcadia installs into
`Emulators/vpinball-bgfx/` and/or `Emulators/vpinball-gl/` (`install.sh`,
`scripts/fetch_vpinball.py`).

Arcadia facts this relies on:
- Tables live in `Roms/vpx/<Table title>/` — one folder per table; the folder
  name is the menu title. Arcadia launches `<folder name>.vpx` if present, else
  the first `*.vpx` in the folder (`config/emulators.toml` → `[console.vpx]`).
- Box art: `Roms/vpx/<Title>/<Title>.png` wins; otherwise a picture in the
  folder whose name contains wheel/backglass/promo...
- VPX looks inside the table folder for its extras (see
  `Emulators/vpinball-*/docs/FileLayout.md`): `music/`, `pinmame/roms/`,
  `pinmame/nvram/`, `altsound/`, `pupvideos/`, `serum/`, `vni/`, `scripts/`,
  `<Name>.Flex` / `<Name>.UltraDMD` DMD folders, `<table>.directb2s`,
  `<table>.ini`, `<table>.vbs` (a .vbs next to the .vpx overrides the script),
  and writes `user/VPReg.ini` (the table's saved values, incl. high scores).
- VPX settings: `config/vpinball.ini` (VPX rewrites it; Arcadia re-applies a few
  cabinet settings before each launch). The renderer is chosen in F4.
- Ask the user (or check `config/vpinball.ini`) how their cabinet is set up —
  one screen, or playfield + backglass screen (BGFX only). Examples below come
  from a 2-screen cabinet (playfield + backglass on top) in desktop view.
- `Roms/` is git-ignored — tables are never committed.

## Steps

1. **Find the files.** Locate every archive / file the user named (often a
   table `.vpx` or zip + a "media pack" zip, sometimes a PuP pack and/or a ROM
   zip). Never delete or move the user's originals; copy from them.

2. **Unpack safely.** Each archive into its own new, empty folder under the
   session scratchpad (never into the repo). Do NOT unpack a PinMAME ROM zip
   (a zip of `.bin`/`.rom`/`.snd`/`.u*` chip files, named like `skatebll.zip`)
   — it is used as-is.

3. **Read the instructions.** Read every readme / `.txt` in the archives and
   follow them, translated to the layout above (e.g. "copy the folder into
   VisualPinball\Music" → `<table folder>/music/<folder>`). Media packs made for
   PinballX/PinUP frontends: keep them in `<table folder>/medias/`, and use the
   **wheel** image as Arcadia box art (`<Title>.png`). Windows-only parts
   (`.exe` tools, Future Pinball `.fpt` tables) can't be used — say so.

4. **Pick the pieces.**
   - Title: a readable name, e.g. `BrainScan (1994)`. Refuse to overwrite an
     existing `Roms/vpx/<Title>/` — ask first.
   - `.vpx`: if there are several versions (e.g. normal + "Kids", or two
     themes), each gets its own folder; share big assets (music, DMD folder,
     backglass, pinmame, PuP pack) by relative symlinks to the main folder
     instead of copying.
   - `.directb2s`: it must sit next to the `.vpx` named `<vpx name>.directb2s`.
     If there are "2 screens" / "3 screens" variants, use **2 screens** (for a
     playfield + backglass cabinet); keep the others in `extras/`. If the
     author says not to use a directb2s together with their PuP pack, follow
     that and keep it in `extras/`.
   - **PuP pack** (a folder with `screens.pup`, `playlists.pup`, option `.bat`
     files): it goes in `<table folder>/pupvideos/<pack name>/` — the name the
     script uses (`cPuPPack = "..."` / `PuPlayer.B2SInit "", "<name>"`). The
     option `.bat` files are Windows-only: do what the chosen one does by hand
     (copy that option's `*.pup` files from `PuP-Pack_Options/<option>/` to the
     pack root, write `ScreenType.txt` if it does, delete `pupinit.bat`). Pick
     the option matching the cabinet (e.g. "2 Screen" / "DMD on backglass" for
     playfield + backglass). "Desktop" options rely on `PuPDesktopPunch.exe`
     (Windows-only) to float PuP over the table — they don't work on Linux.
     PuP packs are video-heavy: on a modest PC they can make the table lag
     (check RAM / swap first; some tables have a "Slow PC" option in F12).

5. **Inspect the script** (from a scratch copy of the .vpx; `-ExtractVBS` writes
   next to the file it's given and follows symlinks, so never point it at the
   installed table):
   ```bash
   Emulators/vpinball-gl/VPinballX_GL -Ini <scratch>/x.ini -ExtractVBS "<scratch>/<table>.vpx"
   # (or Emulators/vpinball-bgfx/VPinballX_BGFX — whichever is installed)
   ```
   It writes `<table>.vbs` next to the scratch copy. Check:
   - **ROM needed?** `LoadVPM` + `Controller.Run` with `cGameName = "xxx"` means a
     PinMAME machine: it needs `xxx.zip` in `<table folder>/pinmame/roms/`.
     Coins and Start go to that ROM — without it the game cannot start. ROMs are
     copyrighted: never download them; tell the user the exact file name and
     where to put it (create the empty `pinmame/roms/` folder).
     No `LoadVPM` (e.g. only a leftover `cGameName`) = original table, no ROM.
   - **Filename case.** Windows ignores case; Linux doesn't. Compare every file
     the script references — `PlayMusic "Dir\file.mp3"`, FlexDMD/UltraDMD paths
     (`FlexPath & "Background.gif"`), PuP folders and overlay images
     (`"PuPOverlays\\Card0.png"` vs `card0.png`, `GIFS` vs `GIFs`), images,
     fonts — with the real names. Fix mismatches by adding a symlink with the
     script's spelling (e.g. `ln -s background.gif Background.gif`,
     `ln -s GIFs GIFS`); never rename or edit the table's own files. One failing
     asset in the init routine aborts the whole init (that silently broke a
     PinMAME start once).
   - **Windows-only features** (`MSXML2`, `ADODB.Stream`, `%TEMP%`,
     `WScript.Shell`, `System.Collections.*` .NET objects, PinUP version checks
     that look for `PinUPDisplayX.exe` via `fso.GetFolder(PuPlayer.getroot)`):
     a runtime error inside `Table1_Init` aborts the rest of the init, and the
     game half-starts (e.g. Start only adds players, no ball is served). Many
     newer scripts already skip these on Linux (`If PlatformOS = "windows"`).
     Otherwise fix it with a **sidecar script**: write the patched script to
     `<table folder>/<vpx name>.vbs` (VPX uses it instead of the embedded one;
     the .vpx stays untouched). Mark every change with `' ARCADIA PATCH`.
     Proven fixes (The Matrix (Original) 0.99.0): `On Error Resume Next` at the
     top of `CheckPupVersion`; replace `CreateObject("System.Collections.ArrayList")`
     with a small VBScript class (`Add/Insert/RemoveAt/Clear/Count`, default
     `Item`). Delete the sidecar if the table is later updated.
   - **Score display (desktop view).** With `[Player] BGSet` blank / 0, VPX runs
     in desktop view and `Table1.ShowDT` is True. If the script's desktop branch
     sets `UseFlexDMD = True`, the on-table score digits are hidden and the
     score goes to an external FlexDMD instead — on a 1-screen setup the
     playfield's score panel stays empty. To show the score on the table AND
     on a backglass screen (for bystanders): keep `UseFlexDMD = True` and, in a
     sidecar, comment out the DMD-init lines that hide the on-table digits
     (`Digits(i).Visible = False`, `digitgrid.Visible = False`); FlexDMD then
     feeds the backglass overlay (`[Plugin.B2SLegacy] BackglassDMDOverlay = 1`,
     `BackglassDMDAutoPos = 1` in `config/vpinball.ini`). Example: Pirates Life.
   - **On-table score panel misaligned** with the frame painted on the desktop
     backdrop (`BIMG`): read object positions with
     `python3 -I .claude/skills/install-vpx-table/vpxitems.py <table.vpx> [name filter]`
     (needs the `olefile` package for system Python: `sudo apt install
     python3-olefile` or `pip install olefile`), screenshot the
     `Visual Pinball Player` window (`import -window <id from wmctrl -l>`),
     measure the pixel offset, then shift the DMD collection in the sidecar
     (`for each x in <collection>: x.x = x.x + dx: x.y = ...: next`). Versions of
     the same table can need different shifts — their desktop cameras differ —
     and the result depends on the screen resolution. Example (Pirates Life at
     1080p): Split Enz `JPDMDAll` x-5/y-22/height+35; Epic Metal
     x+44/y+16/height-26; ~0.58 px per x unit, ~44 px per (y+46, height-75) step.

6. **Verify** the table is picked up by Arcadia:
   ```bash
   .venv/bin/python -c "
   from arcadia.common import config, emulators
   from arcadia.ui.content_scan import scan_roms
   cfg=config.load(); emu=emulators.load(cfg.emulators_path)
   [print(i.title,'|',i.target,'|',i.metadata['boxart']) for i in scan_roms(cfg, emu) if i.console=='vpx']"
   ```
   Then remove the scratch folders.

   **Scores:** the Scoreboard reads `<table folder>/user/VPReg.ini` (written
   when a game ends). Tables using `HighScoreN` / `HighScoreNName` need nothing.
   If the table's script saves its list under other keys (grep the script for
   `SaveValue`), add a `source = "vpreg"` recipe to `config/score_recipes.toml`
   (see the League of Legends one) and a test in `tests/test_scores.py`.
   PinMAME (ROM) tables keep scores in `pinmame/nvram/*.nv` — not read yet.

7. **Report** to the user: where it was installed, which backglass / PuP option
   was used, any ROM still needed (exact file name + folder), any case fixes
   made, and any Windows-only warnings. Launching a table is the user's job
   (Arcadia → Visual Pinball). If it misbehaves, read
   `~/.local/share/VPinballX/10.8/vpinball.log` for the last run (`grep` its
   process id) — look for ERROR lines, "Failed to resolve asset",
   "Runtime error on line N" (line numbers match the extracted script),
   missing sounds.
