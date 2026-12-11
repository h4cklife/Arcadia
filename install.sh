#!/usr/bin/env bash
#
# Arcadia installer — build the venv, install Python + OS dependencies, and fetch
# the emulator cores that aren't in apt. Idempotent: safe to re-run.
#
# Target: an apt-based Linux (Raspberry Pi OS / Debian / Ubuntu / Kali), on a
# Raspberry Pi 5 (arm64) or an x86_64 laptop. See INSTALL.md for other distros.
#
# Usage:
#   ./install.sh                 # full install (OS deps + venv + cores + tests)
#   ./install.sh --no-os         # skip apt; just venv + Python deps + cores
#   ./install.sh --with-browser  # also install chromium (for the Web section)
#   ./install.sh --with-service  # also install the boot-to-cabinet systemd units
#   ./install.sh --skip-tests    # don't run the pytest verification at the end
#   ./install.sh --harden        # apply desktop-shortcut hardening without asking
#   ./install.sh --no-harden     # never offer desktop-shortcut hardening
#   ./install.sh --no-pc-games   # don't download the free PC games (Doom/Freedoom/
#                                #   Wolfenstein 3D/Quake shareware); engines still installed
#   ./install.sh --no-free-games # don't download the free arcade + freeware games
#   ./install.sh --accept-mame-terms  # accept the free arcade ROMs' non-commercial
#                                #   terms without being asked
#   ./install.sh --no-sound-packs  # don't download the free CC0 menu-sound packs
#                                #   (the built-in sound packs still work)
#   ./install.sh --no-vpinball   # don't download Visual Pinball X (BGFX + OpenGL
#                                #   builds, ~320 MB; x86_64 only) for the
#                                #   "Visual Pinball" system
#   ./install.sh --controls xarcade     # arcade controls preset without asking:
#   ./install.sh --controls dragonrise  #   xarcade (default) | dragonrise (two
#   ./install.sh --controls keep        #   DragonRise USB joystick boards, the
#                                #   original Arcadia cabinet's mapping) | keep
#                                #   (leave the current control files alone)
#
# Arcade controls: asked once in an interactive terminal (default X-Arcade);
# a non-interactive run keeps the current control files. Change it later in
# F4 -> Deck profile.
#
# By default, when a supported desktop (XFCE/GNOME) is detected on a non-WSL box,
# the installer OFFERS to run scripts/harden_cabinet.sh (prompts yes/no); it never
# runs it unattended unless you pass --harden.
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO"

WITH_OS=1
WITH_BROWSER=0
WITH_SERVICE=0
RUN_TESTS=1
HARDEN=ask          # ask (prompt if interactive) | yes | no
WITH_PC_GAMES=1
WITH_FREE_GAMES=1
MAME_TERMS=""
WITH_SOUND_PACKS=1
WITH_VPINBALL=1
CONTROLS=ask        # ask (prompt if interactive) | keep | <preset name>
_want_controls=0
for arg in "$@"; do
  if [ "$_want_controls" -eq 1 ]; then CONTROLS="$arg"; _want_controls=0; continue; fi
  case "$arg" in
    --controls)     _want_controls=1 ;;
    --controls=*)   CONTROLS="${arg#--controls=}" ;;
    --no-os)        WITH_OS=0 ;;
    --with-browser) WITH_BROWSER=1 ;;
    --with-service) WITH_SERVICE=1 ;;
    --skip-tests)   RUN_TESTS=0 ;;
    --harden)       HARDEN=yes ;;
    --no-harden)    HARDEN=no ;;
    --no-pc-games)  WITH_PC_GAMES=0 ;;
    --no-free-games) WITH_FREE_GAMES=0 ;;
    --accept-mame-terms) MAME_TERMS="--accept-mame-terms" ;;
    --no-sound-packs) WITH_SOUND_PACKS=0 ;;
    --no-vpinball)  WITH_VPINBALL=0 ;;
    -h|--help)      sed -n '2,/^set -euo/{/^set -euo/!p}' "$0"; exit 0 ;;
    *) echo "unknown option: $arg (try --help)"; exit 2 ;;
  esac
done
if [ "$_want_controls" -eq 1 ]; then
  echo "--controls needs a preset name: xarcade | dragonrise | keep"; exit 2
