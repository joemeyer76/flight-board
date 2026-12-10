"""Standalone emulator for HUB75 RGB LED-matrix flight boards (e.g. 128x64).

Draws a card at the matrix's native pixel size with a built-in 5x7 font, then
`emulate()` turns each pixel into a round glowing LED dot so the PNG looks like
a photo of the real panel. Independent of the e-ink renderer in render.py.

    python -m flightboard.led --out out/led.png [--size 128x64] [--scale 10]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from datetime import datetime, timedelta

from .model import SAMPLE, Flight
from .stats import SAMPLE_SUMMARY, Summary

RGB = tuple[int, int, int]

TEXT: RGB = (235, 225, 255)     # cool white with a hint of violet, like the photos
DIM: RGB = (150, 140, 190)
ORANGE: RGB = (255, 150, 30)
GREEN: RGB = (40, 230, 110)

# Airline block colors by ICAO callsign prefix (plain color blocks, no logos).
AIRLINE_COLORS: dict[str, RGB] = {
    "UAL": (30, 70, 230), "AAL": (60, 90, 200), "JBU": (20, 60, 180), "DAL": (200, 20, 40),
    "SWA": (40, 60, 200), "RYR": (230, 180, 30), "NKS": (240, 220, 0), "AAY": (250, 160, 0),
    "BAW": (30, 40, 160), "FFT": (20, 160, 60), "ASA": (20, 90, 140), "DLH": (240, 190, 0),
}
DEFAULT_BLOCK: RGB = (90, 90, 120)

# --- 5x7 font: each glyph is 7 rows, 5 bits per row (MSB = left column) --------
_G = {
    " ": "00000 00000 00000 00000 00000 00000 00000",
    "0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00010 00100 01000 11111", "3": "11111 00010 00100 00010 00001 10001 01110",
    "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
    "A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110", "D": "11100 10010 10001 10001 10001 10010 11100",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111", "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "01110 00100 00100 00100 00100 00100 01110", "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001", "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001", "N": "10001 10001 11001 10101 10011 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101", "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 10101 01010", "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 10001 01010 00100 00100 00100", "Z": "11111 00001 00010 00100 01000 10000 11111",
    "a": "00000 00000 01110 00001 01111 10001 01111", "b": "10000 10000 10110 11001 10001 10001 11110",
    "c": "00000 00000 01110 10000 10000 10001 01110", "d": "00001 00001 01101 10011 10001 10001 01111",
    "e": "00000 00000 01110 10001 11111 10000 01110", "f": "00110 01001 01000 11100 01000 01000 01000",
    "g": "00000 01111 10001 10001 01111 00001 01110", "h": "10000 10000 10110 11001 10001 10001 10001",
    "i": "00100 00000 01100 00100 00100 00100 01110", "j": "00010 00000 00110 00010 00010 10010 01100",
    "k": "10000 10000 10010 10100 11000 10100 10010", "l": "01100 00100 00100 00100 00100 00100 01110",
    "m": "00000 00000 11010 10101 10101 10001 10001", "n": "00000 00000 10110 11001 10001 10001 10001",
    "o": "00000 00000 01110 10001 10001 10001 01110", "p": "00000 00000 11110 10001 11110 10000 10000",
    "q": "00000 00000 01101 10011 01111 00001 00001", "r": "00000 00000 10110 11001 10000 10000 10000",
    "s": "00000 00000 01110 10000 01110 00001 11110", "t": "01000 01000 11100 01000 01000 01001 00110",
    "u": "00000 00000 10001 10001 10001 10011 01101", "v": "00000 00000 10001 10001 10001 01010 00100",
    "w": "00000 00000 10001 10001 10101 10101 01010", "x": "00000 00000 10001 01010 00100 01010 10001",
    "y": "00000 00000 10001 10001 01111 00001 01110", "z": "00000 00000 11111 00010 00100 01000 11111",
    ".": "00000 00000 00000 00000 00000 01100 01100", ",": "00000 00000 00000 00000 01100 00100 01000",
    ":": "00000 01100 01100 00000 01100 01100 00000", "-": "00000 00000 00000 11111 00000 00000 00000",
    ">": "01000 00100 00010 00001 00010 00100 01000", "/": "00000 00001 00010 00100 01000 10000 00000",
    "'": "01100 00100 01000 00000 00000 00000 00000", "?": "01110 10001 00001 00010 00100 00000 00100",
    "(": "00010 00100 01000 01000 01000 00100 00010", ")": "01000 00100 00010 00010 00010 00100 01000",
    "+": "00000 00100 00100 11111 00100 00100 00000", "%": "11000 11001 00010 00100 01000 10011 00011",
}
GLYPHS = {ch: [int(r, 2) for r in rows.split()] for ch, rows in _G.items()}
CHAR_W, CHAR_H, ADV = 5, 7, 6


def text_width(s: str) -> int:
    return max(0, len(s) * ADV - 1)


def draw_text(img: Image.Image, x: int, y: int, s: str, color: RGB, scale: int = 1) -> int:
    """Draw `s` with the 5x7 font; returns x after the text. Unknown chars render as '?'."""
    px = img.load()
    W, H = img.size
    for ch in s:
        rows = GLYPHS.get(ch) or GLYPHS.get(ch.upper()) or GLYPHS["?"]
        for ry, bits in enumerate(rows):
            for rx in range(CHAR_W):
                if bits >> (CHAR_W - 1 - rx) & 1:
                    for sy in range(scale):
                        for sx in range(scale):
                            X, Y = x + rx * scale + sx, y + ry * scale + sy
                            if 0 <= X < W and 0 <= Y < H:
                                px[X, Y] = color
        x += ADV * scale
    return x


def _fit(s: str, max_w: int) -> str:
    n = max(0, (max_w + 1) // ADV)
    return s if len(s) <= n else s[:n]


def airline_color(callsign: str | None) -> RGB:
    return AIRLINE_COLORS.get((callsign or "")[:3].upper(), DEFAULT_BLOCK)


def _short_airline(name: str | None) -> str | None:
    if not name:
        return None
    for suffix in (" Airlines", " Air Lines", " Airways", " Air"):
        if name.endswith(suffix) and len(name) > len(suffix) + 2:
            return name[: -len(suffix)]
    return name


def _block(img: Image.Image, box: tuple[int, int, int, int], f: Flight) -> None:
    """Airline color tile with the 3-letter prefix: a logo stand-in, no trademarks."""
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = box
    color = airline_color(f.callsign)
    d.rectangle([x0, y0, x1, y1], fill=color)
    # A faint diagonal stripe texture so the tile reads as a "logo" not a flat fill.
    shade = tuple(min(255, int(c * 1.35) + 20) for c in color)
    for k in range(x0 - (y1 - y0), x1, 4):
        for t in range(y1 - y0 + 1):  # clipped to the tile
            if x0 <= k + t <= x1:
                d.point((k + t, y1 - t), fill=shade)
    d.rectangle([x0, y0, x1, y1], outline=shade)
    tag = (f.callsign or f.hex)[:3].upper()
    w = text_width(tag)
    draw_text(img, x0 + (x1 - x0 + 1 - w) // 2, y0 + (y1 - y0 + 1 - CHAR_H) // 2, tag, (255, 255, 255))


def _rule(img: Image.Image, x0: int, x1: int, y: int, color: RGB, progress: float | None) -> None:
    d = ImageDraw.Draw(img)
    for x in range(x0, x1 + 1, 2):
        lit = progress is None or (x - x0) <= progress * (x1 - x0)
        d.point((x, y), fill=color if lit else tuple(c // 5 for c in color))


def _stats_lines(f: Flight) -> list[str]:
    out = []
    if f.altitude_ft is not None:
        alt = f"{f.altitude_ft / 1000:.1f}kft" if f.altitude_ft >= 1000 else f"{f.altitude_ft}ft"
        spd = f" {round(f.speed_kt * 1.15078)}mph" if f.speed_kt is not None else ""
        out.append(f"Alt {alt}{spd}")
    elif f.speed_kt is not None:
        out.append(f"Spd {round(f.speed_kt * 1.15078)}mph")
    if f.distance_mi is not None:
        dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
        b = "" if f.bearing_deg is None else " " + dirs[round(f.bearing_deg / 45) % 8]
        out.append(f"{f.distance_mi:.1f}mi away{b}")
    return out


def render_flight(f: Flight, size: tuple[int, int] = (128, 64), progress: float | None = 0.6) -> Image.Image:
    """Card at native matrix resolution. `progress` lights the rule like a trip bar."""
    W, H = size
    img = Image.new("RGB", size, (0, 0, 0))
    route = f"{f.origin} > {f.destination}" if f.origin and f.destination else None
    name = f.aircraft_name or f.aircraft_type
    rule_color = ORANGE if airline_color(f.callsign)[0] > 150 else GREEN

    if H < 48:  # small 64x32 matrix: three lines, no tile
        lines = [(f.callsign or f.hex.upper(), TEXT), (route or name or "", TEXT)]
        lines += [(s, DIM) for s in _stats_lines(f)[:1]]
        for i, (s, c) in enumerate(lines):
            draw_text(img, 1, 1 + i * 10, _fit(s, W - 2), c)
        _rule(img, 1, W - 2, 9, rule_color, progress)
        return img

    tile = H // 2 - 2  # 30 px on a 64-high panel
    _block(img, (1, 1, tile, tile), f)
    x = tile + 4
    room = W - x - 1
    draw_text(img, x, 1, _fit(_short_airline(f.airline) or "Private", room), TEXT)
    draw_text(img, x, 11, _fit(f.callsign or f.hex.upper(), room), TEXT)
    _rule(img, x, W - 2, 20, rule_color, progress)
    draw_text(img, x, 23, _fit(route or (f.aircraft_type or ""), room), TEXT)

    y = tile + 4
    rows = [name] if route and name else []
    rows += _stats_lines(f)
    for s in rows:
        if y + CHAR_H > H:
            break
        draw_text(img, 1, y, _fit(s, W - 2), TEXT if s == name else DIM)
        y += 10
    return img


RED: RGB = (255, 40, 40)


def _clock(t: datetime) -> str:
    return t.strftime("%-I:%M")


def _right(img: Image.Image, x1: int, y: int, s: str, color: RGB) -> None:
    draw_text(img, x1 - text_width(s) + 1, y, s, color)


def render_summary(s: Summary, size: tuple[int, int] = (128, 64), now: datetime | None = None) -> Image.Image:
    """Empty sky: today's count, the latest planes and the busiest airline."""
    W, H = size
    now = now or datetime.now()
    img = Image.new("RGB", size, (0, 0, 0))
    if H < 48:
        draw_text(img, 1, 1, _fit(f"{s.count} today", W - 2), TEXT)
        _rule(img, 1, W - 2, 9, ORANGE, None)
        if s.recent:
            r = s.recent[0]
            draw_text(img, 1, 12, _fit(r.callsign or "?", W - 2), TEXT)
            draw_text(img, 1, 22, _fit(f"at {_clock(datetime.fromtimestamp(r.t))}", W - 2), DIM)
        else:
            draw_text(img, 1, 12, "Clear sky", DIM)
        return img

    draw_text(img, 1, 1, "Clear skies", TEXT)
    _right(img, W - 2, 1, _clock(now), DIM)
    _rule(img, 1, W - 2, 10, ORANGE, None)

    num = str(s.count)
    sc = 3 if text_width(num) * 3 <= 36 else 2
    draw_text(img, max(1, (38 - text_width(num) * sc) // 2), 15, num, ORANGE, sc)
    draw_text(img, 2, 15 + CHAR_H * sc + 3, "today", DIM)

    x = 42
    rows = s.recent[:3] or []
    for i, r in enumerate(rows):
        line = f"{r.callsign or '?'} {r.destination or r.aircraft_type or ''}".strip()
        draw_text(img, x, 15 + i * 10, _fit(line, W - x - 1), TEXT)
    if not rows:
        draw_text(img, x, 15, "No planes yet", DIM)

    foot = f"Top {_short_airline(s.top_airline)} {s.top_airline_count}" if s.top_airline else "Watching the sky"
    draw_text(img, 1, H - CHAR_H - 1, _fit(foot, W - 2), DIM)
    return img


def render_offline(last_ok: datetime | None, size: tuple[int, int] = (128, 64),
                   now: datetime | None = None) -> Image.Image:
    W, H = size
    now = now or datetime.now()
    img = Image.new("RGB", size, (0, 0, 0))
    when = f"Last {_clock(last_ok)}" if last_ok else "No data yet"
    if H < 48:
        draw_text(img, 1, 1, "Offline", RED)
        _rule(img, 1, W - 2, 9, RED, None)
        draw_text(img, 1, 12, _fit(when, W - 2), TEXT)
        draw_text(img, 1, 22, _fit("Check WiFi", W - 2), DIM)
        return img
    draw_text(img, 1, 1, "Offline", RED)
    _right(img, W - 2, 1, _clock(now), DIM)
    _rule(img, 1, W - 2, 10, RED, None)
    draw_text(img, 1, 15, "No flight data", TEXT)
    draw_text(img, 1, 25, _fit(when, W - 2), TEXT)
    draw_text(img, 1, 44, "Check the WiFi or", DIM)
    draw_text(img, 1, 54, "replug the board", DIM)
    return img


def emulate(img: Image.Image, scale: int = 10, glow: float = 0.55) -> Image.Image:
    """Upscale so each pixel is a round LED: dark unlit dots, bloom around lit ones."""
    W, H = img.size
    out = Image.new("RGB", (W * scale, H * scale), (6, 6, 8))
    d = ImageDraw.Draw(out)
    r = scale * 0.38
    px = img.load()
    for y in range(H):
        for x in range(W):
            c = px[x, y]
            cx, cy = x * scale + scale / 2, y * scale + scale / 2
            fill = c if sum(c) > 30 else (22, 22, 26)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)
    if glow:
        halo = img.resize(out.size, Image.Resampling.NEAREST).filter(ImageFilter.GaussianBlur(scale * 0.9))
        out = ImageChops.add(out, halo.point(lambda v: int(v * glow)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render an LED-matrix flight card mockup")
    ap.add_argument("--out", type=Path, default=Path("out/led.png"))
    ap.add_argument("--size", default="128x64", help="matrix size, e.g. 128x64 or 64x32")
    ap.add_argument("--scale", type=int, default=10, help="screen pixels per LED")
    ap.add_argument("--raw", action="store_true", help="save native-resolution pixels only")
    ap.add_argument("--screen", choices=["flight", "summary", "offline"], default="flight")
    args = ap.parse_args(argv)
    w, h = (int(v) for v in args.size.lower().split("x"))
    if args.screen == "summary":
        img = render_summary(SAMPLE_SUMMARY, (w, h))
    elif args.screen == "offline":
        img = render_offline(datetime.now() - timedelta(minutes=42), (w, h))
    else:
        img = render_flight(SAMPLE, (w, h))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    (img if args.raw else emulate(img, args.scale)).save(args.out)
    print(f"rendered {w}x{h} LED card -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
