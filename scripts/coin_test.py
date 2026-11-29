#!/usr/bin/env python3
"""Coin-acceptor bring-up tool.

Reads coins straight from the serial bridge and prints each one with the credits
it would grant — WITHOUT touching the ledger or needing the daemon. Use this
first to confirm wiring + DG600F pulse programming before running the full app.

    python scripts/coin_test.py                 # uses config/arcadia.toml
    python scripts/coin_test.py --port /dev/ttyUSB0 --baud 115200

Requires the serial extra:  pip install -e '.[serial]'
"""

from __future__ import annotations

import argparse
import sys
import time

from arcadia.common import config as cfgmod
from arcadia.hw.coin import SerialCoinAcceptor


def main() -> int:
    ap = argparse.ArgumentParser(description="Arcadia coin-acceptor bring-up test")
    ap.add_argument("--config")
    ap.add_argument("--port", help="serial port (overrides config)")
    ap.add_argument("--baud", type=int, help="baud rate (overrides config)")
    args = ap.parse_args()

    cfg = cfgmod.load(args.config)
    port = args.port or cfg.serial_port
    baud = args.baud or cfg.serial_baud
    fmt = cfg.credits.format

    print(f"Listening on {port} @ {baud}.  Drop coins… (Ctrl-C to stop)\n")

    def on_coin(pulses: int) -> None:
        units = cfg.coin_map.get(pulses)
        if units is None:
            print(f"  coin: {pulses} pulses  ->  NO MAPPING "
                  f"(add '{pulses}' to [coins] in config)")
        else:
            print(f"  coin: {pulses} pulses  ->  +{units} units ({fmt(units)})")

    acc = SerialCoinAcceptor(port, baud)
    acc.start(on_coin)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nstopping…")
    finally:
        acc.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
