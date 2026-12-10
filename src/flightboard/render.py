"""Draw the cards with Pillow.

Three screens: the plane overhead, an empty-sky "today" summary, and an offline card.
Sizes scale from the panel height (designs are drawn against 480 px), and each screen
has a standard (5:3, 800x480) and a wide (2.8:1, 1360x480) layout. Only solid palette
colors are used, so nothing needs dithering and edges stay crisp on e-ink.
"""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import silhouette
from .model import Flight
from .panels import BLACK, BLUE, GREEN, RED, RGB, WHITE, YELLOW, Panel
from .stats import Summary

COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

# Airline band colors by ICAO callsign prefix. Approximations of each carrier's
# feel, no logos; each panel maps them to its nearest real color.
AIRLINE_COLORS: dict[str, RGB] = {
    "AAL": BLUE, "UAL": BLUE, "JBU": BLUE, "ASA": BLUE, "BAW": BLUE, "FDX": BLUE,
    "DAL": RED, "ACA": RED, "SWA": RED, "VIR": RED, "EDV": RED,
    "NKS": YELLOW, "AAY": YELLOW, "SCX": YELLOW, "DLH": YELLOW,
    "FFT": GREEN, "WJA": GREEN, "AMX": GREEN,
    "UPS": BLACK, "GTI": BLACK,
}
DEFAULT_BAND: RGB = BLUE

# Touch LCD: a "home" button at the right end of every header (back to the flight
# tracker) and a gear just left of it (the Appearance menu). Tap areas come from
# button_zones(), which uses the same measurements as the drawing in _header().
HOME_BUTTON = False
PLANE_STYLE = "color"   # LCD plane art: "color" or "blueprint" (set from config)
BUTTON = 46             # icon box size, in 480-px-high units


# --- helpers -----------------------------------------------------------------

