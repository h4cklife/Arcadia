"""Entry point for the credit daemon: `arcadia-creditd`."""

from __future__ import annotations

import argparse

from ..common import config as cfgmod
from ..common.logging import setup
from ..hw.coin import build_acceptor
from .ledger import Ledger
from .service import CreditService


def _on_coin(svc: CreditService, log, pulses: int) -> None:
    units = svc.apply_coin(pulses)
    if units is None:
        log.warning("coin: %s pulses -> no mapping (check [coins] in config)", pulses)
    else:
        log.info("coin: %s pulses -> +%s units (balance %s)",
                 pulses, units, svc.ledger.balance())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arcadia-creditd",
                                     description="Arcadia credit daemon")
    parser.add_argument("--config", help="path to arcadia.toml")
    args = parser.parse_args(argv)

    log = setup("creditd")
    cfg = cfgmod.load(args.config)
    ledger = Ledger(cfg.ledger_db)
    log.info("ledger %s opened; balance=%s", cfg.ledger_db, ledger.balance())

    svc = CreditService(ledger, cfg.socket_path, cfg.coin_map)

    acceptor = None
    if cfg.coin_backend != "mock":
        acceptor = build_acceptor(cfg.coin_backend, cfg.serial_port,
                                  cfg.serial_baud, cfg.coin_gpio_pin)
        try:
            acceptor.start(lambda pulses: _on_coin(svc, log, pulses))
            log.info("coin acceptor backend '%s' started", cfg.coin_backend)
        except Exception as exc:  # noqa: BLE001 - keep the daemon up regardless
            log.error("coin acceptor '%s' failed to start: %s", cfg.coin_backend, exc)
            acceptor = None

    log.info("listening on %s", cfg.socket_path)
    try:
        svc.serve_forever()
    finally:
        if acceptor is not None:
            acceptor.stop()
        ledger.close()
        log.info("creditd stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
