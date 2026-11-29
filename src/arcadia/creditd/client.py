"""Client for talking to the credit daemon over its Unix socket."""

from __future__ import annotations

import json
import socket
import threading


class CreditDaemonError(RuntimeError):
    pass


class CreditClient:
    """Synchronous request/response client, with optional balance subscription."""

    def __init__(self, socket_path: str, timeout: float = 5.0):
        self.socket_path = socket_path
        self.timeout = timeout

    def _request(self, obj: dict) -> dict:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(self.timeout)
            try:
                s.connect(self.socket_path)
            except (FileNotFoundError, ConnectionRefusedError) as exc:
                raise CreditDaemonError(
                    f"credit daemon not reachable at {self.socket_path}: {exc}"
                ) from exc
            s.sendall((json.dumps(obj) + "\n").encode("utf-8"))
            buf = b""
            while b"\n" not in buf:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            line = buf.split(b"\n", 1)[0]
            resp = json.loads(line.decode("utf-8"))
        if not resp.get("ok", False):
            raise CreditDaemonError(resp.get("error", "unknown error"))
        return resp

    # -- high-level ops ---------------------------------------------------
    def ping(self) -> bool:
        return self._request({"cmd": "ping"}).get("ok", False)

    def balance(self) -> int:
        return int(self._request({"cmd": "balance"})["balance"])

    def insert_coin(self, pulses: int) -> dict:
        return self._request({"cmd": "insert_coin", "pulses": pulses})

    def credit(self, amount: int, reason: str = "", ref: str = "") -> int:
        return int(self._request(
            {"cmd": "credit", "amount": amount, "reason": reason, "ref": ref}
        )["balance"])

    def debit(self, amount: int, reason: str = "", ref: str = "") -> int:
        return int(self._request(
            {"cmd": "debit", "amount": amount, "reason": reason, "ref": ref}
        )["balance"])

    def history(self, limit: int = 50) -> list[dict]:
        return self._request({"cmd": "history", "limit": limit})["transactions"]

    def subscribe(self, callback, stop_event: threading.Event | None = None) -> threading.Thread:
        """Spawn a daemon thread that calls ``callback(balance)`` on each change.

        Returns the thread; pass a ``threading.Event`` to stop it cleanly.
        """
        stop_event = stop_event or threading.Event()

        def run() -> None:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                s.connect(self.socket_path)
                s.sendall(b'{"cmd": "subscribe"}\n')
                buf = b""
                while not stop_event.is_set():
                    try:
                        chunk = s.recv(4096)
                    except socket.timeout:
                        continue
                    except OSError:
                        break
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        if not line.strip():
                            continue
                        msg = json.loads(line.decode("utf-8"))
                        if "balance" in msg:
                            callback(int(msg["balance"]))

        t = threading.Thread(target=run, name="credit-subscribe", daemon=True)
        t.start()
        return t