def _qr(img: Image.Image, data: str, box: tuple[float, float, float, float]) -> bool:
    """Draw a black-on-white QR code centered in box. False if qrcode isn't installed."""
    try:
        import qrcode
    except ImportError:
        return False
    q = qrcode.QRCode(border=1, error_correction=qrcode.constants.ERROR_CORRECT_L)
    q.add_data(data)
    q.make(fit=True)
    m = q.get_matrix()
    x0, y0, x1, y1 = box
    cell = max(1, int(min(x1 - x0, y1 - y0) // len(m)))  # whole pixels keep it scannable
    size = cell * len(m)
    ox, oy = int(x0 + (x1 - x0 - size) / 2), int(y0 + (y1 - y0 - size) / 2)
    d = ImageDraw.Draw(img)
    d.rectangle([ox, oy, ox + size - 1, oy + size - 1], fill=WHITE)
    for r, row in enumerate(m):
        for c, on in enumerate(row):
            if on:
                d.rectangle([ox + c * cell, oy + r * cell,
                             ox + (c + 1) * cell - 1, oy + (r + 1) * cell - 1], fill=BLACK)
    return True


# A real font family with a true bold looks far better than faking bold with strokes.
# Inter (Debian package fonts-inter) on the Pi; Pillow's bundled font as a fallback.
FONT_DIRS = ["/usr/share/fonts/opentype/inter", "/usr/local/share/fonts/inter",
             str(Path.home() / "Library/Fonts"), "/Library/Fonts"]


def _find_font(name: str) -> str | None:
    for d in FONT_DIRS:
        for ext in (".otf", ".ttf"):
            p = Path(d) / (name + ext)
            if p.exists():
                return str(p)
    return None


REGULAR = _find_font("Inter-Regular")
BOLD = _find_font("Inter-Bold")
# Other font families for the LCD themes (Debian packages fonts-roboto-unhinted and
# fonts-jetbrains-mono). Missing files fall back to Inter.
FAMILIES = {
    "condensed": ("/usr/share/fonts/truetype/roboto/unhinted/RobotoCondensed-Regular.ttf",
                  "/usr/share/fonts/truetype/roboto/unhinted/RobotoCondensed-Bold.ttf"),
    "mono": ("/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf",
             "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Bold.ttf"),
}
LOOK = None   # theme.Look for the LCD, set by the app; None = built-in classic look


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return _font_of(max(int(size), 8), bold, LOOK.font if LOOK else "inter")


def _is_bold(font) -> bool:
    p = getattr(font, "path", None)
    return bool(p) and (p == BOLD or p in {v[1] for v in FAMILIES.values()})


@lru_cache(maxsize=512)
def _font_of(size: int, bold: bool, family: str) -> ImageFont.FreeTypeFont:
    if family in FAMILIES and Path(FAMILIES[family][bold]).exists():
        return ImageFont.truetype(FAMILIES[family][bold], size)
    path = BOLD if bold else REGULAR
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _fit(d: ImageDraw.ImageDraw, text: str, max_w: float, size: float, min_size: float = 12,
         bold: bool = False):
    """Largest font ≤ size whose text fits in max_w."""
    size, min_size = int(size), int(min_size)
    while size > min_size:
        f = _font(size, bold)
        if d.textlength(text, font=f) + (2 * _stroke(f) if bold and not BOLD else 0) <= max_w:
            return f
        size -= 2
    return _font(min_size, bold)


def _stroke(font: ImageFont.FreeTypeFont) -> int:
    return max(1, round(font.size / 48))  # thicker strokes fill the letter holes on e-ink


def _text(d: ImageDraw.ImageDraw, xy, text: str, font, fill, anchor="la", bold=False) -> None:
    """Draw text. Bold uses the real bold face if there is one, else a same-color stroke."""
    if LOOK is not None and fill == BLACK:
        fill = LOOK.fg
    if bold and BOLD:
        if not _is_bold(font):
            font = _font(font.size, True)
        sw = 0
    else:
        sw = _stroke(font) if bold else 0
    d.text(xy, text, font=font, fill=fill, anchor=anchor, stroke_width=sw, stroke_fill=fill)


def _fg(bg: RGB) -> RGB:
    """Readable text color on a background."""
    r, g, b = bg
    return (1, 1, 1) if 0.299 * r + 0.587 * g + 0.114 * b > 140 else WHITE  # (1,1,1): not themed


def _arrow(d: ImageDraw.ImageDraw, x: float, cy: float, w: float, h: float, fill) -> None:
    """Right-pointing block arrow (the default font has no → glyph)."""
    shaft = h / 3
    head = w * 0.45
    d.rectangle([x, cy - shaft / 2, x + w - head, cy + shaft / 2], fill=fill)
    d.polygon([(x + w - head, cy - h / 2), (x + w, cy), (x + w - head, cy + h / 2)], fill=fill)


def _compass(deg: float | None) -> str:
    return "" if deg is None else COMPASS[round(deg / 45) % 8]


def _clock(t: datetime) -> str:
    return t.strftime("%-I:%M %p")


def airline_color(panel: Panel, callsign: str | None) -> RGB:
    if panel.full_color:
        from .art import livery
        if not (callsign or "")[:3].isalpha():
            return (104, 116, 134)            # private / registration: slate header
        return livery(callsign)
    prefix = (callsign or "")[:3].upper()
    want = AIRLINE_COLORS.get(prefix, DEFAULT_BAND) if prefix.isalpha() else BLACK
    return panel.nearest(want)


def _strip(d, panel: Panel, box) -> RGB:
    """The accent band (yellow on the classic look); returns its text color."""
    x0, y0, x1, y1 = box
    if LOOK is not None and panel.full_color:
        from .art import vgradient
        d._image.paste(vgradient((int(x1 - x0), int(y1 - y0) + 1), LOOK.accent_top, LOOK.accent_bot),
                       (int(x0), int(y0)))
        return LOOK.accent_fg
    d.rectangle([x0, y0, x1, y1], fill=panel.nearest(YELLOW))
    return (1, 1, 1)


def _rule() -> RGB:
    return LOOK.muted if LOOK is not None else BLACK


def _canvas(panel: Panel):
    bg = LOOK.bg if (LOOK is not None and panel.full_color) else WHITE
    img = Image.new("RGB", (panel.width, panel.height), bg)
    return img, ImageDraw.Draw(img), panel.height / 480


def header_buttons(panel: Panel, pad: float | None = None) -> dict[str, tuple[float, float]]:
    """x ranges (pixels) of the header's gear and home buttons, exactly as _header draws
    them with this pad (most cards use 24 units)."""
    u = panel.height / 480
    pad = 24 * u if pad is None else pad
    s = BUTTON * u
    hx1 = panel.width - pad * 0.6
    hx0 = hx1 - s
    gx1 = hx0 - 4 * u - 12 * u
    return {"home": (hx0, hx1), "gear": (gx1 - s, gx1)}


def button_zones(panel: Panel) -> dict[str, tuple[float, float, float, float]]:
    """Tap areas (fractions of width and height: x0, y0, x1, y1) for the header buttons.

    The gap between gear and home is split down the middle, each area gets a little
    extra for fingertips, and they never overlap. Works for the tighter sky-map header
    too, whose buttons sit a few pixels further right.
    """
    W, H = panel.width, panel.height
    u = H / 480
    b = header_buttons(panel)
    mid = (b["gear"][1] + b["home"][0]) / 2
    y1 = min(1.0, (96 + 14) * u / H)        # the tallest header plus a margin
    return {"gear": (max(0.0, (b["gear"][0] - 14 * u) / W), 0.0, mid / W, y1),
            "home": (mid / W, 0.0, 1.0, y1)}


def _home(d, panel: Panel, u: float, cy: float, fg: RGB, right_edge: float) -> float:
    """A small house in a rounded box, ending at right_edge. Returns its left x."""
    s = BUTTON * u
    x1, x0 = right_edge, right_edge - s
    y0, y1 = cy - s / 2, cy + s / 2
    lw = max(2, int(3 * u))
    d.rounded_rectangle([x0, y0, x1, y1], radius=10 * u, outline=fg, width=lw)
    mx = (x0 + x1) / 2
    d.polygon([(mx, y0 + 9 * u), (x0 + 8 * u, cy), (x1 - 8 * u, cy)], fill=fg)    # roof
    d.rectangle([x0 + 13 * u, cy, x1 - 13 * u, y1 - 9 * u], fill=fg)              # walls
    return x0


def _gear(d, panel: Panel, u: float, cy: float, fg: RGB, right_edge: float) -> float:
    """A gear icon in a rounded box, ending at right_edge. Returns its left x."""
    import math

    s = BUTTON * u
    x1, x0 = right_edge, right_edge - s
    cx = (x0 + x1) / 2
    lw = max(2, int(3 * u))
    d.rounded_rectangle([x0, cy - s / 2, x1, cy + s / 2], radius=10 * u, outline=fg, width=lw)
    ro, ri = 14 * u, 10.5 * u
    pts = []
    for i in range(16):
        a0 = math.pi * 2 * i / 16
        r = ro if i % 2 == 0 else ri
        for da in (-0.13, 0.13):
            pts.append((cx + r * math.cos(a0 + da), cy + r * math.sin(a0 + da)))
    d.polygon(pts, fill=fg)
    bg = d._image.getpixel((int(x0 + lw + 2), int(cy)))
    d.ellipse([cx - 4.5 * u, cy - 4.5 * u, cx + 4.5 * u, cy + 4.5 * u], fill=bg)
    return x0


def _header(d, panel: Panel, u: float, bg: RGB, left: str, right: str | None,
            pad: float, h: float = 96, now: datetime | None = None, clock: bool = True) -> float:
    W = panel.width
    # The LCD shows the current time on every screen (e-ink skips it: it would go stale).
    if clock and panel.full_color and not (right and ("AM" in right or "PM" in right)):
        t = _clock(now or datetime.now())
        right = f"{right} · {t}" if right else t
    h = h * u
    if bg is not None and LOOK is not None and LOOK.header and panel.full_color:
        bg = LOOK.header
    if bg is not None:
        d.rectangle([0, 0, W, h], fill=bg)
    fg = _fg(bg) if bg is not None else WHITE      # no band: white text on a picture
    if HOME_BUTTON:
        W = _home(d, panel, u, h / 2, fg, W - pad * 0.6) - 4 * u  # right text ends before it
        if panel.full_color:
            W = _gear(d, panel, u, h / 2, fg, W - 12 * u) - 4 * u
    lf = _fit(d, left, W * 0.55, 60 * u, 30 * u, bold=True)
    _text(d, (pad, h / 2), left, lf, fg, "lm", bold=True)
    if right:
        room = W - 2 * pad - d.textlength(left, font=lf) - 30 * u
        _text(d, (W - pad, h / 2), right, _fit(d, right, room, 40 * u, 16 * u), fg, "rm")
    return h


# --- overhead plane ------------------------------------------------------------

def _plane(d, panel: Panel, f: Flight, box, fill, style: str | None = None) -> None:
    """The plane picture: a full-color illustration on the LCD, a flat silhouette on e-ink."""
    if not panel.full_color:
        silhouette.draw(d, f.kind, box, fill)
        return
    from . import art

    x0, y0, x1, y1 = box
    w = int(min(x1 - x0, (y1 - y0) * 100 / 42))
    style = style or (LOOK.planes if LOOK else PLANE_STYLE)
    if style == "color":   # the illustrated pack first, when it has this plane
        from . import planeart

        path = planeart.pick(f.aircraft_type, f.callsign, f.registration)
        pic = planeart.image(path, int(x1 - x0), int(y1 - y0)) if path else None
        if pic is not None:
            d._image.paste(pic, (int((x0 + x1 - pic.width) / 2),
                                 int((y0 + y1 - pic.height) / 2)), pic)
            return
    pic = art.plane(f.kind, art.livery(f.callsign), max(w, 20), f.aircraft_type,
                    "blueprint" if style == "line" else style, (f.callsign or "")[:3].upper())
    if style == "line":   # the drawing's lines in the theme's ink, straight on the card
        ink = Image.new("RGBA", pic.size, (LOOK.ink if LOOK else (20, 40, 80)) + (255,))
        ink.putalpha(pic.getchannel("A"))
        pic = ink
    px, py = int((x0 + x1 - pic.width) / 2), int((y0 + y1 - pic.height) / 2)
    if style == "blueprint":   # blue drafting paper behind the drawing
        m = 10
        paper = art.blueprint_panel((pic.width + 2 * m, pic.height + 2 * m))
        mask = Image.new("L", paper.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, *paper.size], radius=14, fill=255)
        d._image.paste(paper, (px - m, py - m), mask)
    d._image.paste(pic, (px, py), pic)


def _route(d, panel: Panel, f: Flight, u: float, box: tuple[float, float, float, float]) -> None:
    """Airport codes with the plane's silhouette flying between them toward the destination.

    With no published route (private, charter, training), the silhouette takes center stage.
    """
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    plane = panel.nearest(RED)

    if not (f.origin or f.destination):
        sil_h = bh * 0.55
        _plane(d, panel, f, (x0, y0 + bh * 0.08, x1, y0 + bh * 0.08 + sil_h), plane)
        sub = "No published route"
        _text(d, ((x0 + x1) / 2, y0 + bh * 0.08 + sil_h + 34 * u), sub,
              _fit(d, sub, bw, 28 * u, 16 * u), BLACK, "mm")
        return

    org, dst = f.origin or "???", f.destination or "???"
    if panel.full_color:
        _route_rich(d, panel, f, u, box, org, dst)
        return
    gap, arrow_w = 30 * u, 80 * u
    size = min((96 if panel.full_color else 112) * u, bh * 0.45)  # room for the plane
    while size > 40 * u:  # shrink the codes until the row fits the box
        big = _font(size)
        org_w, dst_w = d.textlength(org, font=big), d.textlength(dst, font=big)
        total = org_w + gap + arrow_w + gap + dst_w
        if total + 2 * _stroke(big) <= bw:
            break
        size -= 6
    # Stack codes, cities and the silhouette, centered vertically in the box.
    code_h = size * 0.74
    above = code_h + 18 * u + 26 * u + 18 * u       # codes, gap, cities, gap
    sh = max(0, min((165 if panel.full_color else 130) * u, bh - above - 16 * u))
    top = y0 + (bh - above - sh) / 2
    cy = top + code_h / 2
    x = x0 + (bw - total) / 2
    _text(d, (x, cy), org, big, BLACK, "lm", bold=True)
    _arrow(d, x + org_w + gap, cy, arrow_w, 50 * u, BLACK)
    _text(d, (x + total - dst_w, cy), dst, big, BLACK, "lm", bold=True)

    city_y = top + code_h + 18 * u + 13 * u
    mid = (x0 + x1) / 2
    for city, cx, lo, hi in ((f.origin_city, x + org_w / 2, x0, mid - gap),
                             (f.destination_city, x + total - dst_w / 2, mid + gap, x1)):
        if not city:
            continue
        font = _fit(d, city, hi - lo, 26 * u, 16 * u)
        w = d.textlength(city, font=font)
        cx = min(max(cx, lo + w / 2), hi - w / 2)  # keep each name inside its half
        _text(d, (cx, city_y), city, font, BLACK, "mm")

    # The plane itself, below the route, nose toward the destination.
    sy0 = city_y + 13 * u + 18 * u
    if sh > 20 * u:
        _plane(d, panel, f, (x0, sy0, x1, sy0 + sh), plane)


def _route_rich(d, panel: Panel, f: Flight, u: float, box, org: str, dst: str) -> None:
    """LCD: ORG ······ (plane) ······ DST, the plane as the centerpiece of the route."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    big = _font(min(92 * u, bh * 0.36), True)
    org_w, dst_w = d.textlength(org, font=big), d.textlength(dst, font=big)
    cy = y0 + bh * 0.42
    lx, rx = x0 + 8 * u, x1 - 8 * u
    _text(d, (lx, cy), org, big, BLACK, "lm", bold=True)
    _text(d, (rx, cy), dst, big, BLACK, "rm", bold=True)
    for city, x, anchor in ((f.origin_city, lx, "la"), (f.destination_city, rx, "ra")):
        if city:
            _text(d, (x, cy + big.size * 0.5 + 10 * u), city,
                  _fit(d, city, bw * 0.3, 26 * u, 15 * u), LOOK.muted if LOOK else (70, 80, 96), anchor)
    # dotted flight path between the codes, the plane riding on it (dots stop at the
    # plane so line drawings stay clean)
    a, b = lx + org_w + 22 * u, rx - dst_w - 22 * u
    pw = min(b - a - 20 * u, (bh * 0.8) * 100 / 42)
    gap0, gap1 = ((a + b - pw) / 2, (a + b + pw) / 2) if pw > 60 * u else (b, b)
    dot = 3.2 * u
    x = a
    while x < b:
        if not gap0 - 6 * u < x < gap1 + 6 * u:
            d.ellipse([x - dot, cy - dot, x + dot, cy + dot],
                      fill=LOOK.muted if LOOK else (150, 160, 176))
        x += 16 * u
    if pw > 60 * u:
        _plane(d, panel, f, (gap0, cy - pw * 0.21 - 6 * u, gap1, cy + pw * 0.21 - 6 * u), None)


def _stats(f: Flight) -> list[tuple[str, str]]:
    rows = [
        ("ALTITUDE", f"{f.altitude_ft:,} ft" if f.altitude_ft is not None else None),
        ("SPEED", f"{f.speed_kt} kt" if f.speed_kt is not None else None),
        ("DISTANCE", f"{f.distance_mi:.1f} mi {_compass(f.bearing_deg)}".strip()
         if f.distance_mi is not None else None),
    ]
    return [(k, v) for k, v in rows if v]


def _specs(d, panel: Panel, f: Flight, u: float, box, columns: bool,
           rows: list[tuple[str, str]] | None = None) -> None:
    """Yellow panel: the aircraft's name big, then altitude / speed / distance."""
    x0, y0, x1, y1 = box
    pad = 24 * u
    if panel.full_color:   # warm gradient instead of flat yellow
        from .art import vgradient
        top_c, bot_c = ((LOOK.accent_top, LOOK.accent_bot) if LOOK else ((255, 220, 40), (255, 190, 0)))
        d._image.paste(vgradient((int(x1 - x0), int(y1 - y0) + 1), top_c, bot_c), (int(x0), int(y0)))
    else:
        d.rectangle([x0, y0, x1, y1], fill=panel.nearest(YELLOW))
    ink = LOOK.accent_fg if (LOOK and panel.full_color) else BLACK
    w = x1 - x0 - 2 * pad
    name = f.aircraft_name or f.aircraft_type or "Unknown aircraft"
    stats = rows if rows is not None else _stats(f)

    if columns:  # short, wide panel: name on top, stats side by side
        _text(d, (x0 + pad, y0 + pad), name, _fit(d, name, w, 48 * u, 22 * u, bold=True),
              ink, "lt", bold=True)
        if stats:
            col = w / len(stats)
            for i, (label, value) in enumerate(stats):
                cx = x0 + pad + i * col
                _text(d, (cx, y1 - pad - 50 * u), label, _font(18 * u), ink, "ls")
                _text(d, (cx, y1 - pad), value, _fit(d, value, col - 14 * u, 46 * u, 18 * u,
                                                     bold=True), ink, "ls", bold=True)
        return

    # tall column: name, then stats stacked
    nf = _fit(d, name, w, 50 * u, 22 * u, bold=True)
    _text(d, (x0 + pad, y0 + pad), name, nf, ink, "lt", bold=True)
    top = y0 + pad + nf.size * 1.4
    if stats:
        row = (y1 - pad - top) / len(stats)
        for i, (label, value) in enumerate(stats):
            yb = top + (i + 1) * row
            _text(d, (x0 + pad, yb - 50 * u), label, _font(18 * u), ink, "ls")
            _text(d, (x0 + pad, yb - 4 * u), value, _fit(d, value, w, 50 * u, 20 * u, bold=True),
                  ink, "ls", bold=True)


def render_flight(panel: Panel, f: Flight, now: datetime | None = None,
                  seen_at: datetime | None = None,
                  page: tuple[int, int] | None = None) -> Image.Image:
    """The plane card. With seen_at it's a plane from earlier (swipe-up history): the
    spec panel shows when it passed and where it is in the list instead of live data."""
    rows = None
    now_day = lambda n: (n or datetime.now()).date()   # noqa: E731
    if seen_at is not None:
        rows = [("ALTITUDE", f"{f.altitude_ft:,} ft" if f.altitude_ft is not None else "--"),
                ("SEEN AT", _clock(seen_at) if seen_at.date() == now_day(now)
                 else f"{seen_at:%a} {_clock(seen_at)}"),
                ("EARLIER", f"{page[0]} of {page[1]}" if page else "")]
        rows = [(k, v) for k, v in rows if v]
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    now = now or datetime.now()
    band = airline_color(panel, f.callsign)
    top = _header(d, panel, u, band, f.callsign or f.hex.upper(), f.airline, pad, h=84,
                  clock=False)   # the flight card has its own time line

    if panel.aspect > 2.2:
        # Wide: route on the left, a yellow spec column on the right.
        cx0 = W * 0.60
        _route(d, panel, f, u, (pad, top, cx0 - pad, H - 30 * u))
        _specs(d, panel, f, u, (cx0, top, W, H), columns=False, rows=rows)
        _text(d, (pad, H - pad / 2), _clock(now), _font(26 * u), BLACK, "lb")
        return img

    # Standard: route across the middle, spec panel along the bottom.
    spec_h = 172 * u
    _route(d, panel, f, u, (pad, top, W - pad, H - spec_h))
    _specs(d, panel, f, u, (0, H - spec_h, W, H), columns=True, rows=rows)
    if seen_at is not None:
        hint = "Swipe up for older · down for newer"
        _text(d, (W - pad, H - spec_h - 8 * u), hint, _font(20 * u), (110, 118, 132), "rb")
    else:
        _text(d, (W - pad, H - spec_h - 8 * u), _clock(now), _font(26 * u), BLACK, "rb")
    return img


# --- empty sky: today's summary ------------------------------------------------

def _seen_line(s, wide: bool) -> str:
    t = datetime.fromtimestamp(s.t).strftime("%-I:%M")
    # The bundled font has no en dash or arrow glyphs.
    route = f"{s.origin}-{s.destination}" if s.origin and s.destination else "local"
    parts = [t, s.callsign or "?", route, s.aircraft_type or ""]
    if wide and s.airline:
        parts.append(s.airline)
    return "   ".join(p for p in parts if p)


def render_summary(panel: Panel, s: Summary, now: datetime | None = None,
                   setup_url: str | None = None) -> Image.Image:
    now = now or datetime.now()
    if panel.full_color:
        return _summary_scene(panel, s, now, setup_url)
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    wide = panel.aspect > 2.2
    top = _header(d, panel, u, BLACK, "Clear Skies", now.strftime("%a %b %-d"), pad, now=now)

    strip_h = 56 * u
    sfg = _strip(d, panel, (0, H - strip_h, W, H))
    if s.top_airline:
        foot = f"Busiest today: {s.top_airline} · {s.top_airline_count}"
    else:
        foot = "Watching the sky"
    _text(d, (pad, H - strip_h / 2), foot, _fit(d, foot, W * 0.62, 28 * u, 14 * u),
          sfg, "lm", bold=True)
    _text(d, (W - pad, H - strip_h / 2), f"Updated {_clock(now)}", _font(24 * u), sfg, "rm")

    # Left: the big count.
    left_w = W * (0.28 if wide else 0.36)
    body_mid = (top + H - strip_h) / 2
    num = str(s.count)
    accent = panel.nearest(RED)
    label = "plane today" if s.count == 1 else "planes today"
    if setup_url:  # count up top, a small "Settings" QR code underneath
        qr = 92 * u
        nf = _fit(d, num, left_w - 2 * pad, 120 * u, 50 * u, bold=True)
        _text(d, (left_w / 2, top + 72 * u), num, nf, accent, "mm", bold=True)
        _text(d, (left_w / 2, top + 150 * u), label, _font(26 * u), BLACK, "mm")
        qy = H - strip_h - pad / 2 - qr
        _qr(img, setup_url, (pad, qy, pad + qr, qy + qr))
        _text(d, (pad + qr + 12 * u, qy + qr / 2), "Settings", _font(22 * u), BLACK, "lm")
    else:
        nf = _fit(d, num, left_w - 2 * pad, 170 * u, 60 * u, bold=True)
        _text(d, (left_w / 2, body_mid - 20 * u), num, nf, accent, "mm", bold=True)
        _text(d, (left_w / 2, body_mid + 75 * u), label, _font(28 * u), BLACK, "mm")
    d.line([left_w, top + pad, left_w, H - strip_h - pad], fill=_rule(), width=max(1, int(2 * u)))

    # Right: the most recent few.
    x = left_w + pad
    room = W - x - pad
    y = top + pad
    _text(d, (x, y), "RECENT", _font(20 * u), BLACK, "la")
    y += 34 * u
    if not s.recent:
        _text(d, (x, y + 20 * u), "No planes overhead yet today", _font(28 * u), BLACK, "la")
        return img
    row_h = (H - strip_h - pad - y) / 5
    for seen in s.recent[:5]:
        line = _seen_line(seen, wide)
        _text(d, (x, y + row_h / 2), line, _fit(d, line, room, 30 * u, 14 * u), BLACK, "lm")
        y += row_h
    return img


SCENE_TOP, SCENE_BOT = (18, 32, 64), (52, 90, 150)
SCENE_SOFT, SCENE_DIM, SCENE_GOLD = (220, 232, 250), (165, 192, 232), (255, 214, 90)


def _seen_route(seen) -> str | None:
    if seen.origin and seen.destination:
        return f"{seen.origin} → {seen.destination}"
    return None


def _summary_scene(panel: Panel, s: Summary, now: datetime,
                   setup_url: str | None) -> Image.Image:
    """LCD Clear Skies: the last plane overhead as the hero, today's count underneath."""
    from . import art
    from .aircraft import describe

    W, H = panel.width, panel.height
    u = H / 480
    pad = 24 * u
    img = art.vgradient((W, H), SCENE_TOP, SCENE_BOT).convert("RGB")
    d = ImageDraw.Draw(img)
    _header(d, panel, u, None, "Clear Skies", now.strftime("%a %b %-d"), pad, now=now)
    top = 84 * u
    band_y = H - pad - 88 * u

    last = s.recent[0] if s.recent else None
    if last is None:
        _text(d, (W / 2, (top + band_y) / 2 - 18 * u), "Watching the sky",
              _font(44 * u, True), WHITE, "mm", bold=True)
        _text(d, (W / 2, (top + band_y) / 2 + 30 * u), "No planes overhead yet today",
              _font(22 * u), SCENE_SOFT, "mm")
    else:
        name, kind = describe(last.aircraft_type)
        f = Flight(hex="", callsign=last.callsign, airline=last.airline, origin=last.origin,
                   destination=last.destination, aircraft_type=last.aircraft_type,
                   aircraft_name=name, kind=kind)
        hero = (pad, top + 8 * u, W * 0.58, band_y - 16 * u)
        # Always the full-color art here: line drawings would vanish on the dark sky.
        _plane(d, panel, f, hero, WHITE, style="color")
        tx, room = W * 0.61, W * 0.39 - pad
        y = top + 26 * u
        _text(d, (tx, y), "LAST OVERHEAD", _font(15 * u, True), SCENE_DIM, "la", bold=True)
        y += 26 * u
        cs = last.callsign or "Unknown"
        _text(d, (tx, y), cs, _fit(d, cs, room, 46 * u, 22 * u, bold=True), WHITE, "la", bold=True)
        y += 56 * u
        if last.airline:
            _text(d, (tx, y), last.airline, _fit(d, last.airline, room, 21 * u, 13 * u),
                  SCENE_SOFT, "la")
            y += 32 * u
        rt = _seen_route(last)
        if rt:
            _text(d, (tx, y), rt, _fit(d, rt, room, 30 * u, 16 * u, bold=True), SCENE_GOLD, "la",
                  bold=True)
        else:   # private, training or just not on file
            _text(d, (tx, y + 4 * u), "No published route", _fit(d, "No published route", room,
                  22 * u, 13 * u), SCENE_SOFT, "la")
        y += 44 * u
        when = datetime.fromtimestamp(last.t).strftime("%-I:%M %p") if last.t else ""
        sub = " · ".join(v for v in (name or last.aircraft_type, f"seen at {when}" if when else "")
                         if v)
        _text(d, (tx, y), sub, _fit(d, sub, room, 18 * u, 11 * u), SCENE_DIM, "la")

    # The band: today's count, the next two planes, and the settings code.
    glass = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glass).rounded_rectangle([pad, band_y, W - pad, H - pad], radius=16 * u,
                                            fill=(255, 255, 255, 38))
    img = Image.alpha_composite(img.convert("RGBA"), glass).convert("RGB")
    d = ImageDraw.Draw(img)
    mid = (band_y + H - pad) / 2
    num = str(s.count)
    nf = _font(50 * u, True)
    _text(d, (pad + 20 * u, mid), num, nf, WHITE, "lm", bold=True)
    lx = pad + 20 * u + d.textlength(num, font=nf) + 14 * u
    _text(d, (lx, mid - 12 * u), "plane today" if s.count == 1 else "planes today",
          _font(18 * u), SCENE_SOFT, "lm")
    busy = f"busiest {s.top_airline} · {s.top_airline_count}" if s.top_airline else "since midnight"
    qr = round(64 * u)
    qx = W - pad - 16 * u - qr
    ex = W * 0.47
    _text(d, (lx, mid + 13 * u), busy, _fit(d, busy, ex - lx - 16 * u, 15 * u, 10 * u),
          SCENE_DIM, "lm")
    earlier = s.recent[1:3]
    if earlier:
        _text(d, (ex, mid - 14 * u), "EARLIER", _font(12 * u, True), SCENE_DIM, "lm", bold=True)
        line = "     ".join(f"{e.callsign or '?'}  {_seen_route(e) or e.aircraft_type or ''}".strip()
                               for e in earlier)
        right = (qx - 70 * u) if setup_url else W - pad - 16 * u
        _text(d, (ex, mid + 10 * u), line, _fit(d, line, right - ex, 17 * u, 10 * u, bold=True),
              WHITE, "lm", bold=True)
    if setup_url:
        _qr(img, setup_url, (qx, mid - qr / 2, qx + qr, mid + qr / 2))
        _text(d, (qx - 10 * u, mid - 8 * u), "Settings", _font(14 * u, True), SCENE_SOFT, "rm",
              bold=True)
        _text(d, (qx - 10 * u, mid + 10 * u), "scan me", _font(12 * u), SCENE_DIM, "rm")
    return img


