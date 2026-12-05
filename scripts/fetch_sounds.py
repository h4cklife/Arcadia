#!/usr/bin/env python3
"""Install the optional free menu-sound packs into Sounds/ (F4 -> Sounds).

Both packs are CC0 (public domain: free to use, change and share), downloaded
from OpenGameArt.org and checked against a SHA-256 before anything is written:

  kenney-interface  "Interface Sounds" by Kenney (www.kenney.nl) — 100 clean
                    clicks, ticks, confirmations and errors (.ogg).
  retro-512         "The Essential Retro Video Game Sound Effects Collection"
                    by Juhani Junkala — the menu, coin, bleep, power-up, error
                    and laser sounds of its 512 8-bit effects (.wav).

Each pack gets a pack.toml (which file plays for which menu action) and its
license text. Arcadia's own built-in packs need no download. Idempotent: packs
already installed are left alone.

    scripts/fetch_sounds.py [--only kenney-interface|retro-512] [--dest Sounds]
"""
from __future__ import annotations

import argparse
import sys
import zipfile
import io
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_pc_games import Result, VerifyError, _write, fetch, sha256  # noqa: E402

OGA = "https://opengameart.org/sites/default/files/"

PACKS: dict[str, dict] = {
    "kenney-interface": {
        "name": "Kenney Interface",
        "url": OGA + "kenney_interfaceSounds.zip",
        "sha256": "f2193d072726d6758a5f7871b2dcc54dcce0d5c35c6f0a62f92549b327c81232",
        "folders": ("Audio",),
        "license": "License.txt",
        "credit": "Interface Sounds by Kenney (www.kenney.nl) — CC0 1.0, "
                  "https://opengameart.org/content/interface-sounds",
        "events": {
            "up": "select_001.ogg", "down": "select_002.ogg",
            "left": "minimize_007.ogg", "right": "maximize_007.ogg",
            "select": "confirmation_001.ogg", "back": "back_002.ogg",
            "launch": "confirmation_002.ogg", "favorite": "glass_002.ogg",
            "coin": "glass_001.ogg", "denied": "error_007.ogg", "type": "click_001.ogg",
        },
    },
    "retro-512": {
        "name": "Retro 512",
        "url": OGA + ("The%20Essential%20Retro%20Video%20Game%20Sound%20Effects"
                      "%20Collection%20%5B512%20sounds%5D.zip"),
        "sha256": "6d4519229c6e2c9e09502cd4967940052f68664140549a467615b56bdfd1d031",
        "folders": ("Menu Sounds", "Coins", "Simple Bleeps", "Buttons", "Positive Sounds",
                    "Negative Sounds", "Neutral Sounds", "Pause Sounds", "Fanfares",
                    "High Pitched Sounds", "Interactions", "Portals and Transitions",
                    "Lasers"),
        "license": "INFO.txt",
        "credit": "The Essential Retro Video Game Sound Effects Collection by Juhani "
                  "Junkala — CC0 1.0, "
                  "https://opengameart.org/content/512-sound-effects-8-bit-style",
        "events": {
            "up": "sfx_menu_move1.wav", "down": "sfx_menu_move4.wav",
            "left": "sfx_menu_move3.wav", "right": "sfx_menu_move5.wav",
            "select": "sfx_menu_select1.wav", "back": "sfx_sounds_pause1_out.wav",
            "launch": "sfx_sounds_powerup11.wav", "favorite": "sfx_sounds_high2.wav",
            "coin": "sfx_coin_single1.wav", "denied": "sfx_sounds_error2.wav",
            "type": "sfx_sounds_Blip4.wav",
        },
    },
}
AUDIO = (".wav", ".ogg")


def pack_toml(name: str, events: dict[str, str]) -> str:
    lines = [f'name = "{name}"', "", "[events]"]
    lines += [f'{ev} = "{fn}"' for ev, fn in events.items()]
    return "\n".join(lines) + "\n"


def extract(data: bytes, spec: dict) -> tuple[dict[str, bytes], bytes]:
    """The pack's sound files (flattened to their file names) and license text.
    Only plain file names are written, so nothing can escape the pack folder."""
    files: dict[str, bytes] = {}
    license_text = b""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = PurePosixPath(info.filename).parts
            base = parts[-1]
            if base == spec["license"] and not license_text:
                license_text = zf.read(info)
                continue
            if (base.lower().endswith(AUDIO) and "loop" not in base.lower()
                    and any(f in parts[:-1] for f in spec["folders"])
                    and "/" not in base and not base.startswith(".")):
                files.setdefault(base, zf.read(info))
    missing = [fn for fn in spec["events"].values() if fn not in files]
    if missing:
        raise VerifyError(f"pack is missing {', '.join(missing)}")
    return files, license_text


def install_pack(key: str, dest: Path, get=fetch) -> Result:
    spec = PACKS[key]
    folder = dest / key
    if (folder / "pack.toml").is_file():
        return Result(spec["name"], "exists")
    try:
        data = get(spec["url"])
        if sha256(data) != spec["sha256"]:
            raise VerifyError("download does not match the expected SHA-256")
        files, license_text = extract(data, spec)
    except Exception as exc:  # noqa: BLE001 - report and carry on
        return Result(spec["name"], "FAILED", str(exc))
    for name, blob in files.items():
        _write(folder / name, blob)
    _write(folder / "LICENSE.txt",
           (spec["credit"] + "\n\n").encode() + license_text)
    _write(folder / "pack.toml", pack_toml(spec["name"], spec["events"]).encode())
    return Result(spec["name"], "installed", f"{len(files)} sounds")


def default_dest() -> Path:
    return Path(__file__).resolve().parent.parent / "Sounds"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Install the free CC0 menu-sound packs.")
    ap.add_argument("--only", choices=sorted(PACKS))
    ap.add_argument("--dest", type=Path, default=default_dest())
    a = ap.parse_args(argv)
    failed = 0
    for key in ([a.only] if a.only else PACKS):
        r = install_pack(key, a.dest)
        print(f"  {r.name:20} {r.status}{' — ' + r.detail if r.detail else ''}")
        failed += r.status == "FAILED"
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
