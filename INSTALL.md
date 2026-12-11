# Installing Arcadia

Arcadia runs on an **apt-based Linux** — Raspberry Pi OS, Debian, Ubuntu or Kali —
on a **Raspberry Pi 5 (arm64)** or an **x86_64 laptop**. The whole stack is
platform-agnostic; only the emulator core paths differ, and those are searched.

## Quick start (automated)

From the repository root on the target machine:

```bash
./install.sh
```

That one script, idempotently:

1. installs OS packages via `apt` (`python3-venv`, `retroarch`, and the apt
   emulator cores `libretro-nestopia` / `libretro-snes9x` / `libretro-genesisplusgx`);
2. finds a Python that can build a virtualenv and creates `.venv`;
3. installs Arcadia and its Python dependencies (`pip install -e '.[ui,serial,dev]'`,
   plus the `pi` extra on a Raspberry Pi);
4. downloads the cores that **aren't** in apt — **N64**, **Atari 2600** and
   **Arcade** — from the libretro buildbot (arch-aware) into
   `~/.config/retroarch/cores/`;
5. adds you to the `dialout` group (for the USB-serial coin acceptor); and
6. runs the test suite to verify.

### Options

| Flag | Effect |
|---|---|
| `--no-os` | Skip `apt`; only build the venv, install Python deps, fetch cores. |
| `--with-browser` | Also install Chromium (for the **Web** section). |
| `--with-service` | Also install the boot-to-cabinet `systemd` units (off by default). |
| `--skip-tests` | Don't run `pytest` at the end. |
| `--controls <preset>` | Arcade controls without being asked: `xarcade` (default), `dragonrise` (two DragonRise joystick boards, the Arcadia cabinet's mapping) or `keep`. |
| `--no-vpinball` | Don't download Visual Pinball X (x86_64 only). |

The README lists the rest (`--no-pc-games`, `--no-free-games`, `--no-sound-packs`,
`--harden`, ...); `./install.sh --help` shows them all.

After it finishes:

```bash
source .venv/bin/activate      # or call .venv/bin/… directly
bash scripts/run_ui.sh         # launch the front-end (windowed)
bash scripts/demo.sh           # credit daemon + CLI demo (no display)
```

> **`dialout` needs a re-login.** Group changes only apply to new sessions, so
> log out and back in (or reboot) before the serial coin acceptor will open
> `/dev/ttyUSB0` without `sudo`.

## Manual install

If you'd rather do it by hand, or you're on a non-apt distro:

### 1. OS packages

```bash
sudo apt install python3-venv python3-pip retroarch \
     libretro-nestopia libretro-snes9x libretro-genesisplusgx
```

On another distro, install the equivalents: Python 3.11+ with `venv`, RetroArch,
and the NES/SNES/Genesis libretro cores.

### 2. Virtualenv + Arcadia

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[ui,serial,dev]'     # add ,pi on a Raspberry Pi
```

If `python3 -m venv` fails with a missing-module error, your default `python3`
lacks the stdlib `venv`/`ensurepip` — install `python3-venv`, or use a specific
version that has it (e.g. `python3.13 -m venv .venv`).

### 3. Emulator cores not in apt (N64 / Atari / Arcade)

```bash
python scripts/fetch_cores.py          # into ~/.config/retroarch/cores/
# or by hand from https://buildbot.libretro.com/nightly/linux/<arch>/latest/
#   mupen64plus_next_libretro.so   stella_libretro.so   mame2003_plus_libretro.so
```

`<arch>` is `x86_64` on a laptop or `arm64` on a Pi 5. You can also get these from
**RetroArch > Online Updater > Core Downloader**.

### 3b. Arcade controls and Visual Pinball (optional)

```bash
.venv/bin/python -m arcadia.common.control_presets list            # xarcade, dragonrise
.venv/bin/python -m arcadia.common.control_presets apply dragonrise  # if that's your deck
.venv/bin/python scripts/fetch_vpinball.py                         # Visual Pinball X (x86_64)
```

X-Arcade is already set up in a fresh clone. You can switch later in F4 → Deck
profile.

### 4. Serial coin acceptor (optional)

```bash
sudo usermod -aG dialout "$USER"       # then log out/in
```

## Boot-to-cabinet autostart (optional)

To have the machine boot straight into Arcadia, install the `systemd` units:

```bash
./install.sh --with-service
# creditd is enabled; enable the UI once a display session exists:
sudo systemctl enable --now arcadia-ui.service
```

The units in `systemd/` are templated with your user, repo path and venv. The UI
unit needs a graphical session (an X11 desktop login; auto-login is recommended
for a cabinet).

## Verifying

```bash
.venv/bin/python -m pytest -q          # full test suite
.venv/bin/python scripts/coin_test.py  # read the serial coin acceptor (no ledger writes)
```

## Troubleshooting

- **A game won't launch / "core not found"** — install that console's core (step 3).
  Arcadia tells you exactly which `.so` it looked for and refunds the credit.
- **Fullscreen fails under WSL** — expected; Arcadia auto-launches emulators
  windowed on WSL. The real cabinet runs fullscreen.
- **Arcade romsets don't boot** — MAME sets are version-matched to the core;
  `mame2003_plus` expects ~MAME 0.78-era sets. Put each set in `Roms/arcade/` as a
  zip named by its short name (`pacman.zip`).
- **PSX** — needs a BIOS placed where RetroArch expects it (`~/.config/retroarch/system/`).
- **Arcade deck** — the X-Arcade is a keyboard/mouse HID; press **F3** in the UI to
  calibrate/apply it. Joystick boards: pick the matching preset in F4 → Deck
  profile, then check **F3 → P1 device / P2 device**. See the README's
  "Arcade deck and controls" section.
