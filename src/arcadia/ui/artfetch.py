"""Artwork fetch engine — shared by the CLI scripts and the in-UI fetch screen.

Pure network + filesystem (no pygame), so it can run on a background thread while
the UI keeps rendering. One console per run (keeps GitHub's unauth API to a single
listing call), reporting progress through a thread-safe ``ArtFetchJob``.
"""

from __future__ import annotations

import json
import queue
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .art import (
    CONSOLE_ART, LIBRETRO_SYSTEMS, boxart_url, is_public_domain,
    normalize_title, region_score,
)

UA = "ArcadiaArcade/1.0 (artwork fetcher; non-commercial cabinet project)"
TIMEOUT = 30
_COMMONS_API = "https://commons.wikimedia.org/w/api.php"

# ROM extensions worth trying to fetch art for (mirrors content_scan).
FETCH_ROM_EXT = {
    ".nes", ".fds", ".smc", ".sfc", ".n64", ".z64", ".v64",
    ".md", ".gen", ".smd", ".bin", ".a26", ".iso", ".cue", ".chd", ".pbp",
    ".zip", ".7z",
}


# --- low-level network (shared with scripts) --------------------------------
def http_get(url: str, timeout: int = TIMEOUT) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def download(url: str, dest: Path) -> bool:
    """Download ``url`` to ``dest``. Returns False on 404/any error."""
    try:
        data = http_get(url)
    except Exception:  # noqa: BLE001  (404s and network errors alike -> no art)
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return True


def _github_tree(repo: str, ref: str) -> list[dict]:
    url = f"https://api.github.com/repos/libretro-thumbnails/{repo}/git/trees/{ref}"
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.load(resp).get("tree", [])


def boxart_index(console: str) -> dict[str, str] | None:
    """normalized title -> best Named_Boxarts filename, or None if unavailable.

    Two-step non-recursive listing (the recursive tree endpoint 500s on the big
    repos). This is the single GitHub call per console-fetch.
    """
    system = LIBRETRO_SYSTEMS.get(console)
    if not system:
        return None
    repo = system.replace(" ", "_")
    try:
        root = _github_tree(repo, "master")
        sha = next((n["sha"] for n in root if n.get("path") == "Named_Boxarts"), "")
        if not sha:
            return None
        entries = _github_tree(repo, sha)
    except Exception:  # noqa: BLE001
        return None
    index: dict[str, str] = {}
    for node in entries:
        filename = node.get("path", "")
        if not filename.endswith(".png"):
            continue
        key = normalize_title(filename)
        if not key:
            continue
        if key not in index or region_score(filename) > region_score(index[key]):
            index[key] = filename
    return index or None


