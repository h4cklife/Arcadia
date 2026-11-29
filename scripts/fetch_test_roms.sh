#!/usr/bin/env bash
# Fetch LEGAL, freely-licensed test ROMs for validating the emulator pipeline.
#
# Source: pinobatch/240p-test-mini — the "240p Test Suite" homebrew, released
# under the GNU GPL (free to use and redistribute). These are purpose-built to
# verify emulator setups; they are NOT commercial game ROMs.
#
# This installs the NES build into Roms/nes/. Run on the cabinet (or anywhere)
# that has internet access.
set -euo pipefail
cd "$(dirname "$0")/.."

VER="v0.23"
BASE="https://github.com/pinobatch/240p-test-mini/releases/download/${VER}"

mkdir -p Roms/nes
echo "Fetching 240p Test Suite (NES, GPL) ..."
curl -fL --max-time 120 -o Roms/nes/240p-test-suite.nes "${BASE}/240pee.nes"

echo "Installed:"
ls -l Roms/nes/240p-test-suite.nes
echo
echo "This is a GPL homebrew test ROM. See Roms/nes/README.md for attribution."
