"""CPU / GPU / SSD temperatures for the on-screen readout.

Read in a background thread (``TempMonitor``) every few seconds so the 60 fps menu
never waits on a sensor. Sources, all optional — a sensor that isn't there is
simply not shown (logged once):

  * CPU — the CPU package sensor via Linux hwmon: ``coretemp`` "Package id 0"
    (Intel) or ``k10temp`` Tctl/Tdie (AMD); falls back to the hottest core.
  * GPU — NVIDIA through ``nvidia-smi`` (skipped while the card is runtime-
    suspended, so reading it never wakes a sleeping laptop GPU); AMD through the
    ``amdgpu`` hwmon "edge" sensor. Intel integrated graphics have no sensor.
  * SSD — NVMe drives (hwmon ``nvme`` "Composite") and SATA drives with the
    ``drivetemp`` module. With several drives the hottest one is shown.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("arcadia.temps")

HWMON = Path("/sys/class/hwmon")

# (warm, hot) in °C — readings at/above these turn yellow / red on screen.
DEFAULT_LIMITS = {"cpu": (75.0, 85.0), "gpu": (75.0, 83.0), "ssd": (65.0, 75.0)}
ORDER = ("cpu", "gpu", "ssd")
LABELS = {"cpu": "CPU", "gpu": "GPU", "ssd": "SSD"}


@dataclass
class Reading:
    key: str                 # cpu | gpu | ssd
    celsius: float
    source: str = ""         # e.g. "coretemp", "nvidia-smi", "nvme x2"

    def level(self, limits=DEFAULT_LIMITS) -> str:
        warm, hot = limits.get(self.key, (999.0, 999.0))
        if self.celsius >= hot:
            return "hot"
        if self.celsius >= warm:
            return "warm"
        return "ok"


def to_units(celsius: float, units: str) -> int:
    return round(celsius * 9 / 5 + 32) if units.upper() == "F" else round(celsius)


def format_reading(r: Reading, units: str) -> str:
    return f"{LABELS[r.key]} {to_units(r.celsius, units)}°{units.upper()}"


# -- hwmon ------------------------------------------------------------------------
def _read_c(path: Path) -> float | None:
    try:
        return int(path.read_text().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def _hwmon_sensors(root: Path = HWMON) -> list[tuple[str, Path, str, float]]:
    """(chip name, chip dir, label, °C) for every temp*_input."""
    out = []
    try:
        chips = sorted(root.iterdir())
    except OSError:
        return out
    for chip in chips:
        try:
            name = (chip / "name").read_text().strip()
        except OSError:
            continue
        for inp in sorted(chip.glob("temp*_input")):
            c = _read_c(inp)
            if c is None:
                continue
            lab = inp.with_name(inp.name.replace("_input", "_label"))
            try:
                label = lab.read_text().strip()
            except OSError:
                label = inp.name.replace("_input", "")
            out.append((name, chip, label, c))
    return out


def read_cpu(sensors) -> Reading | None:
    for chip, _d, label, c in sensors:
        if chip == "coretemp" and label.lower().startswith("package"):
            return Reading("cpu", c, "coretemp")
    for chip, _d, label, c in sensors:
        if chip == "k10temp" and label.lower() in ("tctl", "tdie"):
            return Reading("cpu", c, "k10temp")
    cores = [c for chip, _d, _l, c in sensors if chip in ("coretemp", "k10temp", "zenpower")]
    return Reading("cpu", max(cores), "cpu cores") if cores else None


def read_ssd(sensors) -> Reading | None:
    temps = [c for chip, _d, label, c in sensors
             if (chip == "nvme" and label.lower() in ("composite", "temp1"))
             or chip == "drivetemp"]
    if not temps:
        return None
    return Reading("ssd", max(temps), f"{len(temps)} drive{'s' if len(temps) > 1 else ''}")


def read_amd_gpu(sensors) -> Reading | None:
    for chip, _d, label, c in sensors:
        if chip == "amdgpu" and label.lower() in ("edge", "temp1"):
            return Reading("gpu", c, "amdgpu")
    return None


# -- NVIDIA ---------------------------------------------------------------------------
def nvidia_suspended(pci_root: Path = Path("/sys/bus/pci/devices")) -> bool:
    """True when every NVIDIA GPU is runtime-suspended (querying would wake it)."""
    found = False
    try:
        devs = list(pci_root.iterdir())
    except OSError:
        return False
    for dev in devs:
        try:
            if (dev / "vendor").read_text().strip() != "0x10de":
                continue
            if not (dev / "class").read_text().strip().startswith("0x03"):
                continue          # display controllers only (not its audio device)
        except OSError:
            continue
        found = True
        try:
            if (dev / "power" / "runtime_status").read_text().strip() != "suspended":
                return False
        except OSError:
            return False
    return found


def read_nvidia(run=subprocess.run, smi: str | None = None) -> Reading | None:
    smi = smi or shutil.which("nvidia-smi")
    if not smi:
        return None
    try:
        out = run([smi, "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                  capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    temps = []
    for line in out.stdout.splitlines():
        try:
            temps.append(float(line.strip()))
        except ValueError:
            continue
    return Reading("gpu", max(temps), "nvidia-smi") if temps else None


def read_all(hwmon_root: Path = HWMON, nvidia=read_nvidia,
             suspended=nvidia_suspended) -> dict[str, Reading]:
    sensors = _hwmon_sensors(hwmon_root)
    found = {}
    for r in (read_cpu(sensors), read_amd_gpu(sensors), read_ssd(sensors)):
        if r is not None:
            found[r.key] = r
    if "gpu" not in found and not suspended():
        g = nvidia()
        if g is not None:
            found["gpu"] = g
    return found


# -- background monitor -----------------------------------------------------------------
class TempMonitor:
    """Polls :func:`read_all` on a daemon thread; ``latest()`` never blocks."""

    def __init__(self, interval: float = 5.0, reader=read_all) -> None:
        self.interval = interval
        self._reader = reader
        self._lock = threading.Lock()
        self._latest: dict[str, Reading] = {}
        self._stop = threading.Event()
        self._paused = threading.Event()      # set while a game runs
        self._thread: threading.Thread | None = None
        self._seen: set[str] | None = None   # sensors found on the last poll

    def poll_once(self) -> dict[str, Reading]:
        try:
            got = self._reader()
        except Exception:  # noqa: BLE001 - a sensor must never break the UI
            log.exception("temperature read failed")
            got = {}
        with self._lock:
            self._latest = got
        self._log_changes(got)
        return got

    def _log_changes(self, got: dict[str, Reading]) -> None:
        keys = set(got)
        if self._seen is None:                       # first poll: what we have
            have = ", ".join(f"{LABELS[k]} ({got[k].source})" for k in ORDER if k in got)
            missing = [LABELS[k] for k in ORDER if k not in got]
            log.info("temperatures: %s%s", have or "no sensors found",
                     f"; not available: {', '.join(missing)}" if missing else "")
        else:
            for k in ORDER:
                if k in self._seen and k not in keys:
                    log.warning("temperature: %s sensor stopped reporting", LABELS[k])
                elif k in keys and k not in self._seen:
                    log.info("temperature: %s sensor available (%s)", LABELS[k], got[k].source)
        self._seen = keys

    def latest(self) -> dict[str, Reading]:
        with self._lock:
            return dict(self._latest)

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def start(self) -> "TempMonitor":
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="temps", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self._paused.is_set():
                self.poll_once()
            self._stop.wait(self.interval)
