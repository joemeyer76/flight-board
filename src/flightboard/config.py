"""Load config.toml into typed settings."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path


@dataclass(frozen=True)
class Location:
    lat: float
    lon: float


@dataclass(frozen=True)
class Filter:
    radius_mi: float = 5.0
    max_altitude_ft: int = 50_000
    min_altitude_ft: int = 100
    hold_s: float = 30  # a new nearest plane must stay nearest this long to take over


@dataclass(frozen=True)
class SourceConfig:
    kind: str = "api"  # "api" (adsb.lol) or "readsb" (local receiver, Stage 3)
    poll_s: float = 15
    readsb_path: Path = Path("/run/readsb/aircraft.json")
    # Outside any synced folder: OneDrive/iCloud lock SQLite files mid-sync.
    cache_path: Path = Path.home() / ".cache" / "flightboard" / "cache.sqlite"


@dataclass(frozen=True)
class DisplayConfig:
    panel: str = "waveshare_7in3e"
    backend: str = "png"
    png_path: Path = Path("out/frame.png")
    driver_dir: Path = Path("~/waveshare")  # folder holding the waveshare_epd package
    framebuffer: str = "/dev/fb0"         # backend "lcd": the HDMI screen
    style: str = "card"                   # "lcd" only: "card" or "led" (LED-matrix look)
    led_columns: int = 192                # LEDs across in the "led" style
    min_refresh_s: int = 60
    empty_after_s: int = 180       # sky empty this long → show the "today" summary
    summary_refresh_s: int = 900   # redraw the summary at most this often as counts change
    offline_after_s: int = 300     # data source failing this long → show the offline card
    # Empty-sky screens, in order: summary | weather | skymap | sun | clock | markets. With
    # more than one they rotate every rotate_s if rotate is on (swipe works either way).
    screens: tuple[str, ...] = ("summary",)
    rotate: bool = True
    rotate_s: int = 30
    radar_layout: str = "full"
    quiet_screen: str = ""         # "clock" shows a clock in quiet hours; "" leaves it still
    plane_style: str = "color"     # LCD plane pictures: "color" or "blueprint"
    touch: bool = True             # read swipes from a touchscreen if one is plugged in
    brightness: int = 100
    metric: bool = False
    hour24: bool = False
    mirror_png: bool = False
    history: int = 10              # swipe up/down browses this many recent planes


@dataclass(frozen=True)
class QuietHours:
    start: time = time(23, 0)
    end: time = time(6, 0)

    def contains(self, t: time) -> bool:
        if self.start <= self.end:
            return self.start <= t < self.end
        return t >= self.start or t < self.end  # wraps midnight


@dataclass(frozen=True)
class Config:
    location: Location
    filter: Filter = field(default_factory=Filter)
    source: SourceConfig = field(default_factory=SourceConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    quiet_hours: QuietHours = field(default_factory=QuietHours)
    appearance: dict = field(default_factory=dict)   # see theme.py: theme, mode, font, ...
    photos: dict = field(default_factory=dict)
    markets: tuple = ()   # watchlist symbols for the Markets screen, e.g. ("AAPL", "BTC")


def _parse_time(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def load(path: Path) -> Config:
    data = tomllib.loads(path.read_text())
    loc = data["location"]
    disp = data.get("display", {})
    qh = data.get("quiet_hours", {})
    src = data.get("source", {})
    return Config(
        photos=dict(data.get("photos", {})),
        appearance=dict(data.get("appearance", {})),
        markets=tuple(data.get("markets", {}).get("symbols", ())),
        location=Location(float(loc["lat"]), float(loc["lon"])),
        filter=Filter(**data.get("filter", {})),
        source=SourceConfig(
            kind=src.get("kind", SourceConfig.kind),
            poll_s=float(src.get("poll_s", SourceConfig.poll_s)),
            readsb_path=Path(src.get("readsb_path", SourceConfig.readsb_path)),
            cache_path=Path(src.get("cache_path", SourceConfig.cache_path)).expanduser(),
        ),
        display=DisplayConfig(
            panel=disp.get("panel", DisplayConfig.panel),
            backend=disp.get("backend", DisplayConfig.backend),
            png_path=Path(disp.get("png_path", DisplayConfig.png_path)),
            driver_dir=Path(disp.get("driver_dir", str(DisplayConfig.driver_dir))),
            framebuffer=str(disp.get("framebuffer", DisplayConfig.framebuffer)),
            style=str(disp.get("style", DisplayConfig.style)),
            led_columns=int(disp.get("led_columns", DisplayConfig.led_columns)),
            min_refresh_s=int(disp.get("min_refresh_s", DisplayConfig.min_refresh_s)),
            empty_after_s=int(disp.get("empty_after_s", DisplayConfig.empty_after_s)),
            summary_refresh_s=int(disp.get("summary_refresh_s",
                                           DisplayConfig.summary_refresh_s)),
            offline_after_s=int(disp.get("offline_after_s", DisplayConfig.offline_after_s)),
            screens=tuple(disp.get("screens", DisplayConfig.screens)) or ("summary",),
            radar_layout=disp.get("radar_layout", DisplayConfig.radar_layout),
            rotate_s=int(disp.get("rotate_s", DisplayConfig.rotate_s)),
            rotate=bool(disp.get("rotate", DisplayConfig.rotate)),
            quiet_screen=str(disp.get("quiet_screen", DisplayConfig.quiet_screen)),
            plane_style=str(disp.get("plane_style", DisplayConfig.plane_style)),
            touch=bool(disp.get("touch", DisplayConfig.touch)),
            brightness=max(20,min(100,int(disp.get("brightness",100)))),
            metric=bool(disp.get("metric",False)),
            hour24=bool(disp.get("hour24",False)),
            mirror_png=bool(disp.get("mirror_png", False)),
            history=max(1, int(disp.get("history", DisplayConfig.history))),
        ),
        quiet_hours=QuietHours(
            start=_parse_time(qh.get("start", "23:00")),
            end=_parse_time(qh.get("end", "06:00")),
        ),
    )
