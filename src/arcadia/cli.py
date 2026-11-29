"""`arcadia-credit` — inspect and drive the credit daemon from the terminal."""

from __future__ import annotations

import argparse

from .common import config as cfgmod
from .creditd.client import CreditClient, CreditDaemonError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arcadia-credit",
                                     description="Arcadia credit tool")
    parser.add_argument("--config")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("balance", help="show current balance")
    sub.add_parser("ping", help="check the daemon is up")

    p_coin = sub.add_parser("insert", help="simulate inserting a coin (by pulses)")
    p_coin.add_argument("pulses", type=int)

    p_cr = sub.add_parser("credit", help="add credits")
    p_cr.add_argument("amount", type=int)
    p_cr.add_argument("--reason", default="cli")

    p_db = sub.add_parser("debit", help="remove credits")
    p_db.add_argument("amount", type=int)
    p_db.add_argument("--reason", default="cli")

    p_hist = sub.add_parser("ledger", help="show recent transactions")
    p_hist.add_argument("-n", type=int, default=20)

    args = parser.parse_args(argv)
    cfg = cfgmod.load(args.config)
    client = CreditClient(cfg.socket_path)
    fmt = cfg.credits.format

    try:
        if args.cmd == "ping":
            print("ok" if client.ping() else "no response")
        elif args.cmd == "balance":
            b = client.balance()
            print(f"{fmt(b)}   ({b} base units)")
        elif args.cmd == "insert":
            r = client.insert_coin(args.pulses)
            print(f"granted {r['granted']} units -> {fmt(r['balance'])}")
        elif args.cmd == "credit":
            print(fmt(client.credit(args.amount, reason=args.reason)))
        elif args.cmd == "debit":
            print(fmt(client.debit(args.amount, reason=args.reason)))
        elif args.cmd == "ledger":
            for t in client.history(args.n):
                print(f"#{t['id']:<5} {t['ts']}  {t['type']:<7} "
                      f"{t['amount']:>8}  bal={t['balance_after']:<8} {t['reason']}")
    except CreditDaemonError as exc:
        print(f"error: {exc}")
        if "not reachable" in str(exc):
            print("(is the daemon running? start it with: arcadia-creditd)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
