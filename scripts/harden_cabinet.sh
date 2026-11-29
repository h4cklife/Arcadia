#!/usr/bin/env bash
# harden_cabinet.sh — disable desktop keyboard shortcuts that an arcade deck can
# trigger by accident. An X-Arcade's P1 buttons send Left-Ctrl / Left-Alt /
# Left-Shift and the joystick sends the arrow keys, so e.g. Button1+Button2+Left
# == Ctrl+Alt+Left, which most desktops use to SWITCH WORKSPACE — the game seems
# to "jump away" or vanish. This neutralizes those collisions.
#
# Run ONCE on the arcade machine, as the user who runs Arcadia (NOT root, unless
# you pass --vt). It is idempotent and only changes the desktop session's own
# settings. Deliberately NOT part of install.sh — run it when you want it.
#
#   ./scripts/harden_cabinet.sh        # disable the shortcut collisions
#   ./scripts/harden_cabinet.sh --vt   # also block Ctrl+Alt+Fn VT switching (sudo)
#   ./scripts/harden_cabinet.sh --help
set -euo pipefail

DO_VT=0
for a in "$@"; do
  case "$a" in
    --vt) DO_VT=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: harden_cabinet.sh [--vt]
  (no args)  Disable desktop shortcuts an arcade deck can trigger (workspace
             switching via Ctrl+Alt+Arrow, the Alt+Space window menu). Supports
             XFCE (Kali/Debian default) and GNOME. No sudo needed.
  --vt       Also block Ctrl+Alt+Fn virtual-terminal switching by writing an
             Xorg snippet (needs sudo; effective after the next X restart).
             Caveat: you then can't drop to a TTY with Ctrl+Alt+Fn — fine for a
             locked cabinet, inconvenient for maintenance.
EOF
      exit 0 ;;
    *) echo "unknown option: $a (try --help)"; exit 2 ;;
  esac
done

say()  { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!  %s\033[0m\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

# Set an xfwm4 shortcut to the "empty" action (its documented way to disable a
# binding), creating the property if needed. Never aborts the script.
xf_disable() {
  local prop="$1"
  xfconf-query -c xfce4-keyboard-shortcuts -p "$prop" -s empty 2>/dev/null \
    || xfconf-query -c xfce4-keyboard-shortcuts -p "$prop" -n -t string -s empty 2>/dev/null \
    || true
}

harden_xfce() {
  have xfconf-query || { warn "xfconf-query not found; is this really XFCE?"; return 1; }
  say "XFCE: collapsing to a single workspace (Ctrl+Alt+Arrow then has nowhere to go)"
  xfconf-query -c xfwm4 -p /general/workspace_count -s 1 2>/dev/null \
    || xfconf-query -c xfwm4 -p /general/workspace_count -n -t int -s 1 2>/dev/null \
    || warn "could not set workspace_count (continuing)"

  say "XFCE: disabling shortcut collisions (Ctrl+Alt+Arrow, move-to-workspace, Alt+Space)"
  # Both <Primary> (newer XFCE) and <Control> (older) spellings, to be safe.
  local mods arrows p
  for arrows in Left Right Up Down; do
    for mods in '<Primary><Alt>' '<Control><Alt>' \
                '<Primary><Shift><Alt>' '<Control><Shift><Alt>'; do
      xf_disable "/xfwm4/custom/${mods}${arrows}"
    done
  done
  xf_disable '/xfwm4/custom/<Alt>space'     # window operations menu (Alt + P1 B3)
  xf_disable '/xfwm4/custom/<Primary><Alt>d'
  xf_disable '/xfwm4/custom/<Control><Alt>d'
  echo "   applied (xfwm4 picks these up live — no logout needed)"
}

harden_gnome() {
  have gsettings || { warn "gsettings not found"; return 1; }
  say "GNOME: clearing workspace-switch / move keybindings"
  local k
  for k in switch-to-workspace-left switch-to-workspace-right \
           switch-to-workspace-up switch-to-workspace-down \
           move-to-workspace-left move-to-workspace-right \
           move-to-workspace-up move-to-workspace-down; do
    gsettings set org.gnome.desktop.wm.keybindings "$k" "[]" 2>/dev/null || true
  done
  echo "   applied"
}

DESKTOP="${XDG_CURRENT_DESKTOP:-unknown}"
say "Cabinet hardening — desktop: $DESKTOP"
case "$DESKTOP" in
  *XFCE*|*xfce*)             harden_xfce  || warn "XFCE hardening incomplete" ;;
  *GNOME*|*gnome*|*ubuntu*|*Unity*) harden_gnome || warn "GNOME hardening incomplete" ;;
  *)
    warn "Desktop '$DESKTOP' not recognized; trying by available tools."
    if   have xfconf-query; then harden_xfce
    elif have gsettings;    then harden_gnome
    else warn "No xfconf-query or gsettings — disable Ctrl+Alt+Arrow by hand (see README)."
    fi ;;
esac

if [ "$DO_VT" -eq 1 ]; then
  say "Blocking Ctrl+Alt+Fn VT switching (Xorg snippet; needs sudo)"
  SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
  SNIP="/etc/X11/xorg.conf.d/10-arcadia-novtswitch.conf"
  $SUDO mkdir -p /etc/X11/xorg.conf.d
  printf 'Section "ServerFlags"\n    Option "DontVTSwitch" "on"\nEndSection\n' \
    | $SUDO tee "$SNIP" >/dev/null && \
    echo "   wrote $SNIP (effective after the next X restart / reboot)"
fi

say "Done. Test A+B + joystick Left/Right in a game — it should do nothing now."
