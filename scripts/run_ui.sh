#!/usr/bin/env bash
# Launch the front-end. Honors [ui] fullscreen_mode (borderless by default);
# pass --windowed for a dev window, or --display N to pick a monitor. Starts an
# embedded creditd if none is running. Requires the UI extra: pip install -e '.[ui]'
set -euo pipefail
cd "$(dirname "$0")/.."
exec python -m arcadia.ui.app "$@"