# --- offline ------------------------------------------------------------------

def render_offline(panel: Panel, last_ok: datetime | None, now: datetime | None = None,
                   reason: str = "Can't reach flight data") -> Image.Image:
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    now = now or datetime.now()
    top = _header(d, panel, u, panel.nearest(RED), "Offline", _clock(now), pad)

    cy = top + (H - top) * 0.36
    _text(d, (W / 2, cy), reason, _fit(d, reason, W - 4 * pad, 64 * u, 24 * u, bold=True),
          BLACK, "mm", bold=True)
    if last_ok is None:
        when = "No data since it was switched on"
    elif last_ok.date() == now.date():
        when = f"Last update {_clock(last_ok)}"
    else:
        when = f"Last update {last_ok.strftime('%a')} at {_clock(last_ok)}"
    _text(d, (W / 2, cy + 80 * u), when, _fit(d, when, W - 4 * pad, 32 * u, 16 * u), BLACK, "mm")

    strip_h = 70 * u
    sfg = _strip(d, panel, (0, H - strip_h, W, H))
    hint = "Check the Wi-Fi, or unplug the board for 10 seconds and plug it back in"
    _text(d, (W / 2, H - strip_h / 2), hint, _fit(d, hint, W - 2 * pad, 28 * u, 12 * u),
          sfg, "mm")
    return img


