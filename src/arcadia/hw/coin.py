"""Coin acceptor abstraction.

A programmable acceptor emits a configured number of pulses per accepted coin.
``CoinMapper`` turns a pulse count into base credit units using the config map.

Backends:
- ``MockCoinAcceptor``   — software only (dev/test; CLI drives it).
- ``SerialCoinAcceptor`` — reads "C:<n>" lines from a USB-serial bridge (an
  Arduino reading a DG600F in pulse mode). Works on a laptop or a Pi.
- ``GPIOCoinAcceptor``   — direct GPIO pulse counting on a Pi (future).
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Callable

log = logging.getLogger("arcadia.coin")


class CoinMapper:
    """Maps acceptor pulse counts to base credit units."""

    def __init__(self, coin_map: dict[int, int]):
        self.coin_map = dict(coin_map)

    def units_for(self, pulses: int) -> int | None:
        return self.coin_map.get(int(pulses))


class CoinAcceptor:
    """Base class. Subclasses call ``self._emit(pulses)`` when a coin lands."""

    def __init__(self) -> None:
        self._callback: Callable[[int], None] | None = None

    def start(self, callback: Callable[[int], None]) -> None:
        self._callback = callback

    def stop(self) -> None:
        self._callback = None

    def _emit(self, pulses: int) -> None:
        if self._callback is not None:
            self._callback(pulses)


class MockCoinAcceptor(CoinAcceptor):
    """Software acceptor; call ``insert(pulses)`` to simulate a coin."""

    def insert(self, pulses: int) -> None:
        self._emit(pulses)


def parse_coin_line(line: str) -> int | None:
    """Parse one serial line from the Arduino bridge.

    Returns the pulse count for a ``C:<n>`` line, else None (banners, blanks,
    malformed lines are ignored).
    """
    line = line.strip()
    if not line.upper().startswith("C:"):
        return None
    try:
        return int(line[2:].strip())
    except ValueError:
        return None


def _default_serial_opener(port: str, baud: int):
    try:
        import serial  # pyserial
    except ImportError as exc:  # pragma: no cover - depends on env
        raise RuntimeError(
            "pyserial is required for the serial coin backend: "
            "pip install -e '.[serial]'"
        ) from exc
    return serial.Serial(port, baud, timeout=0.2)


class SerialCoinAcceptor(CoinAcceptor):
    """Read coin events from a USB-serial bridge (Arduino + DG600F).

    ``opener(port, baud)`` returns a serial-like object with ``readline()`` and
    ``close()``; the default uses pyserial. The read loop runs on a background
    thread and reconnects if the device drops.
    """

    def __init__(self, port: str, baud: int = 115200, opener: Callable | None = None,
                 reconnect_delay: float = 2.0):
        super().__init__()
        self.port = port
        self.baud = baud
        self._opener = opener or _default_serial_opener
        self._reconnect_delay = reconnect_delay
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ser = None
        # Log each *change* once (missing -> connected -> dropped), not every
        # retry: an unplugged acceptor would otherwise warn every few seconds.
        self._last_problem: str | None = None

    def start(self, callback: Callable[[int], None]) -> None:
        self._callback = callback
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="coin-serial",
                                        daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._callback = None

    # -- internals --------------------------------------------------------
    def _problem(self, text: str) -> None:
        """Warn once per distinct problem; repeats while retrying are debug-only."""
        if text != self._last_problem:
            log.warning("%s — retrying quietly every %gs; a reconnect will be logged",
                        text, self._reconnect_delay)
            self._last_problem = text
        else:
            log.debug("%s (still)", text)

    def _open(self) -> bool:
        try:
            self._ser = self._opener(self.port, self.baud)
        except Exception as exc:  # noqa: BLE001 - surface (once) + retry
            self._problem(f"coin acceptor not available on {self.port}: {exc}")
            self._ser = None
            return False
        if self._last_problem is not None:
            log.info("coin acceptor connected: %s @ %s (was: %s)",
                     self.port, self.baud, self._last_problem)
        else:
            log.info("coin serial open: %s @ %s", self.port, self.baud)
        self._last_problem = None
        return True

    def _close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:  # noqa: BLE001
                pass
            self._ser = None

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._ser is None and not self._open():
                self._stop.wait(self._reconnect_delay)
                continue
            try:
                raw = self._ser.readline()
            except Exception as exc:  # noqa: BLE001 - device dropped
                self._problem(f"coin acceptor disconnected from {self.port}: {exc}")
                self._close()
                self._stop.wait(self._reconnect_delay)
                continue
            if not raw:
                self._stop.wait(0.01)  # timeout / no data
                continue
            text = raw.decode("ascii", "ignore") if isinstance(raw, bytes) else raw
            pulses = parse_coin_line(text)
            if pulses and pulses > 0:
                self._emit(pulses)


class GPIOCoinAcceptor(CoinAcceptor):
    """Placeholder for the Phase 4 GPIO pulse-counting implementation."""

    def __init__(self, pin: int) -> None:
        super().__init__()
        self.pin = pin

    def start(self, callback: Callable[[int], None]) -> None:  # pragma: no cover
        raise NotImplementedError(
            "GPIO coin acceptor is implemented in Phase 4; use the mock for now"
        )


def is_raspberry_pi() -> bool:
    try:
        with open("/proc/device-tree/model", "r") as fh:
            return "raspberry pi" in fh.read().lower()
    except OSError:
        return False


def make_coin_acceptor(force_mock: bool | None = None) -> CoinAcceptor:
    """Pick a real or mock acceptor based on platform / env / override."""
    if force_mock is None:
        force_mock = os.environ.get("ARCADIA_MOCK_HW") == "1" or not is_raspberry_pi()
    if force_mock:
        return MockCoinAcceptor()
    return GPIOCoinAcceptor(pin=int(os.environ.get("ARCADIA_COIN_PIN", "17")))


def build_acceptor(backend: str, serial_port: str = "/dev/ttyACM0",
                   serial_baud: int = 115200, gpio_pin: int = 17) -> CoinAcceptor:
    """Construct a coin acceptor for the configured backend."""
    backend = (backend or "mock").lower()
    if backend == "serial":
        return SerialCoinAcceptor(serial_port, serial_baud)
    if backend == "gpio":
        return GPIOCoinAcceptor(gpio_pin)
    return MockCoinAcceptor()
