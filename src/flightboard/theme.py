"""Appearance themes for the LCD: matched sets of colors, font and plane style.

A theme has a light and a dark variant. The [appearance] config picks the theme, the mode
(light / dark / auto, where auto follows sunrise and sunset), and optional overrides for
any single piece (colors, font, plane pictures). E-ink panels ignore all of this.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

RGB = tuple[int, int, int]
TEXT_SIZES = {"compact": 0.88, "standard": 1.0, "large": 1.12}
DEFAULT_UFO_ROUTE = "your mom's house"
UFO_ROUTE_LIMIT = 64


@dataclass(frozen=True)
class Look:
    bg: RGB            # card background
    fg: RGB            # main text
    muted: RGB         # secondary text, dotted route line
    accent_top: RGB    # the aircraft panel (gradient)
    accent_bot: RGB
    accent_fg: RGB     # text on the accent panel
    ink: RGB           # line-drawing planes
    header: RGB | None = None   # fixed header color; None = the airline's color
    font: str = "inter"         # key in FONTS
    planes: str = "color"       # color | line | blueprint
    dark: bool = False
    text_scale: float = 1.0
    ufo_route: str = DEFAULT_UFO_ROUTE


# name -> (label, light, dark)
THEMES: dict[str, tuple[str, Look, Look]] = {
    "classic": ("Classic",
                Look((255, 255, 255), (0, 0, 0), (70, 80, 96), (255, 220, 40), (255, 190, 0),
                     (16, 16, 16), (20, 40, 80)),
                Look((14, 18, 26), (236, 240, 246), (150, 160, 176), (255, 200, 30), (220, 150, 0),
                     (16, 16, 16), (220, 232, 248), dark=True)),
    "airport": ("Airport board",
                Look((236, 232, 222), (24, 24, 24), (110, 100, 80), (36, 36, 36), (20, 20, 20),
                     (255, 186, 40), (40, 40, 40), header=(24, 24, 24), font="mono", planes="line"),
                Look((8, 8, 8), (255, 186, 40), (170, 124, 30), (30, 30, 30), (16, 16, 16),
                     (255, 186, 40), (255, 186, 40), header=(24, 24, 24), font="mono",
                     planes="line", dark=True)),
    "midnight": ("Midnight",
                 Look((232, 238, 250), (12, 30, 70), (80, 96, 130), (60, 100, 190), (36, 70, 150),
                      (255, 255, 255), (12, 30, 70), header=(18, 40, 96)),
                 Look((8, 16, 40), (232, 238, 250), (130, 150, 190), (40, 70, 140), (24, 44, 96),
                      (255, 255, 255), (200, 220, 255), header=(18, 40, 96), dark=True)),
    "blueprint": ("Drafting table",
                  Look((240, 244, 250), (14, 44, 98), (90, 110, 140), (18, 62, 128), (12, 44, 98),
                       (230, 240, 255), (14, 44, 98), header=(12, 44, 98), font="condensed",
                       planes="line"),
                  Look((12, 40, 90), (226, 238, 255), (140, 170, 210), (24, 70, 140), (16, 52, 110),
                       (226, 238, 255), (226, 238, 255), header=(8, 30, 70), font="condensed",
                       planes="blueprint", dark=True)),
    "sunset": ("Sunset",
               Look((255, 246, 236), (60, 24, 30), (140, 96, 90), (250, 120, 80), (214, 70, 90),
                    (255, 255, 255), (90, 30, 40), header=(170, 50, 80)),
               Look((30, 16, 34), (255, 232, 220), (200, 150, 150), (230, 100, 80), (170, 50, 90),
                    (255, 255, 255), (255, 210, 190), header=(90, 30, 70), dark=True)),
    "contrast": ("High contrast",
                 Look((255, 255, 255), (0, 0, 0), (40, 40, 40), (255, 230, 0), (255, 230, 0),
                      (1, 1, 1), (0, 0, 0), header=(0, 0, 0)),
                 Look((0, 0, 0), (255, 255, 255), (220, 220, 220), (255, 230, 0), (255, 230, 0),
                      (1, 1, 1), (255, 255, 255), header=(0, 0, 0), dark=True)),
    "ground-control": ("Ground control",
                       Look((248, 247, 240), (25, 39, 38), (75, 96, 91), (32, 109, 96), (22, 82, 71),
                            (247, 255, 250), (23, 81, 72), header=(24, 86, 76), font="atkinson"),
                       Look((15, 27, 30), (232, 249, 243), (159, 183, 177), (41, 99, 88), (26, 65, 60),
                            (237, 255, 248), (167, 230, 210), header=(28, 79, 72),
                            font="atkinson", dark=True)),
    "flight-deck": ("Flight deck",
                    Look((233, 239, 246), (20, 37, 62), (72, 91, 114), (50, 95, 168), (32, 66, 130),
                         (255, 255, 255), (39, 75, 136), header=(27, 55, 102), font="plex-condensed"),
                    Look((22, 27, 36), (237, 244, 254), (160, 180, 206), (125, 181, 222), (92, 144, 193),
                         (12, 27, 46), (167, 211, 245), header=(37, 60, 89),
                         font="plex-condensed", dark=True)),
    "copperworks": ("Copperworks",
                    Look((249, 240, 222), (51, 36, 28), (105, 78, 59), (60, 111, 101), (41, 82, 75),
                         (255, 250, 233), (91, 55, 37), header=(91, 54, 36), font="plex-sans"),
                    Look((32, 28, 27), (252, 235, 211), (194, 166, 140), (204, 154, 94), (169, 112, 66),
                         (34, 22, 16), (235, 185, 126), header=(96, 59, 38), font="plex-sans", dark=True)),
}
MODES = ("light", "dark", "auto")
FONTS = {
    "inter": "Inter", "condensed": "Condensed (signage)", "mono": "Split-flap (mono)",
    "atkinson": "Atkinson Hyperlegible", "plex-condensed": "IBM Plex Sans Condensed",
    "plex-sans": "IBM Plex Sans", "source-sans": "Source Sans 3",
    "dm-sans": "DM Sans", "poppins": "Poppins",
}
PLANES = {"color": "Airline colors", "line": "Line drawing", "blueprint": "Blueprint"}


def hex_rgb(v: str | None) -> RGB | None:
    v = (v or "").strip().lstrip("#")
    if len(v) != 6:
        return None
    try:
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return None


def rgb_hex(c: RGB) -> str:
    return "#%02x%02x%02x" % c


def is_dark(mode: str, now: datetime | None = None, lat: float | None = None,
            lon: float | None = None) -> bool:
    if mode == "dark":
        return True
    if mode != "auto" or lat is None or lon is None:
        return False
    from . import astro

    now = (now or datetime.now()).astimezone()
    s = astro.sun(now.date(), lat, lon, now.tzinfo)
    if not (s.sunrise and s.sunset):
        return False
    return not (s.sunrise <= now <= s.sunset)


def ufo_route(value: str | None) -> str:
    if not isinstance(value, str):
        return DEFAULT_UFO_ROUTE
    return " ".join(value.split())[:UFO_ROUTE_LIMIT].rstrip() or DEFAULT_UFO_ROUTE


def resolve(appearance: dict, now: datetime | None = None, lat: float | None = None,
            lon: float | None = None) -> Look:
    """The Look to draw with, from the [appearance] settings."""
    name = appearance.get("theme", "classic")
    _, light, dark = THEMES.get(name, THEMES["classic"])
    look = dark if is_dark(appearance.get("mode", "light"), now, lat, lon) else light
    changes = {
        "text_scale": TEXT_SIZES.get(appearance.get("text_size"), 1.0),
        "ufo_route": ufo_route(appearance.get("ufo_route")),
    }
    for key in ("bg", "fg", "accent"):
        c = hex_rgb(appearance.get(key))
        if c:
            if key == "accent":
                changes.update(accent_top=c, accent_bot=tuple(int(v * 0.86) for v in c),
                               accent_fg=_readable(c))
            else:
                changes[key] = c
    if appearance.get("font") in FONTS:
        changes["font"] = appearance["font"]
    if appearance.get("planes") in PLANES:
        changes["planes"] = appearance["planes"]
    return replace(look, **changes)


def _readable(bg: RGB) -> RGB:
    r, g, b = bg
    return (16, 16, 16) if 0.299 * r + 0.587 * g + 0.114 * b > 140 else (255, 255, 255)


DEFAULT = THEMES["classic"][1]
