"""Configuration loading and credit presentation helpers."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


def find_root(start: Path | None = None) -> Path:
    """Locate the project root (the dir containing config/arcadia.toml)."""
    env = os.environ.get("ARCADIA_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    here = (start or Path(__file__)).resolve()
    for parent in [here, *here.parents]:
        if (parent / "config" / "arcadia.toml").is_file():
            return parent
    # Fall back to CWD so tests/dev can still run with an explicit config.
    return Path.cwd()


@dataclass
class CreditFmt:
    presentation: str = "currency"
    cents_per_unit: int = 1
    currency_symbol: str = "$"

    def format(self, base_units: int) -> str:
        if self.presentation == "currency":
            cents = base_units * self.cents_per_unit
            return f"{self.currency_symbol}{cents / 100:,.2f}"
        return f"{base_units:,} CR"


@dataclass
class Config:
    root: Path
    title: str = "ARCADIA"
    credits: CreditFmt = field(default_factory=CreditFmt)
    coin_map: dict[int, int] = field(default_factory=dict)  # pulses -> base units
    test_coin_pulses: int = 25  # pulses the UI "C" dev key inserts
    fullscreen_mode: str = "borderless"  # borderless | exclusive | windowed
    window_size: tuple[int, int] = (1280, 720)  # used in windowed mode
    display_index: int = 0  # which monitor to use (multi-head desktops)
    boot_style: str = "hacker"  # boot animation (see ui/bootscreen.py), random, off
    boot_loop: bool = True      # replay the boot animation until a button is pressed
    vpinball_renderer: str = "bgfx"  # Visual Pinball build: bgfx | gl
    idle_boot_minutes: int = 3  # menu idle this long -> back to the boot screen (0 = off)
    temps_position: str = "auto"  # CPU/GPU/SSD readout: auto|top|credits|footer|off
    temps_units: str = "F"        # F | C
    scoreboard: str = "tab"       # Scoreboard: tab | band | both | off
    scoreboard_entries: int = 5   # top N per game (3-5)
    scoreboard_speed: str = "normal"   # slow | normal | fast
    scoreboard_order: str = "recent"   # recent | az | score
    scoreboard_attract: bool = True    # alternate with the boot animation when idle
    scoreboard_details: int = 3        # top N in the game-details panel (3 | 5 | 0 = off)
    attract_boot_seconds: int = 60     # ... this long for the animation
    attract_scores_seconds: int = 45   # ... and this long for the scoreboard
    attract_demos: bool = True         # play configured games' own demos when idle
    attract_demos_path: Path = field(default_factory=Path)  # config/attract_demos.toml
    sounds: bool = True                # menu sounds on/off
    sound_volume: int = 60             # 0-100
    sound_pack: str = "classic"        # common/sounds.py BUILTIN key or a Sounds/ folder
    sound_scroll: str = "soft"         # while holding Up/Down: soft | full | off
    sound_overrides: dict[str, str] = field(default_factory=dict)  # action -> "pack:sound" | "off"
    theme: str = "classic"      # interface colour theme (ui/themes.py or themes.toml)
    # How theme and boot animation are linked: off | theme_follows_boot |
    # boot_follows_theme. (Replaces the older boolean boot_match_theme.)
    theme_link: str = "off"
    config_path: Path = field(default_factory=Path)  # the arcadia.toml loaded
    roms_dir: Path = field(default_factory=Path)
    games_dir: Path = field(default_factory=Path)
    sounds_dir: Path = field(default_factory=Path)
    assets_dir: Path = field(default_factory=Path)
    weblinks_path: Path = field(default_factory=Path)
    emulators_path: Path = field(default_factory=Path)
    overrides_path: Path = field(default_factory=Path)
    deck_path: Path = field(default_factory=Path)
    default_policy: str = "per_play"
    default_cost: int = 25
    socket_path: str = "/tmp/arcadia-creditd.sock"
    ledger_db: Path = field(default_factory=Path)
    browser_cmd: str = ""
    coin_backend: str = "mock"
    serial_port: str = "/dev/ttyACM0"
    serial_baud: int = 115200
    coin_gpio_pin: int = 17

    def resolve(self, p: str | Path) -> Path:
        """Resolve a possibly-relative path against the project root."""
        p = Path(p)
        return p if p.is_absolute() else (self.root / p)


def load(path: str | Path | None = None, root: Path | None = None) -> Config:
    """Load configuration from config/arcadia.toml under the project root."""
    root = root or find_root()
    cfg_path = Path(path) if path else root / "config" / "arcadia.toml"
    with open(cfg_path, "rb") as fh:
        raw = tomllib.load(fh)

    general = raw.get("general", {})
    credits = raw.get("credits", {})
    coins = raw.get("coins", {})
    paths = raw.get("paths", {})
    play = raw.get("play", {})
    cd = raw.get("creditd", {})
    web = raw.get("web", {})
    coin = raw.get("coin_acceptor", {})
    ui = raw.get("ui", {})

    cfg = Config(
        root=root,
        title=general.get("title", "ARCADIA"),
        credits=CreditFmt(
            presentation=credits.get("presentation", "currency"),
            cents_per_unit=int(credits.get("cents_per_unit", 1)),
            currency_symbol=credits.get("currency_symbol", "$"),
        ),
        coin_map={int(k): int(v) for k, v in coins.items()},
        default_policy=play.get("default_policy", "per_play"),
        # (test_coin_pulses defaulted below, once coin_map is known)
        default_cost=int(play.get("default_cost", 25)),
        socket_path=cd.get("socket", "/tmp/arcadia-creditd.sock"),
        browser_cmd=web.get("browser_cmd", ""),
        coin_backend=coin.get("backend", "mock"),
        serial_port=coin.get("serial_port", "/dev/ttyACM0"),
        serial_baud=int(coin.get("serial_baud", 115200)),
        coin_gpio_pin=int(coin.get("gpio_pin", 17)),
    )
    cfg.roms_dir = cfg.resolve(paths.get("roms", "Roms"))
    cfg.games_dir = cfg.resolve(paths.get("games", "Games"))
    cfg.sounds_dir = cfg.resolve(paths.get("sounds", "Sounds"))
    cfg.assets_dir = cfg.resolve(paths.get("assets", "assets"))
    cfg.weblinks_path = cfg.resolve(paths.get("weblinks", "config/weblinks.toml"))
    cfg.emulators_path = cfg.resolve(paths.get("emulators", "config/emulators.toml"))
    cfg.overrides_path = cfg.resolve(paths.get("overrides", "config/overrides.toml"))
    cfg.deck_path = cfg.resolve(paths.get("deck", "config/deck.toml"))
    cfg.ledger_db = cfg.resolve(cd.get("ledger_db", "arcadia-ledger.sqlite3"))
    # The dev "C" key inserts a test coin. Use the configured value if given;
    # otherwise default to a pulse count that actually exists in the coin map
    # (prefer a quarter == 25 pulses) so it never lands on an unmapped value.
    if "test_coin_pulses" in general:
        cfg.test_coin_pulses = int(general["test_coin_pulses"])
    elif cfg.coin_map:
        cfg.test_coin_pulses = 25 if 25 in cfg.coin_map else max(cfg.coin_map)
    # Window presentation ([ui] block).
    mode = str(ui.get("fullscreen_mode", "borderless")).lower()
    cfg.fullscreen_mode = mode if mode in ("borderless", "exclusive", "windowed") \
        else "borderless"
    size = ui.get("window_size")
    if isinstance(size, (list, tuple)) and len(size) == 2:
        cfg.window_size = (int(size[0]), int(size[1]))
    cfg.display_index = max(0, int(ui.get("display_index", 0)))
    style = str(ui.get("boot_style", "hacker")).lower()
    cfg.boot_style = style if style in BOOT_CHOICES else "hacker"
    cfg.boot_loop = bool(ui.get("boot_loop", True))
    vr = str(ui.get("vpinball_renderer", "bgfx")).strip().lower()
    cfg.vpinball_renderer = vr if vr in ("bgfx", "gl") else "bgfx"
    try:
        cfg.idle_boot_minutes = max(0, int(ui.get("idle_boot_minutes", 3)))
    except (TypeError, ValueError):
        cfg.idle_boot_minutes = 3
    pos = str(ui.get("temps_position", "auto")).strip().lower()
    cfg.temps_position = pos if pos in ("auto", "top", "credits", "footer", "off") else "auto"
    units = str(ui.get("temps_units", "F")).strip().upper()
    cfg.temps_units = units if units in ("F", "C") else "F"
    sb = str(ui.get("scoreboard", "tab")).strip().lower()
    cfg.scoreboard = sb if sb in ("tab", "band", "both", "off") else "tab"
    try:
        cfg.scoreboard_entries = max(3, min(5, int(ui.get("scoreboard_entries", 5))))
    except (TypeError, ValueError):
        cfg.scoreboard_entries = 5
    sp = str(ui.get("scoreboard_speed", "normal")).strip().lower()
    cfg.scoreboard_speed = sp if sp in ("slow", "normal", "fast") else "normal"
    so = str(ui.get("scoreboard_order", "recent")).strip().lower()
    cfg.scoreboard_order = so if so in ("recent", "az", "score") else "recent"
    cfg.scoreboard_attract = bool(ui.get("scoreboard_attract", True))
    try:
        sd = int(ui.get("scoreboard_details", 3))
    except (TypeError, ValueError):
        sd = 3
    cfg.scoreboard_details = sd if sd in (0, 3, 5) else 3
    for key, default in (("attract_boot_seconds", 60), ("attract_scores_seconds", 45)):
        try:
            setattr(cfg, key, max(5, int(ui.get(key, default))))
        except (TypeError, ValueError):
            setattr(cfg, key, default)
    cfg.attract_demos = bool(ui.get("attract_demos", True))
    cfg.attract_demos_path = cfg.resolve("config/attract_demos.toml")
    cfg.sounds = bool(ui.get("sounds", True))
    try:
        cfg.sound_volume = max(0, min(100, int(ui.get("sound_volume", 60))))
    except (TypeError, ValueError):
        cfg.sound_volume = 60
    cfg.sound_pack = str(ui.get("sound_pack", "classic")).strip() or "classic"
    scroll = str(ui.get("sound_scroll", "soft")).strip().lower()
    cfg.sound_scroll = scroll if scroll in SOUND_SCROLL else "soft"
    cfg.sound_overrides = {ev: str(ui[f"sound_{ev}"]).strip() for ev in SOUND_EVENTS
                           if str(ui.get(f"sound_{ev}", "")).strip()}
    cfg.theme = str(ui.get("theme", "classic")).strip() or "classic"
    link = str(ui.get("theme_link", "")).strip().lower()
    if link not in THEME_LINKS:
        # Older configs: boot_match_theme = true meant "boot follows theme".
        link = "boot_follows_theme" if ui.get("boot_match_theme") else "off"
    cfg.theme_link = link
    cfg.config_path = cfg_path
    return cfg


THEME_LINKS = ("off", "theme_follows_boot", "boot_follows_theme")  # = ui/themes.LINKS
# = common/sounds.EVENTS / SCROLL_MODES (a test checks it)
SOUND_EVENTS = ("up", "down", "left", "right", "select", "back", "launch", "favorite",
                "coin", "denied", "type")
SOUND_SCROLL = ("soft", "full", "off")


# Kept in sync with ui/bootscreen.CHOICES (a test checks it); listed here so the
# config layer doesn't import the UI.
BOOT_CHOICES = ("hacker", "neon", "arcade", "mix", "vector", "bios", "hud", "loader",
                "matrix", "scope", "bbs", "terrain", "vhs", "cracktro", "random", "off")


def set_ui_value(path: str | Path, key: str, value) -> None:
    """Set ``key = value`` in the ``[ui]`` table of arcadia.toml (strings quoted,
    booleans as true/false, integers bare), editing just that line (comments and layout
    elsewhere are preserved). Adds the key at the end of [ui] if missing, or a
    [ui] table if there is none."""
    p = Path(path)
    lines = p.read_text().splitlines() if p.is_file() else []
    if isinstance(value, bool):
        new_line = f"{key} = {'true' if value else 'false'}"
    elif isinstance(value, int):
        new_line = f"{key} = {value}"
    else:
        new_line = f'{key} = "{value}"'
    in_ui, ui_end, done = False, None, False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_ui and ui_end is None:
                ui_end = i
            in_ui = stripped == "[ui]"
            continue
        if in_ui and stripped.split("=", 1)[0].strip() == key and "=" in stripped:
            comment = ""
            if "#" in line.split("=", 1)[1]:
                comment = "   #" + line.split("=", 1)[1].split("#", 1)[1]
            lines[i] = new_line + comment
            done = True
            break
    if not done:
        if in_ui and ui_end is None:
            ui_end = len(lines)
        if ui_end is not None:
            while ui_end > 0 and not lines[ui_end - 1].strip():
                ui_end -= 1
            lines.insert(ui_end, new_line)
        else:
            lines += ["", "[ui]", new_line]
    p.write_text("\n".join(lines) + "\n")