fi

say()  { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!  %s\033[0m\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

# ---- detect platform -------------------------------------------------------
ARCH="$(uname -m)"
IS_PI=0; IS_WSL=0
grep -qi 'raspberry pi' /proc/cpuinfo /sys/firmware/devicetree/base/model 2>/dev/null && IS_PI=1
grep -qi microsoft /proc/version 2>/dev/null && IS_WSL=1
say "Arcadia install — arch=$ARCH pi=$IS_PI wsl=$IS_WSL repo=$REPO"

SUDO=""
if [ "$(id -u)" -ne 0 ]; then SUDO="sudo"; fi

# ---- OS packages (apt) -----------------------------------------------------
if [ "$WITH_OS" -eq 1 ]; then
  if ! have apt-get; then
    warn "no apt-get found. Re-run with --no-os and install the equivalents of:"
    warn "  python3-venv python3-pip retroarch libretro-nestopia libretro-snes9x"
    warn "  libretro-genesisplusgx   (see INSTALL.md)"
    exit 1
  fi
  say "Installing OS packages (apt)"
  PKGS=(python3-venv python3-pip python3-dev retroarch
        libretro-nestopia libretro-snes9x libretro-genesisplusgx
        xdotool wmctrl)   # xdotool/wmctrl: refocus the menu after a ROM exits
  # 'chromium' on Debian/Pi OS/Kali; Ubuntu calls it 'chromium-browser'.
  [ "$WITH_BROWSER" -eq 1 ] && PKGS+=(chromium)
  $SUDO apt-get update
  # Install forgivingly: a missing core package shouldn't abort the whole run.
  $SUDO apt-get install -y "${PKGS[@]}" || \
    warn "some apt packages failed; continuing (check names for your distro)"
  # PC Games extras, in their own call so a missing one can't block the rest:
  #   doom-wad-shareware (Debian non-free) + freedoom: free Doom game data
  #   innoextract: unpacks GOG installers when you add the full (bought) games
  # (scripts/fetch_pc_games.py downloads the game data itself when these aren't
  # available, e.g. non-free disabled.)
  $SUDO apt-get install -y innoextract || warn "innoextract not installed"
  if [ "$WITH_PC_GAMES" -eq 1 ]; then
    $SUDO apt-get install -y doom-wad-shareware freedoom || \
      warn "Doom shareware / Freedoom packages unavailable; will download instead"
  fi
else
  say "Skipping OS packages (--no-os)"
fi

# ---- pick a venv-capable Python -------------------------------------------
say "Locating a Python that can build a venv"
PYBIN=""
for c in python3.13 python3.12 python3.11 python3 python3.14; do
  if have "$c" && "$c" -c 'import venv, ensurepip' >/dev/null 2>&1; then
    PYBIN="$(command -v "$c")"; break
  fi
done
if [ -z "$PYBIN" ]; then
  warn "no Python with venv+ensurepip found. On Debian/Ubuntu: sudo apt install python3-venv"
  exit 1
fi
echo "   using $PYBIN ($("$PYBIN" --version 2>&1))"

# ---- venv + Python deps ----------------------------------------------------
say "Creating virtualenv (.venv) and installing Python dependencies"
[ -d .venv ] || "$PYBIN" -m venv .venv
# shellcheck disable=SC1091
EXTRAS="ui,serial,dev"
[ "$IS_PI" -eq 1 ] && EXTRAS="${EXTRAS},pi"
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[${EXTRAS}]"

# ---- arcade controls (control preset) --------------------------------------
# A preset = config/presets/controls/<name>/ (deck.toml, retroarch-input.cfg,
# optional vpinball_buttons.toml), copied into config/ (old files -> *.bak).
say "Arcade controls"
if [ "$CONTROLS" = "ask" ]; then
  if [ -t 0 ]; then
    echo "   Which controls does this cabinet have?"
    echo "     1) X-Arcade (keyboard-style deck)                     [default]"
    echo "     2) DragonRise joystick boards (the Arcadia cabinet's mapping)"
    echo "     3) Keep my current control files"
    printf '   You can change this later in F4 -> Deck profile. Choice [1]: '
    read -r _ans
    case "$_ans" in
      2) CONTROLS=dragonrise ;;
      3) CONTROLS=keep ;;
      *) CONTROLS=xarcade ;;
    esac
  else
    CONTROLS=keep
    echo "   non-interactive shell: keeping the current control files"
    echo "   (pick one with --controls xarcade|dragonrise, or later in F4)"
  fi