# --- Wi-Fi setup ----------------------------------------------------------------

def render_setup(panel: Panel, ssid: str, url: str, now: datetime | None = None,
                 bluetooth: str | None = None) -> Image.Image:
    """Shown while the board runs its own setup hotspot (no known Wi-Fi in range).

    With `bluetooth` (the board's BerryLan name), a second way in is listed underneath.
    """
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    now = now or datetime.now()
    top = _header(d, panel, u, panel.nearest(BLUE), "Wi-Fi setup", _clock(now), pad)

    qr = min(H - top - 2 * pad, W * 0.34)
    qx = W - pad - qr
    qy = top + (H - top - qr) / 2
    has_qr = _qr(img, f"WIFI:T:nopass;S:{ssid};;", (qx, qy, qx + qr, qy + qr))
    room = (qx - 2 * pad) if has_qr else W - 2 * pad

    y = top + pad + 10 * u
    _text(d, (pad, y), "Can't find a known Wi-Fi network", _fit(d, "Can't find a known Wi-Fi "
          "network", room, 34 * u, 16 * u, bold=True), BLACK, "la", bold=True)
    steps = [("1", "On your phone, join the Wi-Fi network"), ("", ssid),
             ("2", "Open this page in a browser"), ("", url),
             ("3", "Pick your home network")]
    if bluetooth:
        steps += [("or", "Use the BerryLan app and pick"), ("", bluetooth)]
    k = 0.84 if bluetooth else 1.0     # two more lines: tighten the spacing to fit
    y += 62 * u * k
    for num, line in steps:
        if num:
            if not num.isdigit():
                y += 10 * u            # set the alternative apart from the numbered steps
            label = f"{num}.  {line}" if num.isdigit() else f"{num}:  {line}"
            _text(d, (pad, y), label, _fit(d, label, room, 26 * u, 12 * u), BLACK, "la")
            y += 38 * u * k
        else:
            _text(d, (pad + 34 * u, y), line, _fit(d, line, room - 34 * u, 34 * u, 14 * u,
                  bold=True), panel.nearest(RED), "la", bold=True)
            y += 50 * u * k
    if has_qr:
        _text(d, (qx + qr / 2, qy + qr + 4 * u), "Scan to join", _font(18 * u), BLACK, "ma")
    return img