def commons_imageinfo(file_title: str, width: int = 512) -> dict | None:
    params = {
        "action": "query", "format": "json", "prop": "imageinfo",
        "iiprop": "url|extmetadata", "iiurlwidth": str(width),
        "titles": f"File:{file_title}",
    }
    url = f"{_COMMONS_API}?{urllib.parse.urlencode(params)}"
    try:
        data = json.loads(http_get(url).decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None
    for page in data.get("query", {}).get("pages", {}).values():
        info = page.get("imageinfo")
        if info:
            return info[0]
    return None


def fetch_public_domain_logo(candidates: list[str], dest: Path) -> str:
    """Download the first candidate whose license is public domain. -> license str."""
    for title in candidates:
        info = commons_imageinfo(title)
        if not info:
            continue
        meta = info.get("extmetadata", {})
        short = meta.get("LicenseShortName", {}).get("value", "")
        full = meta.get("License", {}).get("value", "")
        if not is_public_domain(short, full):
            continue
        thumb = info.get("thumburl")
        if thumb and download(thumb, dest):
            return short or full or "public domain"
    return ""


def cover_url(console: str, stem: str, index: dict[str, str] | None) -> str | None:
    """Pick the libretro cover URL for a ROM stem (fuzzy via index, else exact)."""
    if index is not None:
        match = index.get(normalize_title(stem))
        return boxart_url(console, match[:-4]) if match else None
    return boxart_url(console, stem)


# --- progress + job ----------------------------------------------------------
@dataclass
class FetchEvent:
    type: str                 # "progress" | "file" | "done" | "error"
    kind: str = ""            # "cover" | "logo"
    console: str = ""
    item_id: str = ""
    path: str = ""
    title: str = ""
    done: int = 0
    total: int = 0
    downloaded: int = 0
    missed: int = 0
    message: str = ""


class ArtFetchJob:
    """A single background fetch (one console). Poll ``poll()`` from the UI."""

    def __init__(self) -> None:
        self._q: "queue.Queue[FetchEvent]" = queue.Queue()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.console = ""
        self.kind = ""

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()

    def emit(self, event: FetchEvent) -> None:
        self._q.put(event)

    def poll(self) -> list[FetchEvent]:
        out: list[FetchEvent] = []
        while True:
            try:
                out.append(self._q.get_nowait())
            except queue.Empty:
                break
        return out

    def start(self, target, *args) -> bool:
        if self.running:
            return False
        self._cancel.clear()
        self._thread = threading.Thread(
            target=self._run, args=(target, args), daemon=True)
        self._thread.start()
        return True

    def _run(self, target, args) -> None:
        try:
            target(self, *args)
        except Exception as exc:  # noqa: BLE001
            self.emit(FetchEvent(type="error", kind=self.kind,
                                 console=self.console, message=str(exc)))


# --- workers (run on the job thread) ----------------------------------------
def run_logo_fetch(job: ArtFetchJob, cfg, console: str) -> None:
    """Fetch a public-domain console logo. Keeps the existing file on failure
    (badges are produced by scripts/fetch_console_art.py — no pygame on a thread).
    """
    job.console, job.kind = console, "logo"
    out = cfg.assets_dir / "consoles"
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{console}.png"
    job.emit(FetchEvent(type="progress", kind="logo", console=console, total=1,
                        message="looking for a public-domain logo…"))
    spec = CONSOLE_ART.get(console, {})
    lic = fetch_public_domain_logo(spec.get("wikimedia", []), dest) if spec else ""
    if lic:
        job.emit(FetchEvent(type="file", kind="logo", console=console,
                            path=str(dest), done=1, total=1, downloaded=1,
                            message=f"logo updated ({lic})"))
        job.emit(FetchEvent(type="done", kind="logo", console=console, done=1,
                            total=1, downloaded=1, message="logo updated"))
    else:
        job.emit(FetchEvent(type="done", kind="logo", console=console, total=1,
                            message="no public-domain logo; kept current "
                                    "(run fetch_console_art.py for a badge)"))


def run_cover_fetch(job: ArtFetchJob, cfg, console: str, limit: int = 0,
                    force: bool = False) -> None:
    """Fetch box art for one console's ROMs, emitting a file event per cover."""
    from .content_scan import _find_boxart

    job.console, job.kind = console, "cover"
    console_dir = cfg.roms_dir / console
    if not console_dir.is_dir():
        job.emit(FetchEvent(type="done", kind="cover", console=console,
                            message=f"no folder Roms/{console}"))
        return
    roms = [f for f in sorted(console_dir.iterdir())
            if f.is_file() and f.suffix.lower() in FETCH_ROM_EXT]
    total = len(roms)
    job.emit(FetchEvent(type="progress", kind="cover", console=console,
                        total=total, message="listing thumbnails…"))
    index = boxart_index(console)
    downloaded = missed = 0
    for i, f in enumerate(roms, 1):
        if job.cancelled():
            job.emit(FetchEvent(type="done", kind="cover", console=console,
                                done=i - 1, total=total, downloaded=downloaded,
                                missed=missed, message="cancelled"))
            return
        if limit and downloaded >= limit:
            break
        if not force and _find_boxart(console_dir, f.stem):
            continue
        url = cover_url(console, f.stem, index)
        dest = console_dir / "boxart" / f"{f.stem}.png"
        if url and download(url, dest):
            downloaded += 1
            job.emit(FetchEvent(type="file", kind="cover", console=console,
                                item_id=f"rom:{console}:{f.stem}", path=str(dest),
                                title=f.stem, done=i, total=total,
                                downloaded=downloaded, missed=missed))
        else:
            missed += 1
            job.emit(FetchEvent(type="progress", kind="cover", console=console,
                                title=f.stem, done=i, total=total,
                                downloaded=downloaded, missed=missed))
    job.emit(FetchEvent(type="done", kind="cover", console=console, done=total,
                        total=total, downloaded=downloaded, missed=missed,
                        message=f"done — {downloaded} covers, {missed} missed"))