fi
if [ "$CONTROLS" = "keep" ]; then
  echo "   keeping the current control files"
elif .venv/bin/python -m arcadia.common.control_presets apply "$CONTROLS" \
       --config-dir "$REPO/config"; then
  echo "   control preset: $CONTROLS"
  if [ "$CONTROLS" = "dragonrise" ]; then
    echo "   Note: P1/P2 are pinned to the original cabinet's USB ports. If the"
    echo "   boards answer as the wrong player (or not at all), press F3 in Arcadia"
    echo "   and redo 'P1 device' / 'P2 device'."
  fi
else
  warn "control preset '$CONTROLS' not applied (see the error above);"
  warn "available: .venv/bin/python -m arcadia.common.control_presets list"
fi

# ---- non-apt emulator cores ------------------------------------------------
say "Fetching emulator cores not in apt (N64 / Atari / Arcade / PC / Freeware)"
.venv/bin/python scripts/fetch_cores.py || \
  warn "core download failed; install missing cores via RetroArch Online Updater"

# ---- PC Games: engine files + free games -----------------------------------
# prboom.wad / ecwolf.pk3 go to RetroArch's system folder; the free games
# (verified by checksum) to Roms/pc/. Nothing already present is replaced.
if [ "$WITH_PC_GAMES" -eq 1 ]; then
  say "Installing PC Games (Doom, Freedoom 1+2, Wolfenstein 3D and Quake shareware)"
  .venv/bin/python scripts/fetch_pc_games.py || \
    warn "some PC game files failed; re-run: .venv/bin/python scripts/fetch_pc_games.py"
else
  say "PC Games: engine files only (--no-pc-games)"
  .venv/bin/python scripts/fetch_pc_games.py --only system || \
    warn "PC engine files failed; re-run: .venv/bin/python scripts/fetch_pc_games.py --only system"
fi

# ---- free arcade ROMs + freeware games ------------------------------------
# Arcade: ROMs their owners released for free, non-commercial use, from
# mamedev.org (asks you to accept those terms, or --accept-mame-terms).
# Freeware: Cave Story, Dinothawr, Rick Dangerous, Mr. Boom -> Roms/freeware/.
if [ "$WITH_FREE_GAMES" -eq 1 ]; then
  say "Installing free arcade games (mamedev.org) and freeware games"
  # shellcheck disable=SC2086
  .venv/bin/python scripts/fetch_free_games.py $MAME_TERMS || \
    warn "some free games failed; re-run: .venv/bin/python scripts/fetch_free_games.py"
else
  say "Free arcade + freeware games: skipped (--no-free-games)"
fi

# ---- free menu-sound packs (CC0) -------------------------------------------
# Kenney "Interface Sounds" + Juhani Junkala's retro collection -> Sounds/.
if [ "$WITH_SOUND_PACKS" -eq 1 ]; then
  say "Installing the free CC0 menu-sound packs (opengameart.org)"
  .venv/bin/python scripts/fetch_sounds.py || \
    warn "sound packs failed; re-run: .venv/bin/python scripts/fetch_sounds.py"
else
  say "Free menu-sound packs: skipped (--no-sound-packs)"
fi

# ---- Visual Pinball X (standalone) -----------------------------------------
# Pinned release from GitHub (BGFX + OpenGL builds, picked in F4), checked by
# SHA-256 -> Emulators/vpinball-bgfx/ and Emulators/vpinball-gl/.
# Tables (not included) go in Roms/vpx/<Table name>/<Table name>.vpx.
if [ "$WITH_VPINBALL" -eq 1 ] && [ "$ARCH" = "x86_64" ]; then
  say "Installing Visual Pinball X (github.com/vpinball/vpinball)"
  echo "   Visual Pinball X — free software (GPLv3+) by the Visual Pinball team."
  echo "   Downloading the official release from github.com/vpinball/vpinball."
  echo "   (Skip it with --no-vpinball.)"
  .venv/bin/python scripts/fetch_vpinball.py || \
    warn "Visual Pinball failed; re-run: .venv/bin/python scripts/fetch_vpinball.py"