# --- weather --------------------------------------------------------------------

def _cloud(d, cx: float, cy: float, s: float, fill=WHITE, outline=BLACK, lw: int = 2) -> None:
    """A three-bump cloud centered at (cx, cy), about 2s wide."""
    parts = [(-0.55, 0.05, 0.45), (0.0, -0.2, 0.6), (0.55, 0.1, 0.4)]
    for pass_ in (0, 1):  # outlines first, then fill over the inner overlaps
        for ox, oy, r in parts:
            box = [cx + (ox - r) * s, cy + (oy - r) * s, cx + (ox + r) * s, cy + (oy + r) * s]
            if pass_ == 0:
                d.ellipse(box, fill=outline)
            else:
                d.ellipse([box[0] + lw, box[1] + lw, box[2] - lw, box[3] - lw], fill=fill)
    d.rectangle([cx - 0.55 * s, cy + 0.05 * s, cx + 0.55 * s, cy + 0.5 * s - lw], fill=fill)
    d.line([cx - 0.55 * s, cy + 0.5 * s - lw / 2, cx + 0.55 * s, cy + 0.5 * s - lw / 2],
           fill=outline, width=lw)


def _sun(d, panel: Panel, cx: float, cy: float, r: float) -> None:
    import math

    col = panel.nearest(YELLOW)
    for k in range(8):
        a = k * math.pi / 4
        d.line([cx + math.cos(a) * r * 1.3, cy + math.sin(a) * r * 1.3,
                cx + math.cos(a) * r * 1.75, cy + math.sin(a) * r * 1.75],
               fill=col, width=max(2, int(r / 6)))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col, outline=BLACK, width=max(1, int(r / 20)))


def _weather_icon(d, panel: Panel, kind: str, cx: float, cy: float, size: float) -> None:
    """Weather icon centered at (cx, cy), about `size` wide: rich art on the LCD,
    simple flat shapes on e-ink."""
    if panel.full_color:
        from . import art

        px = int(size * 1.35)   # the art leaves a margin round each icon
        icon = art.weather_icon(kind, px)
        d._image.paste(icon, (int(cx - px / 2), int(cy - px / 2)), icon)
        return
    s = size / 2
    lw = max(1, int(size / 40))
    blue, yellow = panel.nearest(BLUE), panel.nearest(YELLOW)
    if kind == "sun":
        _sun(d, panel, cx, cy, s * 0.5)
    elif kind == "moon":
        r = s * 0.6
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=yellow, outline=BLACK, width=lw)
        d.ellipse([cx - r * 0.35, cy - r * 1.15, cx + r * 1.45, cy + r * 0.65], fill=WHITE)
    elif kind == "partly_night":
        r = s * 0.42
        mx, my = cx - s * 0.3, cy - s * 0.3
        d.ellipse([mx - r, my - r, mx + r, my + r], fill=yellow, outline=BLACK, width=lw)
        d.ellipse([mx - r * 0.35, my - r * 1.15, mx + r * 1.45, my + r * 0.65], fill=WHITE)
        _cloud(d, cx + s * 0.15, cy + s * 0.15, s * 0.75, lw=lw)
    elif kind == "partly":
        _sun(d, panel, cx - s * 0.3, cy - s * 0.3, s * 0.38)
        _cloud(d, cx + s * 0.15, cy + s * 0.15, s * 0.75, lw=lw)
    elif kind in ("cloud", "fog"):
        _cloud(d, cx, cy - (s * 0.15 if kind == "fog" else 0), s * 0.85, lw=lw)
        if kind == "fog":
            for k in range(2):
                y = cy + s * (0.5 + 0.2 * k)
                d.line([cx - s * 0.7, y, cx + s * 0.7, y], fill=BLACK, width=lw * 2)
    else:  # rain / storm / snow: cloud on top, weather falling out of it
        _cloud(d, cx, cy - s * 0.3, s * 0.8, lw=lw)
        top, bot = cy + s * 0.25, cy + s * 0.85
        if kind == "storm":
            pts = [(cx + s * 0.1, top), (cx - s * 0.2, cy + s * 0.6), (cx, cy + s * 0.6),
                   (cx - s * 0.15, bot + s * 0.1), (cx + s * 0.3, cy + s * 0.45),
                   (cx + s * 0.08, cy + s * 0.45), (cx + s * 0.25, top)]
            d.polygon(pts, fill=yellow, outline=BLACK)
        elif kind == "snow":
            for k in (-0.45, 0, 0.45):
                r = s * 0.09
                d.ellipse([cx + k * s - r, (top + bot) / 2 - r, cx + k * s + r, (top + bot) / 2 + r],
                          fill=blue)
        else:
            for k in (-0.45, 0, 0.45):
                d.line([cx + k * s + s * 0.08, top, cx + k * s - s * 0.08, bot],
                       fill=blue, width=max(2, lw * 2))


def _deg(t: int | None) -> str:
    return "--" if t is None else f"{t}°"


SKY_GRADIENTS = {   # (top, bottom), Apple-Weather-style backdrops for the LCD
    "day": ((40, 112, 204), (118, 178, 238)),
    "night": ((8, 18, 46), (38, 60, 108)),
    "cloud": ((84, 102, 124), (148, 164, 182)),
    "rain": ((52, 66, 86), (106, 120, 140)),
    "storm": ((30, 34, 52), (80, 86, 108)),
    "snow": ((112, 132, 158), (196, 208, 224)),
}


def _sky_backdrop(w, now: datetime) -> tuple:
    night = w.sky in ("moon", "partly_night") or not (6 <= now.hour < 18)
    if w.sky in ("rain",):
        key = "rain"
    elif w.sky == "storm":
        key = "storm"
    elif w.sky == "snow":
        key = "snow"
    elif w.sky in ("cloud", "fog"):
        key = "night" if night else "cloud"
    else:
        key = "night" if night else "day"
    return SKY_GRADIENTS[key]


def render_weather(panel: Panel, w, now: datetime | None = None) -> Image.Image:
    """Current conditions on the left, the next hours top right, the next days below.

    On the LCD it sits on a sky gradient with frosted panels and white text; on e-ink it
    keeps the flat black-on-white layout.
    """
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    now = now or datetime.now()
    wide = panel.aspect > 2.2
    rich = panel.full_color
    if rich:
        from .art import vgradient

        top_c, bot_c = _sky_backdrop(w, now)
        img.paste(vgradient((W, H), top_c, bot_c), (0, 0))
        fg, dim, hi_c, lo_c, rain_c = WHITE, (226, 236, 248), WHITE, (222, 232, 246), (205, 236, 255)
        line_c = None
    else:
        fg, dim, hi_c, lo_c = BLACK, BLACK, panel.nearest(RED), BLACK
        rain_c, line_c = panel.nearest(BLUE), BLACK
    top = _header(d, panel, u, None if rich else panel.nearest(BLUE), w.place or "Weather",
                  f"{now.strftime('%a %b %-d')} · {_clock(now)}", pad)
    thin = max(1, int(2 * u))

    left_w = W * (0.3 if wide else 0.4)
    body_h = H - top
    x0, x1 = left_w + pad, W - pad
    mid = top + body_h * 0.5
    if rich:   # frosted glass panels behind the hourly and daily rows
        glass = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glass)
        gd.rounded_rectangle([x0 - 12 * u, top + 4 * u, x1 + 12 * u, mid - 8 * u],
                             radius=18 * u, fill=(255, 255, 255, 38))
        gd.rounded_rectangle([x0 - 12 * u, mid + 4 * u, x1 + 12 * u, H - 14 * u],
                             radius=18 * u, fill=(255, 255, 255, 38))
        img.paste(Image.alpha_composite(img.convert("RGBA"), glass).convert("RGB"))
        d = ImageDraw.Draw(img)

    # Left: now.
    _weather_icon(d, panel, w.sky, left_w * 0.3, top + body_h * 0.28, 120 * u)
    tf = _fit(d, _deg(w.temp), left_w * 0.4 - pad, 100 * u, 50 * u, bold=True)
    _text(d, (left_w * 0.58, top + body_h * 0.28), _deg(w.temp), tf, fg, "lm", bold=True)
    _text(d, (left_w / 2, top + body_h * 0.53), w.text,
          _fit(d, w.text, left_w - 2 * pad, 32 * u, 16 * u, bold=True), fg, "mm", bold=True)
    hl = f"Low tonight {_deg(w.low)}" if w.high is None else f"H {_deg(w.high)}   L {_deg(w.low)}"
    _text(d, (left_w / 2, top + body_h * 0.67), hl, _font(28 * u), fg, "mm")
    rain = f"Rain {w.rain}%"
    _text(d, (left_w / 2, top + body_h * 0.79), rain, _font(24 * u),
          rain_c if w.rain >= 30 else dim, "mm", bold=w.rain >= 30)
    if w.wind:
        _text(d, (left_w / 2, top + body_h * 0.9), f"Wind {w.wind}",
              _fit(d, f"Wind {w.wind}", left_w - 2 * pad, 24 * u, 14 * u), dim, "mm")
    if line_c is not None:
        d.line([left_w, top + pad, left_w, H - pad], fill=line_c, width=thin)

    # Right top: the next few hours.
    hours = w.hours[: (10 if wide else 6)]
    if hours:
        cw = (x1 - x0) / len(hours)
        for i, h in enumerate(hours):
            cx = x0 + cw * (i + 0.5)
            label = "Now" if i == 0 else h.time.strftime("%-I%p").lower()
            _text(d, (cx, top + 26 * u), label, _font(20 * u), dim, "mm")
            _weather_icon(d, panel, h.sky, cx, top + 78 * u, 50 * u)
            _text(d, (cx, top + 136 * u), _deg(h.temp), _font(26 * u), fg, "mm", bold=True)
            if h.rain >= 20:
                _text(d, (cx, top + 164 * u), f"{h.rain}%", _font(18 * u), rain_c, "mm",
                      bold=rich)
    if line_c is not None:
        d.line([x0, mid, x1, mid], fill=line_c, width=thin)

    # Right bottom: the next days.
    days = w.days[: (7 if wide else 5)]
    if days:
        cw = (x1 - x0) / len(days)
        for i, dy in enumerate(days):
            cx = x0 + cw * (i + 0.5)
            name = "Today" if i == 0 and dy.name != "Tonight" else dy.name
            _text(d, (cx, mid + 24 * u), name, _font(22 * u), fg, "mm", bold=True)
            _weather_icon(d, panel, dy.sky, cx, mid + 74 * u, 50 * u)
            if dy.high is not None:
                _text(d, (cx, mid + 130 * u), _deg(dy.high), _font(24 * u), hi_c, "mm", bold=True)
            _text(d, (cx, mid + 158 * u), _deg(dy.low), _font(22 * u), lo_c, "mm")
    return img


