#!/usr/bin/env bash
# One-command local demo: start the credit daemon, then drive it from the CLI.
# Requires: pip install -e . (from the project root).
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== starting credit daemon =="
python -m arcadia.creditd &
CREDITD_PID=$!
trap 'kill "$CREDITD_PID" 2>/dev/null || true' EXIT
sleep 1

echo "== balance =="
python -m arcadia.cli balance
echo "== insert a quarter (25 pulses) =="
python -m arcadia.cli insert 25
echo "== insert a nickel (5 pulses) =="
python -m arcadia.cli insert 5
echo "== play a ROM (debit 25) =="
python -m arcadia.cli debit 25 --reason play
echo "== ledger =="
python -m arcadia.cli ledger
echo "== done; stopping daemon =="
