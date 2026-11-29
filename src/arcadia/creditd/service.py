"""Local socket service exposing the ledger to the UI and games.

Protocol: newline-delimited JSON over a Unix domain socket. One request object
per line; one response object per line. A ``subscribe`` request keeps the
connection open and streams ``{"event": "balance", "balance": N}`` lines on
every committed change.
"""

from __future__ import annotations

import json
import os
import queue
import socket
import threading

from ..common.models import CreditError, InsufficientCredits, TxType
from .ledger import Ledger


class CreditService:
    def __init__(self, ledger: Ledger, socket_path: str, coin_map: dict[int, int]):
        self.ledger = ledger
        self.socket_path = socket_path
        self.coin_map = coin_map
        self._srv: socket.socket | None = None
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()

    # -- lifecycle --------------------------------------------------------
    def start(self) -> None:
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.socket_path)
        srv.listen(16)
        srv.settimeout(0.5)
        self._srv = srv
        t = threading.Thread(target=self._accept_loop, name="creditd-accept", daemon=True)
        t.start()
        self._threads.append(t)

    def serve_forever(self) -> None:
        self.start()
        try:
            while not self._stop.is_set():
                self._stop.wait(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def stop(self) -> None:
        self._stop.set()
        if self._srv is not None:
            try:
                self._srv.close()
            finally:
                self._srv = None
        if os.path.exists(self.socket_path):
            try:
                os.unlink(self.socket_path)
            except OSError:
                pass

    # -- coin application -------------------------------------------------
    def apply_coin(self, pulses: int) -> int | None:
        """Map a pulse count to credits and post them to the ledger.

        Returns the base units granted, or None if the pulse count isn't in the
        coin map. Shared by the socket ``insert_coin`` command and the hardware
        coin-acceptor callback.
        """
        units = self.coin_map.get(int(pulses))
        if units is None:
            return None
        self.ledger.credit(units, reason=f"coin:{pulses}p", tx_type=TxType.COIN)
        return units

    # -- connection handling ---------------------------------------------
    def _accept_loop(self) -> None:
        while not self._stop.is_set() and self._srv is not None:
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle, args=(conn,), daemon=True)
            t.start()
            self._threads.append(t)

    def _handle(self, conn: socket.socket) -> None:
        events: "queue.Queue[dict]" = queue.Queue()
        subscribed = False

        def on_change(balance: int) -> None:
            events.put({"event": "balance", "balance": balance})

        writer_lock = threading.Lock()

        def send(obj: dict) -> None:
            with writer_lock:
                conn.sendall((json.dumps(obj) + "\n").encode("utf-8"))

        try:
            conn.settimeout(0.5)
            buf = b""
            pump_thread: threading.Thread | None = None
            pump_stop = threading.Event()

            def pump() -> None:
                while not pump_stop.is_set():
                    try:
                        evt = events.get(timeout=0.3)
                    except queue.Empty:
                        continue
                    try:
                        send(evt)
                    except OSError:
                        pump_stop.set()
                        return

            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    resp = self._dispatch(line, on_change, lambda: subscribed)
                    if resp.get("_subscribe") and not subscribed:
                        subscribed = True
                        self.ledger.subscribe(on_change)
                        pump_thread = threading.Thread(target=pump, daemon=True)
                        pump_thread.start()
                        resp.pop("_subscribe", None)
                    try:
                        send(resp)
                    except OSError:
                        break
        finally:
            if subscribed:
                self.ledger.unsubscribe(on_change)
            try:
                conn.close()
            except OSError:
                pass

    # -- command dispatch -------------------------------------------------
    def _dispatch(self, line: bytes, on_change, _is_subscribed) -> dict:
        try:
            req = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            return {"ok": False, "error": f"bad request: {exc}"}
        cmd = req.get("cmd")
        try:
            if cmd == "ping":
                return {"ok": True}
            if cmd == "balance":
                return {"ok": True, "balance": self.ledger.balance()}
            if cmd == "insert_coin":
                pulses = int(req.get("pulses", 0))
                units = self.apply_coin(pulses)
                if units is None:
                    return {"ok": False, "error": f"unknown coin: {pulses} pulses"}
                return {"ok": True, "balance": self.ledger.balance(), "granted": units}
            if cmd == "credit":
                amount = int(req.get("amount", 0))
                self.ledger.credit(amount, reason=req.get("reason", ""),
                                   ref=req.get("ref", ""))
                return {"ok": True, "balance": self.ledger.balance()}
            if cmd == "debit":
                amount = int(req.get("amount", 0))
                self.ledger.debit(amount, reason=req.get("reason", ""),
                                  ref=req.get("ref", ""))
                return {"ok": True, "balance": self.ledger.balance()}
            if cmd == "history":
                limit = int(req.get("limit", 50))
                txs = self.ledger.history(limit)
                return {"ok": True, "transactions": [
                    {"id": t.id, "ts": t.ts, "type": t.type.value, "amount": t.amount,
                     "balance_after": t.balance_after, "reason": t.reason, "ref": t.ref}
                    for t in txs
                ]}
            if cmd == "subscribe":
                return {"ok": True, "balance": self.ledger.balance(), "_subscribe": True}
            return {"ok": False, "error": f"unknown cmd: {cmd!r}"}
        except InsufficientCredits as exc:
            return {"ok": False, "error": "insufficient_credits", "detail": str(exc)}
        except CreditError as exc:
            return {"ok": False, "error": "credit_error", "detail": str(exc)}
        except (ValueError, TypeError) as exc:
            return {"ok": False, "error": "bad_args", "detail": str(exc)}