elif [ "$WITH_VPINBALL" -eq 1 ]; then
  say "Visual Pinball X: skipped (no Linux build for $ARCH)"
else
  say "Visual Pinball X: skipped (--no-vpinball)"
fi

# ---- serial permissions ----------------------------------------------------
if ! id -nG "$USER" 2>/dev/null | grep -qw dialout; then
  say "Adding $USER to the 'dialout' group (serial coin acceptor)"
  $SUDO usermod -aG dialout "$USER" && \
    warn "log out and back in (or reboot) for 'dialout' to take effect"
fi

# ---- deck input permissions (exit-game combo) ------------------------------
# The "hold P1 Start + P2 Start to exit a game" combo reads the X-Arcade directly
# (/dev/input/event*, owned by group 'input') because RetroArch has keyboard
# focus while a game runs.
if ! id -nG "$USER" 2>/dev/null | grep -qw input; then
  say "Adding $USER to the 'input' group (deck exit-game combo)"
  $SUDO usermod -aG input "$USER" && \
    warn "log out and back in (or reboot) for 'input' to take effect"
fi

# ---- joystick-deck key bridge (/dev/uinput) --------------------------------
# On a joystick-kind deck, letting a control on ANY pinned board inject a real
# keystroke (e.g. so two independent boards can share one pinball flipper)
# needs a virtual keyboard via uinput. /dev/uinput is root-only by default;
# grant the 'input' group (already set up above) read/write access to it.
UINPUT_RULE=/etc/udev/rules.d/99-arcadia-uinput.rules
if [ ! -f "$UINPUT_RULE" ]; then
  say "Adding a udev rule for /dev/uinput access (joystick-deck key bridge)"
  echo 'KERNEL=="uinput", GROUP="input", MODE="0660"' | $SUDO tee "$UINPUT_RULE" >/dev/null && \
    $SUDO udevadm control --reload-rules && $SUDO udevadm trigger && \
    warn "log out and back in (or reboot) for /dev/uinput access to take effect"
fi
# The udev rule above only re-applies when /dev/uinput's node is freshly
# created (module load / boot); on at least one machine it didn't stick
# after a reboot and silently fell back to root-only, breaking the key
# bridge until this file re-asserted the permission. A tmpfiles.d entry
# re-applies it on every boot regardless, so add it as a backstop too.
UINPUT_TMPFILES=/etc/tmpfiles.d/99-arcadia-uinput.conf
if [ ! -f "$UINPUT_TMPFILES" ]; then
  say "Adding a tmpfiles.d rule to keep /dev/uinput writable across reboots"
  echo 'z /dev/uinput 0660 root input' | $SUDO tee "$UINPUT_TMPFILES" >/dev/null && \
    $SUDO systemd-tmpfiles --create "$UINPUT_TMPFILES"
fi

# ---- optional: desktop-shortcut hardening ----------------------------------
# An arcade deck's buttons send Ctrl/Alt/Shift and the stick sends arrows, so
# e.g. P1 Button1+Button2+Left == Ctrl+Alt+Left == the desktop's switch-workspace
# shortcut (the game "jumps away" or hides). Offer to disable those collisions
# when a supported desktop is actually present. Skipped on WSL (no cabinet).
detect_desktop() {
  local de="${XDG_CURRENT_DESKTOP:-}"
  if printf '%s' "$de" | grep -qiE 'xfce'; then echo xfce; return; fi
  if printf '%s' "$de" | grep -qiE 'gnome|unity|ubuntu'; then echo gnome; return; fi
  if have xfconf-query; then echo xfce; return; fi
  if have gsettings && [ -n "$de" ]; then echo gnome; return; fi
  echo none
}
# Return 0 = workspace-switch shortcut is live (needs hardening), 1 = already
# mitigated, 2 = couldn't tell (offer anyway).
desktop_needs_hardening() {
  case "$1" in
    xfce)
      local wc; wc="$(xfconf-query -c xfwm4 -p /general/workspace_count 2>/dev/null || echo "")"
      [ -z "$wc" ] && return 2
      { [ "$wc" -gt 1 ] 2>/dev/null && return 0; } || return 1 ;;
    gnome)
      local v; v="$(gsettings get org.gnome.desktop.wm.keybindings switch-to-workspace-left 2>/dev/null || echo "")"
      [ -z "$v" ] && return 2
      case "$v" in "@as []"|"[]") return 1 ;; *) return 0 ;; esac ;;
    *) return 2 ;;
  esac
}