# --- sun & moon -------------------------------------------------------------------

def _moon_disc(d, panel: Panel, cx: float, cy: float, r: float, age: float) -> None:
    """The moon as it looks tonight: lit part in yellow, the rest dark."""
    import math

    from .astro import SYNODIC

    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=BLACK)
    k = math.cos(2 * math.pi * age / SYNODIC)  # 1 = new, -1 = full
    waxing = age < SYNODIC / 2
    lit = panel.nearest(YELLOW)
    for iy in range(int(-r), int(r) + 1):
        hw = math.sqrt(max(r * r - iy * iy, 0))
        a, b = (k * hw, hw) if waxing else (-hw, -k * hw)
        if b - a >= 1:
            d.line([cx + a, cy + iy, cx + b, cy + iy], fill=lit)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=BLACK, width=max(1, int(r / 30)))


def render_sun_moon(panel: Panel, lat: float, lon: float, now: datetime | None = None) -> Image.Image:
    import math

    from . import astro

    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    now = (now or datetime.now()).astimezone()
    s = astro.sun(now.date(), lat, lon, now.tzinfo)
    m = astro.moon(now)
    if panel.full_color:
        return _sun_moon_scene(panel, s, m, now, lat)
    top = _header(d, panel, u, BLACK, "Sun & Moon", now.strftime("%a %b %-d"), pad, now=now)
    thin = max(1, int(2 * u))
    split = W * 0.55

    # Sun: the day's arc over the horizon, with the sun where it is now.
    cx, base = split / 2, top + (H - top) * 0.55
    rx, ry = split / 2 - 2 * pad, (H - top) * 0.36
    d.arc([cx - rx, base - ry, cx + rx, base + ry], 180, 360, fill=BLACK, width=thin)
    d.line([pad, base, split - pad, base], fill=BLACK, width=thin)
    if s.sunrise and s.sunset:
        frac = (now - s.sunrise) / (s.sunset - s.sunrise)
        if 0 <= frac <= 1:
            a = math.pi * (1 - frac)
            _sun(d, panel, cx + rx * math.cos(a), base - ry * math.sin(a), 18 * u)
        else:  # night: a small moon sitting below the horizon line
            _moon_disc(d, panel, cx, base + 24 * u, 14 * u, m.age_days)
    _arrow_up = lambda x, up: d.polygon(  # noqa: E731
        [(x - 10 * u, base + (22 if up else 10) * u), (x + 10 * u, base + (22 if up else 10) * u),
         (x, base + (10 if up else 22) * u)], fill=panel.nearest(YELLOW), outline=BLACK)
    for x, t, up, label in ((pad + 66 * u, s.sunrise, True, "Sunrise"),
                            (split - pad - 66 * u, s.sunset, False, "Sunset")):
        _arrow_up(x, up)
        _text(d, (x, base + 50 * u), _clock(t) if t else "--", _font(30 * u), BLACK, "mm", bold=True)
        _text(d, (x, base + 82 * u), label, _font(20 * u), BLACK, "mm")
    hrs, mins = divmod(int(s.daylight.total_seconds() // 60), 60)
    _text(d, (cx, base + 122 * u), f"{hrs}h {mins}m of daylight", _font(22 * u), BLACK, "mm")
    d.line([split, top + pad, split, H - pad], fill=BLACK, width=thin)

    # Moon.
    mx = split + (W - split) / 2
    r = min((W - split) * 0.25, (H - top) * 0.22)
    _moon_disc(d, panel, mx, top + pad + r + 6 * u, r, m.age_days)
    y = top + pad + 2 * r + 40 * u
    _text(d, (mx, y), m.name, _fit(d, m.name, W - split - 2 * pad, 32 * u, 16 * u, bold=True),
          BLACK, "mm", bold=True)
    _text(d, (mx, y + 36 * u), f"{round(m.illumination * 100)}% lit", _font(24 * u), BLACK, "mm")
    nxt = sorted([("Full", m.next_full), ("New", m.next_new)], key=lambda p: p[1])
    line = "   ".join(f"{k} {t.strftime('%b %-d')}" for k, t in nxt)
    _text(d, (mx, y + 72 * u), line, _fit(d, line, W - split - 2 * pad, 22 * u, 12 * u),
          BLACK, "mm")
    return img


def _sun_moon_scene(panel: Panel, s, m, now: datetime, lat: float = 30.0) -> Image.Image:
    """LCD: a live sky for the time of day, the sun on its arc over the water, the moon
    in its real phase, and glass cards with the times."""
    import math

    from . import art

    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    up = s.sunrise and s.sunset and s.sunrise <= now <= s.sunset
    near = lambda t: t and abs((now - t).total_seconds()) < 50 * 60  # noqa: E731
    phase = ("dawn" if near(s.sunrise) else "dusk" if near(s.sunset)
             else "day" if up else "night")
    horizon = int(H * 0.62)
    img.paste(art.sky((W, horizon), phase), (0, 0))
    if phase == "night":
        art.stars(img, 120, seed=now.toordinal(), bottom=horizon / H * 0.95)
    # water: darker mirror of the sky with shimmering lines
    top_c, bot_c = art.SKY[phase]
    water = art.vgradient((W, H - horizon), tuple(int(v * 0.55) for v in bot_c),
                          tuple(int(v * 0.25) for v in top_c))
    img.paste(water, (0, horizon))
    d = ImageDraw.Draw(img)
    hdr = _header(d, panel, u, None, "Sun & Moon", now.strftime("%a %b %-d"), pad, now=now)

    # The sun's path: a wide, gentle curve from sunrise (left) to sunset (right). Its height
    # follows today's real noon altitude, so it's low in winter and high in summer. The
    # part already travelled is a soft solid line; the rest is faint dashes.
    x0, x1 = W * 0.06, W * 0.68
    doy = now.timetuple().tm_yday
    decl = -23.44 * math.cos(2 * math.pi * (doy + 10) / 365)
    noon_alt = max(15.0, min(90.0, 90 - abs(lat - decl)))
    peak = (horizon - hdr - 34 * u) * (0.25 + 0.75 * math.sin(math.radians(noon_alt)) ** 1.5)

    def path(f: float) -> tuple[float, float]:
        return x0 + (x1 - x0) * f, horizon - peak * math.sin(math.pi * f)

    frac = None
    if s.sunrise and s.sunset:
        frac = (now - s.sunrise) / (s.sunset - s.sunrise)
    # Daytime: solid up to the sun. Night (before sunrise or after sunset): all dashes,
    # showing the path the sun will take.
    done = min(max(frac, 0.0), 1.0) if frac is not None and frac <= 1.03 else 0.0
    SSm = 2                                   # draw the path supersampled, then shrink
    lay = Image.new("RGBA", (W * SSm, H * SSm), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    lw = max(2, round(2.2 * u * SSm))
    n = 160
    pts = [path(i / n) for i in range(n + 1)]
    sp = [(x * SSm, y * SSm) for x, y in pts]
    cut = round(done * n)
    if cut > 0:                               # travelled today: solid, warm
        ld.line(sp[:cut + 1], fill=(255, 236, 200, 190), width=lw, joint="curve")
    for i in range(cut, n, 4):                # still to come: short dashes
        ld.line(sp[i:min(i + 2, n) + 1], fill=(255, 255, 255, 105), width=lw, joint="curve")
    for x, y in (pts[0], pts[-1]):            # where it rises and sets
        rr = 3.2 * u * SSm
        ld.ellipse([x * SSm - rr, y * SSm - rr, x * SSm + rr, y * SSm + rr],
                   fill=(255, 240, 210, 200))
    lay = lay.resize((W, H), Image.Resampling.LANCZOS)
    img.paste(Image.alpha_composite(img.convert("RGBA"), lay).convert("RGB"))
    if frac is not None and -0.03 <= frac <= 1.03:
        sx, sy = path(done)
        g = art.sun_glow(int(150 * u))
        img.paste(g, (int(sx - g.width / 2), int(sy - g.height / 2)), g)
        # reflection on the water
        ref = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rd = ImageDraw.Draw(ref)
        for k in range(4):
            y = horizon + 8 * u + k * 12 * u
            w_ = (60 - k * 5) * u
            rd.rounded_rectangle([sx - w_, y, sx + w_, y + 4 * u], radius=2 * u,
                                 fill=(255, 210, 120, 150 - k * 14))
        img.paste(Image.alpha_composite(img.convert("RGBA"), ref).convert("RGB"))
    # shimmer lines on the water
    d = ImageDraw.Draw(img)
    for k in range(10):
        y = horizon + 10 * u + (k * 13 % 40) * u
        x = (k * 173) % W
        d.line([x, y, x + 50 * u, y], fill=tuple(int(v * 0.7) for v in bot_c), width=max(1, int(u)))
    d.line([0, horizon, W, horizon], fill=tuple(min(255, int(v * 1.1)) for v in bot_c), width=max(1, int(u)))

    # the moon, top right, in its real phase
    msz = int(190 * u)
    mx, my = int(W * 0.84), int(hdr + (horizon - hdr) * 0.42)
    if m.illumination < 0.03:      # new moon: there's nothing to see, so just a faint ring
        ring = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rr = msz * 0.32
        ImageDraw.Draw(ring).ellipse([mx - rr, my - rr, mx + rr, my + rr],
                                     outline=(255, 255, 255, 80), width=max(1, round(1.5 * u)))
        img.paste(Image.alpha_composite(img.convert("RGBA"), ring).convert("RGB"))
    else:
        moon = art.moon_phase(round(m.age_days, 1), round(m.illumination, 2), msz)
        img.paste(moon, (mx - msz // 2, my - msz // 2), moon)

    # glass cards along the bottom
    cards = [("Sunrise", _clock(s.sunrise) if s.sunrise else "--"),
             ("Sunset", _clock(s.sunset) if s.sunset else "--")]
    hrs, mins = divmod(int(s.daylight.total_seconds() // 60), 60)
    cards.append(("Daylight", f"{hrs}h {mins}m"))
    cards.append((m.name, f"{round(m.illumination * 100)}% lit"))
    nxt = min(("Full Moon", m.next_full), ("New Moon", m.next_new), key=lambda p: p[1])
    cards.append((nxt[0], nxt[1].strftime("%b %-d")))
    glass = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glass)
    n, gap = len(cards), 14 * u
    cw = (W - 2 * pad - gap * (n - 1)) / n
    y0, y1 = H - pad - 108 * u, H - pad
    for i in range(n):
        x = pad + i * (cw + gap)
        gd.rounded_rectangle([x, y0, x + cw, y1], radius=18 * u, fill=(255, 255, 255, 46),
                             outline=(255, 255, 255, 70), width=max(1, int(u)))
    img.paste(Image.alpha_composite(img.convert("RGBA"), glass).convert("RGB"))
    d = ImageDraw.Draw(img)
    for i, (label, value) in enumerate(cards):
        x = pad + i * (cw + gap) + cw / 2
        _text(d, (x, y0 + 34 * u), label, _fit(d, label, cw - 16 * u, 22 * u, 13 * u),
              (226, 234, 246), "mm")
        _text(d, (x, y0 + 74 * u), value, _fit(d, value, cw - 16 * u, 34 * u, 16 * u, bold=True),
              WHITE, "mm", bold=True)
    return img


# --- markets -----------------------------------------------------------------------

UP, DOWN = (30, 170, 90), (226, 64, 64)


def _price(v: float) -> str:
    if v >= 1000:
        return f"{v:,.0f}" if v >= 100000 else f"{v:,.2f}"
    if v >= 1:
        return f"{v:,.2f}"
    return f"{v:.4g}"


def _spark(d, pts: list[float], box, color, base: float | None = None, u: float = 1.0) -> None:
    """A small line chart of today's prices, with a dotted line at the previous close."""
    if len(pts) < 2:
        return
    if len(pts) > 40:   # average into ~40 buckets so the line reads smooth, not jittery
        k = len(pts) / 40
        pts = [sum(pts[int(i * k):max(int((i + 1) * k), int(i * k) + 1)]) /
               len(pts[int(i * k):max(int((i + 1) * k), int(i * k) + 1)]) for i in range(40)]
    x0, y0, x1, y1 = box
    lo, hi = min(pts + ([base] if base else [])), max(pts + ([base] if base else []))
    span = (hi - lo) or 1
    yv = lambda v: y1 - (v - lo) / span * (y1 - y0)  # noqa: E731
    if base:
        yb, x = yv(base), x0
        while x < x1:
            d.line([x, yb, min(x + 4 * u, x1), yb], fill=LOOK.muted if LOOK else (150, 150, 150),
                   width=max(1, int(u)))
            x += 9 * u
    xy = [(x0 + (x1 - x0) * i / (len(pts) - 1), yv(v)) for i, v in enumerate(pts)]
    d.line(xy, fill=color, width=max(2, int(3 * u)), joint="curve")


def render_markets(panel: Panel, quotes, stale: bool = False,
                   now: datetime | None = None) -> Image.Image:
    """Watchlist: symbol and name, today's sparkline, price and day change."""
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    now = now or datetime.now()
    status = "Delayed" if stale else (
        "Market open" if any(q.open_now and not q.crypto for q in quotes) else
        "Market closed" if any(not q.crypto for q in quotes) else "Live")
    top = _header(d, panel, u, panel.nearest(GREEN) if not panel.full_color else (22, 96, 70),
                  "Markets", status, pad, now=now)
    muted = LOOK.muted if LOOK else (90, 96, 110)
    n = max(1, len(quotes))
    row = min((H - top - pad / 2) / n, 120 * u)
    y = top + pad / 2
    up_c, down_c = (UP, DOWN) if panel.full_color else (panel.nearest(GREEN), panel.nearest(RED))
    for i, q in enumerate(quotes):
        cy = y + row / 2
        color = up_c if q.change >= 0 else down_c
        big = _font(min(38 * u, row * 0.42), True)
        _text(d, (pad, cy - row * 0.14), q.symbol, big, BLACK, "lm", bold=True)
        _text(d, (pad, cy + row * 0.22), q.name, _fit(d, q.name, W * 0.26, 22 * u, 12 * u),
              muted, "lm")
        _spark(d, q.points, (W * 0.34, cy - row * 0.3, W * 0.58, cy + row * 0.3), color,
               q.prev_close, u)
        price = ("$" if q.currency == "USD" else "") + _price(q.price)
        _text(d, (W * 0.8, cy), price, _fit(d, price, W * 0.2, 40 * u, 16 * u, bold=True),
              BLACK, "rm", bold=True)
        pct = f"{'+' if q.change >= 0 else '-'}{abs(q.change_pct):.2f}%"
        pf = _font(min(28 * u, row * 0.32), True)
        pw = d.textlength(pct, font=pf) + 24 * u
        bx1 = W - pad
        d.rounded_rectangle([bx1 - pw, cy - row * 0.27, bx1, cy + row * 0.27], radius=10 * u,
                            fill=color)
        _text(d, (bx1 - pw / 2, cy), pct, pf, WHITE, "mm", bold=True)
        if i < n - 1:
            d.line([pad, y + row, W - pad, y + row], fill=_rule() if LOOK else (220, 220, 220),
                   width=1)
        y += row
    if not quotes:
        _text(d, (W / 2, H / 2), "Add symbols on the settings page", _font(32 * u), muted, "mm")
    return img


# --- appearance menu (touch LCD) ---------------------------------------------------

MENU_ROWS = ("theme", "mode", "font", "planes")


def menu_zones(panel: Panel) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Tap targets as fractions of the screen: one per setting row, then Done."""
    top, row = 0.2, 0.15
    zones = [(k, (0.04, top + i * row, 0.96, top + (i + 1) * row - 0.02)) for i, k in enumerate(MENU_ROWS)]
    zones.append(("done", (0.3, 0.83, 0.7, 0.97)))
    return zones


def render_menu(panel: Panel, ap: dict) -> Image.Image:
    """Appearance menu: tap a row to step to its next choice; changes apply at once."""
    from . import theme

    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    look = LOOK or theme.DEFAULT
    pad = 24 * u
    _header(d, panel, u, look.header or (40, 48, 60), "Appearance", "Tap to change", pad)
    labels = {"theme": "Theme", "mode": "Light / dark", "font": "Font", "planes": "Plane pictures"}
    values = {
        "theme": theme.THEMES.get(ap.get("theme", "classic"), theme.THEMES["classic"])[0],
        "mode": {"light": "Light", "dark": "Dark", "auto": "Auto (sunset)"}[ap.get("mode", "light")],
        "font": theme.FONTS.get(ap.get("font") or "", "Theme's font"),
        "planes": theme.PLANES.get(ap.get("planes") or "", "Theme's choice"),
    }
    card = tuple(int(a * 0.9 + b * 0.1) for a, b in zip(look.bg, look.fg))
    for key, (fx0, fy0, fx1, fy1) in menu_zones(panel):
        box = [fx0 * W, fy0 * H, fx1 * W, fy1 * H]
        cy = (box[1] + box[3]) / 2
        if key == "done":
            d.rounded_rectangle(box, radius=18 * u, fill=look.accent_top)
            _text(d, ((box[0] + box[2]) / 2, cy), "Done", _font(34 * u, True), look.accent_fg,
                  "mm", bold=True)
            continue
        d.rounded_rectangle(box, radius=18 * u, fill=card)
        _text(d, (box[0] + pad, cy), labels[key], _font(30 * u), look.muted, "lm")
        _text(d, (box[2] - pad - 34 * u, cy), values[key], _font(34 * u, True), BLACK, "rm", bold=True)
        ax = box[2] - pad - 10 * u
        d.polygon([(ax - 12 * u, cy - 14 * u), (ax + 4 * u, cy), (ax - 12 * u, cy + 14 * u)],
                  fill=look.muted)
    return img


def next_choice(ap: dict, key: str) -> dict:
    """Step one setting to its next value (wrapping)."""
    from . import theme

    choices = {"theme": list(theme.THEMES), "mode": list(theme.MODES),
               "font": [""] + list(theme.FONTS), "planes": [""] + list(theme.PLANES)}[key]
    default = {"theme": "classic", "mode": "light"}.get(key, "")
    cur = ap.get(key, default) or ""
    i = choices.index(cur) if cur in choices else -1
    out = dict(ap)
    out[key] = choices[(i + 1) % len(choices)]
    return out


# --- clock ------------------------------------------------------------------------

def render_clock(panel: Panel, now: datetime | None = None, line: str | None = None) -> Image.Image:
    """A big clock, e.g. for quiet hours. `line` adds a small note (sunrise, temperature)."""
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    now = now or datetime.now()
    if HOME_BUTTON:
        _home(d, panel, u, 40 * u, LOOK.fg if LOOK is not None else BLACK, W - 16 * u)
    hm, ampm = now.strftime("%-I:%M"), now.strftime("%p")
    f = _fit(d, hm, W * 0.75, 260 * u, 80 * u, bold=True)
    tw = d.textlength(hm, font=f)
    af = _font(f.size * 0.3)
    x = (W - tw - d.textlength(ampm, font=af) - 12 * u) / 2
    cy = H * 0.42
    _text(d, (x, cy), hm, f, BLACK, "lm", bold=True)
    _text(d, (x + tw + 12 * u, cy + f.size * 0.28), ampm, af, panel.nearest(RED), "ls", bold=True)
    date = now.strftime("%A, %B %-d")
    _text(d, (W / 2, H * 0.74), date, _fit(d, date, W * 0.9, 48 * u, 20 * u), BLACK, "mm")
    if line:
        _text(d, (W / 2, H * 0.88), line, _fit(d, line, W * 0.9, 28 * u, 14 * u),
              LOOK.muted if LOOK is not None else panel.nearest(BLUE), "mm")
    return img


# --- sky map ----------------------------------------------------------------------

def _alt_color(panel: Panel, alt: int | None) -> RGB:
    if alt is None:
        return BLACK
    if alt < 5000:
        return panel.nearest(RED)
    if alt < 15000:
        return panel.nearest(GREEN)
    return panel.nearest(BLUE)


def render_skymap(panel: Panel, aircraft, home_lat: float, home_lon: float,
                  range_mi: float = 25, highlight: str | None = None,
                  now: datetime | None = None) -> Image.Image:
    """Radar-style map: home in the middle, north up, every plane in range as an arrow."""
    import math

    from .geo import bearing_deg, distance_mi

    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 16 * u
    now = now or datetime.now()
    planes = []
    for a in aircraft:
        if a.on_ground:
            continue
        dist = distance_mi(home_lat, home_lon, a.lat, a.lon)
        if dist <= range_mi:
            planes.append((dist, bearing_deg(home_lat, home_lon, a.lat, a.lon), a))
    planes.sort(key=lambda p: p[0])
    n = len(planes)
    top = _header(d, panel, u, BLACK, "Sky map",
                  f"{n} plane{'s' if n != 1 else ''} · {_clock(now)}", pad, h=72)

    # Map.
    R = (H - top - 2 * pad) / 2
    cx, cy = pad + R + 8 * u, top + pad + R
    thin = max(1, int(u * 1.5))
    for frac in (1 / 3, 2 / 3, 1):
        r = R * frac
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=BLACK, width=thin)
        _text(d, (cx + 4 * u, cy - r + 3 * u), f"{range_mi * frac:.0f} mi", _font(14 * u),
              BLACK, "la")
    d.line([cx, cy - R, cx, cy + R], fill=BLACK, width=1)
    d.line([cx - R, cy, cx + R, cy], fill=BLACK, width=1)
    _text(d, (cx, cy - R - 2 * u), "N", _font(18 * u), BLACK, "md", bold=True)
    hr = 7 * u  # home
    d.polygon([(cx, cy - hr), (cx + hr, cy), (cx, cy + hr), (cx - hr, cy)],
              fill=panel.nearest(YELLOW), outline=BLACK)

    for dist, brg, a in reversed(planes):  # nearest drawn last, on top
        rr = R * dist / range_mi
        px = cx + rr * math.sin(math.radians(brg))
        py = cy - rr * math.cos(math.radians(brg))
        trk = math.radians(a.track_deg or 0)
        sz = (13 if a.hex == highlight else 9) * u
        pts = [(px + sz * math.sin(trk), py - sz * math.cos(trk)),
               (px + sz * 0.6 * math.sin(trk + 2.5), py - sz * 0.6 * math.cos(trk + 2.5)),
               (px + sz * 0.6 * math.sin(trk - 2.5), py - sz * 0.6 * math.cos(trk - 2.5))]
        col = _alt_color(panel, a.altitude_ft)
        d.polygon(pts, fill=col, outline=BLACK if a.hex == highlight else col)
        if a.callsign and (dist < range_mi * 0.6 or a.hex == highlight):
            _text(d, (px + 10 * u, py + 8 * u), a.callsign.strip(), _font(13 * u), BLACK, "la")

    # Side list: nearest few, and the altitude key.
    x = cx + R + 28 * u
    room = W - x - pad
    y = top + pad
    _text(d, (x, y), "NEAREST", _font(18 * u), BLACK, "la")
    y += 30 * u
    if not planes:
        _text(d, (x, y + 10 * u), "Nothing in range", _font(24 * u), BLACK, "la")
    for dist, brg, a in planes[:6]:
        name = (a.callsign or a.hex).strip()
        alt = f"{a.altitude_ft:,} ft" if a.altitude_ft else ""
        col = _alt_color(panel, a.altitude_ft)
        d.rectangle([x, y + 6 * u, x + 10 * u, y + 16 * u], fill=col)
        _text(d, (x + 18 * u, y), name, _fit(d, name, room * 0.5, 22 * u, 12 * u), BLACK, "la",
              bold=a.hex == highlight)
        _text(d, (x + room, y), f"{dist:.1f} mi {_compass(brg)}", _font(18 * u), BLACK, "ra")
        _text(d, (x + 18 * u, y + 24 * u), alt, _font(16 * u), BLACK, "la")
        y += 50 * u
    ky = H - pad - 18 * u
    kx = x
    for label, alt in (("< 5k ft", 1000), ("< 15k", 9000), ("higher", 30000)):
        d.rectangle([kx, ky - 5 * u, kx + 10 * u, ky + 5 * u], fill=_alt_color(panel, alt))
        _text(d, (kx + 14 * u, ky), label, _font(15 * u), BLACK, "lm")
        kx += d.textlength(label, font=_font(15 * u)) + 32 * u
    return img