if [ "$IS_WSL" -ne 1 ]; then
  DE="$(detect_desktop)"
  if [ "$DE" != "none" ]; then
    say "Desktop detected ($DE): checking for arcade-deck shortcut collisions"
    if desktop_needs_hardening "$DE"; then NEED=0; else NEED=$?; fi
    if [ "$NEED" -eq 1 ] && [ "$HARDEN" != "yes" ]; then
      echo "   already looks hardened (no workspace-switch shortcut); nothing to do."
    else
      echo "   An arcade deck can trigger desktop shortcuts, e.g."
      echo "   P1 Button1 + Button2 + joystick Left == Ctrl+Alt+Left == switch workspace,"
      echo "   which makes a running game jump to another screen or vanish."
      RUN_HARDEN=0
      if   [ "$HARDEN" = "yes" ]; then RUN_HARDEN=1
      elif [ "$HARDEN" = "no" ];  then echo "   (skipped: --no-harden)"
      elif [ -t 0 ]; then
        printf '   Disable these shortcuts now (scripts/harden_cabinet.sh)? [y/N] '
        read -r _ans
        case "$_ans" in
          [Yy]*) RUN_HARDEN=1 ;;
          *)     echo "   skipped — run it later: ./scripts/harden_cabinet.sh" ;;
        esac
      else
        warn "non-interactive shell: skipping. Run ./scripts/harden_cabinet.sh,"
        warn "or re-run the installer with --harden to apply it unattended."
      fi
      if [ "$RUN_HARDEN" -eq 1 ]; then bash scripts/harden_cabinet.sh; fi
    fi
  fi
fi

# ---- optional: boot-to-cabinet systemd units -------------------------------
if [ "$WITH_SERVICE" -eq 1 ]; then
  say "Installing systemd units (boot-to-cabinet)"
  tmp="$(mktemp -d)"
  for unit in arcadia-creditd arcadia-ui; do
    sed -e "s#^User=.*#User=${USER}#" \
        -e "s#^WorkingDirectory=.*#WorkingDirectory=${REPO}#" \
        -e "s#^ExecStart=.*#ExecStart=${REPO}/.venv/bin/${unit}#" \
        "systemd/${unit}.service" > "${tmp}/${unit}.service"
    $SUDO install -m 0644 "${tmp}/${unit}.service" "/etc/systemd/system/${unit}.service"
  done
  rm -rf "$tmp"
  $SUDO systemctl daemon-reload
  $SUDO systemctl enable arcadia-creditd.service
  warn "creditd enabled. The UI unit needs a display session — enable it during"
  warn "cabinet setup: sudo systemctl enable --now arcadia-ui.service"
fi

# ---- verify ----------------------------------------------------------------
if [ "$RUN_TESTS" -eq 1 ]; then
  say "Verifying with the test suite"
  .venv/bin/python -m pytest -q || warn "tests reported failures (see above)"
fi

say "Done"
cat <<EOF
Next steps:
  source .venv/bin/activate         # or call .venv/bin/... directly
  bash scripts/run_ui.sh            # launch the front-end (windowed)
  bash scripts/demo.sh              # credit daemon + CLI demo (no display)

Notes:
  - RetroArch needs a display. On a headless/SSH box, run the UI on the console.
  - PSX needs a BIOS placed where RetroArch expects it (see INSTALL.md).
  - Arcade romsets are version-matched to mame2003_plus; some may not boot.
  - PC Games: add bought games (GOG/Steam) to Roms/pc/ — see README "PC Games".
  - Free arcade ROMs (mamedev.org) are for non-commercial use only.
EOF
