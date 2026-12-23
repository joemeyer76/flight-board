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

from . import silhouette, theme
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

# Touch LCD header buttons share their positions with the tap areas.
HOME_BUTTON = False
PLANE_STYLE = "color"   # LCD plane art: "color" or "blueprint" (set from config)
BUTTON = 46             # icon box size, in 480-px-high units
BUTTON_GAP = 16


# --- helpers -----------------------------------------------------------------

def _qr(img: Image.Image, data: str, box: tuple[float, float, float, float]) -> bool:
    """Draw a black-on-white QR code centered in box. False if qrcode isn't installed."""
    try:
        import qrcode
    except ImportError:
        return False
    q = qrcode.QRCode(border=4 if box[2]-box[0]>150 else 1, error_correction=qrcode.constants.ERROR_CORRECT_L)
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
FONT_PACK = Path(__file__).parent / "data" / "fonts"
STATIC_FONTS = {
    "atkinson": ("atkinsonhyperlegible", "AtkinsonHyperlegible"),
    "plex-condensed": ("ibmplexsanscondensed", "IBMPlexSansCondensed"),
    "poppins": ("poppins", "Poppins"),
}
VARIABLE_FONTS = {
    "plex-sans": "ibmplexsans/IBMPlexSans[wdth,wght].ttf",
    "source-sans": "sourcesans3/SourceSans3[wght].ttf",
    "dm-sans": "dmsans/DMSans[opsz,wght].ttf",
}
LOOK = None   # theme.Look for the LCD, set by the app; None = built-in classic look


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    scale = LOOK.text_scale if LOOK else 1.0
    return _font_of(max(int(size * scale), 8), bold, LOOK.font if LOOK else "inter")


def _is_bold(font) -> bool:
    if getattr(font, "_flightboard_bold", False):
        return True
    p = getattr(font, "path", None)
    return bool(p) and (p == BOLD or p in {v[1] for v in FAMILIES.values()})


@lru_cache(maxsize=512)
def _font_of(size: int, bold: bool, family: str) -> ImageFont.FreeTypeFont:
    if family in STATIC_FONTS:
        folder, name = STATIC_FONTS[family]
        weight = "Bold" if bold else "Regular"
        font = ImageFont.truetype(str(FONT_PACK / folder / f"{name}-{weight}.ttf"), size)
        font._flightboard_bold = bold
        return font
    if family in VARIABLE_FONTS:
        font = ImageFont.truetype(str(FONT_PACK / VARIABLE_FONTS[family]), size)
        axes = font.get_variation_axes()
        weight = 700 if bold else 400
        font.set_variation_by_axes([weight if axis["name"] == b"Weight" else axis["default"]
                                    for axis in axes])
        font._flightboard_bold = bold
        return font
    if family in FAMILIES and Path(FAMILIES[family][bold]).exists():
        return ImageFont.truetype(FAMILIES[family][bold], size)
    path = BOLD if bold else REGULAR
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _fit(d: ImageDraw.ImageDraw, text: str, max_w: float, size: float, min_size: float = 12,
         bold: bool = False):
    """Largest font ≤ size whose text fits in max_w."""
    scale = LOOK.text_scale if LOOK else 1.0
    family = LOOK.font if LOOK else "inter"
    size, min_size = max(8, int(size * scale)), max(8, int(min_size * scale))
    while size > min_size:
        f = _font_of(size, bold, family)
        if d.textlength(text, font=f) + (2 * _stroke(f) if bold and not _is_bold(f) else 0) <= max_w:
            return f
        size -= 2
    return _font_of(min_size, bold, family)


def _stroke(font: ImageFont.FreeTypeFont) -> int:
    return max(1, round(font.size / 48))  # thicker strokes fill the letter holes on e-ink


def _text(d: ImageDraw.ImageDraw, xy, text: str, font, fill, anchor="la", bold=False) -> None:
    """Draw text. Bold uses the real bold face if there is one, else a same-color stroke."""
    if LOOK is not None and fill == BLACK:
        fill = LOOK.fg
    if bold and not _is_bold(font):
        candidate = _font_of(font.size, True, LOOK.font if LOOK else "inter")
        if _is_bold(candidate):
            font = candidate
    sw = _stroke(font) if bold and not _is_bold(font) else 0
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


H24 = METRIC = False

def _clock(t: datetime) -> str:
    if H24:
        return t.strftime("%H:%M")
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
    """Pixel ranges of the header buttons, from the right edge inward."""
    u = panel.height / 480
    pad = 24 * u if pad is None else pad
    s = BUTTON * u
    right = panel.width - pad * 0.6
    buttons = {}
    for name in (("home", "gear", "mode") if panel.full_color else ("home",)):
        buttons[name] = (right - s, right)
        right -= s + BUTTON_GAP * u
    return buttons


def button_zones(panel: Panel) -> dict[str, tuple[float, float, float, float]]:
    """Tap areas (fractions of width and height: x0, y0, x1, y1) for the header buttons.

    Split each gap at its midpoint. The areas also cover the tighter sky-map header.
    """
    W, H = panel.width, panel.height
    u = H / 480
    buttons = list(reversed(header_buttons(panel).items()))
    edges = [max(0.0, (buttons[0][1][0] - 14 * u) / W)]
    edges.extend((left[1] + right[0]) / (2 * W)
                 for (_, left), (_, right) in zip(buttons, buttons[1:]))
    edges.append(1.0)
    y1 = min(1.0, (96 + 14) * u / H)        # the tallest header plus a margin
    return {name: (edges[i], 0.0, edges[i + 1], y1) for i, (name, _) in enumerate(buttons)}


def _home(d, panel: Panel, u: float, cy: float, fg: RGB, right_edge: float) -> float:
    """A small house icon, ending at right_edge. Returns its left x."""
    s = BUTTON * u
    x1, x0 = right_edge, right_edge - s
    y0, y1 = cy - s / 2, cy + s / 2
    mx = (x0 + x1) / 2
    d.polygon([(mx, y0 + 9 * u), (x0 + 8 * u, cy), (x1 - 8 * u, cy)], fill=fg)    # roof
    d.rectangle([x0 + 13 * u, cy, x1 - 13 * u, y1 - 9 * u], fill=fg)              # walls
    return x0


def _gear(d, panel: Panel, u: float, cy: float, fg: RGB, right_edge: float) -> float:
    """A gear icon, ending at right_edge. Returns its left x."""
    import math

    s = BUTTON * u
    x1, x0 = right_edge, right_edge - s
    cx = (x0 + x1) / 2
    bg = d._image.getpixel((int(cx), int(cy)))
    ro, ri = 14 * u, 10.5 * u
    pts = []
    for i in range(16):
        a0 = math.pi * 2 * i / 16
        r = ro if i % 2 == 0 else ri
        for da in (-0.13, 0.13):
            pts.append((cx + r * math.cos(a0 + da), cy + r * math.sin(a0 + da)))
    d.polygon(pts, fill=fg)
    d.ellipse([cx - 4.5 * u, cy - 4.5 * u, cx + 4.5 * u, cy + 4.5 * u], fill=bg)
    return x0


def _mode_icon(d, u: float, cy: float, fg: RGB, box: tuple[float, float]) -> None:
    """Show the sun or moon for the mode the tap will switch to."""
    import math

    x0, x1 = box
    cx = (x0 + x1) / 2
    if LOOK is not None and LOOK.dark:
        lw = max(2, int(3 * u))
        r = 7 * u
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fg)
        for i in range(8):
            a = i * math.pi / 4
            dx, dy = math.cos(a) * u, math.sin(a) * u
            d.line([(cx + 10 * dx, cy + 10 * dy), (cx + 15 * dx, cy + 15 * dy)], fill=fg, width=lw)
    else:
        size = round(25 * u)
        mask = Image.new("L", (size, size))
        moon = ImageDraw.Draw(mask)
        moon.ellipse([0, 0, size - 1, size - 1], fill=255)
        moon.ellipse([round(8 * u), -round(4 * u), size + round(5 * u), size - round(6 * u)], fill=0)
        d._image.paste(fg, (round(cx - size / 2), round(cy - size / 2)), mask)


def _draw_header_buttons(d, panel: Panel, u: float, cy: float, fg: RGB, pad: float) -> float:
    """Draw the touch controls and return the right edge available for text."""
    if not HOME_BUTTON:
        return panel.width
    buttons = header_buttons(panel, pad)
    left = _home(d, panel, u, cy, fg, buttons["home"][1])
    if panel.full_color:
        _gear(d, panel, u, cy, fg, buttons["gear"][1])
        _mode_icon(d, u, cy, fg, buttons["mode"])
        left = buttons["mode"][0]
    return left - 4 * u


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
    W = _draw_header_buttons(d, panel, u, h / 2, fg, pad)
    lf = _fit(d, left, W * 0.55, 60 * u, 30 * u, bold=True)
    _text(d, (pad, h / 2), left, lf, fg, "lm", bold=True)
    if right:
        room = W - 2 * pad - d.textlength(left, font=lf) - 30 * u
        _text(d, (W - pad, h / 2), right, _fit(d, right, room, 40 * u, 16 * u), fg, "rm")
    return h


# --- overhead plane ------------------------------------------------------------

def _model_art(d, pic: Image.Image, box, bounds, model: str) -> None:
    """Letter the transparent space above the aircraft, then lay the art over it."""
    u = d._image.height / 480
    left, right = bounds
    x0, y0, x1, y1 = box
    px, py = int((x0 + x1 - pic.width) / 2), int((y0 + y1 - pic.height) / 2)
    color = (LOOK or theme.DEFAULT).ink
    baseline = round(146 * u)
    # Measure the silhouette at title height, ignoring faint antialiased edges.
    bottom = baseline - py
    span = None
    if bottom > 0:
        alpha = pic.getchannel("A").crop((0, 0, pic.width, bottom))
        span = alpha.point(lambda a: 255 if a >= 96 else 0).getbbox()
    start, end = (px + span[0], px + span[2]) if span else (right, right)
    room = start - left
    tx = left
    text = model
    min_room = 0.58 * (right - left)
    width = min(right - left, max(room + 14 * u, min_room))
    font = _fit(d, model, width, 46 * u, 18 * u, True)

    if room < min_room or d.textlength(model, font=font) > width:
        # Let broad wings and rotors graze the bottom of the title.
        font = _fit(d, model, right - left, 37 * u, 12 * u, True)
        if d.textlength(text, font=font) > right - left:
            # Unusually long manufacturer strings can arrive from the data feed.
            while text and d.textlength(text + "…", font=font) > right - left:
                text = text[:-1]
            text += "…"
        overlap = round(font.size * 0.23)
        baseline = min(baseline, max(round(134 * u), py + overlap))
        art_top = baseline - overlap
        if pic.height > y1 - art_top:
            pic = pic.copy()
            pic.thumbnail((pic.width, int(y1 - art_top)), Image.Resampling.LANCZOS)
            px = int((x0 + x1 - pic.width) / 2)
        py = max(py, art_top)
    elif span:
        # Set the name as one continuous line. A narrow tail can cross the
        # space before a short variant, or partially cover the last letter.
        gap = room - d.textlength(text, font=font)
        if gap < font.size:
            overlap = 0.65 * d.textlength(text[-1], font=font)
            tx += max(0, gap + overlap)
        prefix = model.rpartition(" ")[0]
        if prefix and end - start < 0.16 * (right - left):
            full = _fit(d, model, right - left, 46 * u, 18 * u, True)
            offset = end - 0.15 * full.size - d.textlength(prefix + " ", font=full)
            if left <= offset <= left + full.size * 1.2 and offset + d.textlength(model, font=full) <= right:
                font, tx = full, offset

    _text(d, (tx, baseline), text, font, color, "ls", bold=True)
    d._image.paste(pic, (px, py), pic)


def _plane(d, panel: Panel, f: Flight, box, fill, style: str | None = None, *,
           max_scale: float = 1.0, title_bounds: tuple[float, float] | None = None) -> bool:
    """Draw the plane and report whether the artwork includes the card's model title."""
    from . import planeart

    from .aircraft import TYPES
    known = (f.aircraft_type or "").upper() in TYPES
    path = planeart.pick(f.aircraft_type, f.callsign, f.registration)
    if not panel.full_color:
        kind = f.kind if known or planeart.available(path) else "ufo"
        silhouette.draw(d, kind, box, fill)
        return False
    from . import art, ufo

    x0, y0, x1, y1 = box
    w = int(min(x1 - x0, (y1 - y0) * 100 / 42))
    style = style or (LOOK.planes if LOOK else PLANE_STYLE)
    if style == "color" and path:
        name = (f.aircraft_name or "").strip()
        if name.casefold() == (f.aircraft_type or "").strip().casefold():
            name = ""
        if title_bounds and not name:
            name = planeart.model_name(path)
        pic = planeart.image(path, int(x1 - x0), int(y1 - y0),
                             hide_label=bool(name), max_scale=max_scale)
        if pic is not None:
            if title_bounds and name:
                _model_art(d, pic, box, title_bounds, name)
                return True
            d._image.paste(pic, (int((x0 + x1 - pic.width) / 2),
                                 int((y0 + y1 - pic.height) / 2)), pic)
            return False
    if (path or not known) and (style == "color" or not planeart.available(path)):
        if ufo.draw(d._image, box, max_scale=max_scale):
            return False
    pic = art.plane(f.kind, art.livery(f.callsign), max(w, 20), f.aircraft_type,
                    "blueprint" if style == "line" else style, (f.callsign or "")[:3].upper())
    if style == "line":   # the drawing's lines in the theme's ink, straight on the card
        ink = Image.new("RGBA", pic.size, (LOOK.ink if LOOK else (20, 40, 80)) + (255,))
        ink.putalpha(pic.getchannel("A"))
        pic = ink
        if title_bounds and f.aircraft_name:
            _model_art(d, pic, box, title_bounds, f.aircraft_name)
            return True
    px, py = int((x0 + x1 - pic.width) / 2), int((y0 + y1 - pic.height) / 2)
    if style == "blueprint":   # blue drafting paper behind the drawing
        m = 10
        paper = art.blueprint_panel((pic.width + 2 * m, pic.height + 2 * m))
        mask = Image.new("L", paper.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, *paper.size], radius=14, fill=255)
        d._image.paste(paper, (px - m, py - m), mask)
    d._image.paste(pic, (px, py), pic)
    return False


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
        sub = _unpublished_route(d._image)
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


def _altitude(f: Flight) -> str | None:
    if f.altitude_ft is None:
        return None
    if METRIC:
        return f"{round(f.altitude_ft * .3048):,} m"
    return f"{f.altitude_ft:,} ft"


def _stats(f: Flight) -> list[tuple[str, str]]:
    if METRIC:
        rows = [
            ("ALTITUDE", _altitude(f)),
            ("SPEED",f"{round(f.speed_kt*1.852)} km/h" if f.speed_kt is not None else None),
            ("DISTANCE",f"{f.distance_mi*1.609344:.1f} km {_compass(f.bearing_deg)}".strip() if f.distance_mi is not None else None)]
        return [(k,v) for k,v in rows if v]
    rows = [
        ("ALTITUDE", _altitude(f)),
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


def _unpublished_route(img: Image.Image) -> str:
    from . import ufo

    if ufo.LIGHTS in img.info:
        return f"destination: {(LOOK or theme.DEFAULT).ufo_route}"
    return "No published route"


def _flight_scene(panel: Panel, f: Flight, now: datetime, live_hint: str | None,
                  seen_at: datetime | None, page: tuple[int, int] | None,
                  planes_today: int | None) -> Image.Image:
    """Keep the same LCD layout for live, just-passed and earlier flights."""
    from . import art, ufo

    look = LOOK or theme.DEFAULT
    W, H = panel.width, panel.height
    u = H / 480
    pad = 24 * u

    def tint(amount):
        return tuple(round(a * (1 - amount) + b * amount)
                     for a, b in zip(look.bg, look.accent_top))

    img = art.vgradient((W, H), look.bg, tint(0.22 if look.dark else 0.13)).convert("RGB")
    d = ImageDraw.Draw(img)
    right = _draw_header_buttons(d, panel, u, 38 * u, look.fg, pad)
    _text(d, (pad, 38 * u), "in the air", _fit(d, "in the air", right / 2, 38 * u, 20 * u, True),
          look.fg, "lm", bold=True)
    _text(d, (right - 13 * u, 38 * u), _clock(now), _font(20 * u), look.muted, "rm")
    d.line((pad, 85 * u, W - pad, 85 * u), fill=_rule())

    x = W * 0.598
    room = W - x - pad
    if seen_at is None:
        stats = _stats(f)
        hint = live_hint if live_hint is not None else ("live · swipe up for history" if HOME_BUTTON else "")
    else:
        hint = "swipe up for older · down for newer" if page else "swipe up for history"
        if not HOME_BUTTON:
            hint = ""
        seen = _clock(seen_at)
        if seen_at.date() != now.date():
            seen = f"{seen_at:%a} {seen}"
        stats = [("last altitude", _altitude(f) or "--"), ("seen at", seen)]
        if page:
            stats.append(("history", f"{page[0]} of {page[1]}"))
        elif planes_today is not None:
            stats.append(("planes today", f"{planes_today:,}"))

    # Inset both axes equally around the original center, including the upscale cap.
    scale = 0.90 if seen_at is not None else 1.0
    art_bottom = H - (148 if hint else 129) * u
    left, top, right = 14 * u, 91 * u, x - 17 * u
    dx, dy = (right - left) * (1 - scale) / 2, (art_bottom - top) * (1 - scale) / 2
    titled = _plane(d, panel, f, (left + dx, top + dy, right - dx, art_bottom - dy), look.fg,
                    max_scale=1.34 * scale, title_bounds=(pad, right))
    is_ufo = ufo.LIGHTS in img.info
    if hint:
        _text(d, (pad, H - 133 * u), hint, _fit(d, hint, x - pad - 17 * u, 15 * u, 11 * u),
              look.muted, "lm")

    def line(y, value, size, minimum, color, bold=False):
        if value:
            _text(d, (x, y * u), value, _fit(d, value, room, size * u, minimum * u, bold),
                  color, "la", bold=bold)

    if seen_at is None:
        line(106, "overhead now", 17, 11, look.muted)
    else:
        status = "earlier flight" if page else ("just passed" if planes_today is not None else "last seen")
        line(101, status, 21, 14, look.ink, True)
    identifier = f.callsign or ("UFO" if is_ufo else f.hex.upper()) or "Unknown"
    line(134, identifier, 43, 19, look.fg, True)
    line(194, f.airline or ("unidentified aircraft" if is_ufo and not f.aircraft_type else ""),
         19, 11, look.muted)
    route = " to ".join(code for code in (f.origin, f.destination) if code)
    route_y = 232
    label = route or _unpublished_route(img)
    if not route and d.textlength(label, font=_font(16 * u, True)) > room:
        from textwrap import wrap

        lines = wrap(label, width=(len(label) + 1) // 2, max_lines=3, placeholder="…")
        for part in lines[:-1]:
            line(route_y, part, 20, 9, look.fg, True)
            route_y += 25
        label = lines[-1]
    line(route_y, label, 27 if route_y == 232 else 21, 9, look.fg, True)
    cities = " to ".join(city for city in (f.origin_city, f.destination_city) if city) if route else ""
    line(274, cities, 17, 11, look.muted)
    if not titled:
        line(304 if cities else max(274, route_y + 30), f.aircraft_name or f.aircraft_type, 17, 11, look.muted)

    if stats:
        band_top = H - 119 * u
        band = tint(0.37 if look.dark else 0.18)
        d.rounded_rectangle((pad, band_top, W - pad, H - pad), radius=16 * u, fill=band)
        col = (W - 2 * pad) / len(stats)
        for index, (label, value) in enumerate(stats):
            sx = pad + index * col
            if index:
                d.line((sx, band_top + 17 * u, sx, H - pad - 16 * u), fill=_rule())
            _text(d, (sx + 22 * u, band_top + 22 * u), label.lower(), _font(16 * u), look.fg, "lm")
            _text(d, (sx + 22 * u, band_top + 56 * u), value,
                  _fit(d, value, col - 44 * u, 31 * u, 15 * u, True), look.fg, "lm", bold=True)
    return img


def render_flight(panel: Panel, f: Flight, now: datetime | None = None,
                  seen_at: datetime | None = None,
                  page: tuple[int, int] | None = None, *,
                  live_hint: str | None = None, planes_today: int | None = None) -> Image.Image:
    """With seen_at, show a past sighting with its history position or the day's count."""
    if panel.full_color:
        return _flight_scene(panel, f, now or datetime.now(), live_hint, seen_at, page, planes_today)
    rows = None
    now_day = lambda n: (n or datetime.now()).date()   # noqa: E731
    if seen_at is not None:
        rows = [("ALTITUDE", _altitude(f) or "--"),
                ("SEEN AT", _clock(seen_at) if seen_at.date() == now_day(now)
                 else f"{seen_at:%a} {_clock(seen_at)}"),
                ("EARLIER", f"{page[0]} of {page[1]}" if page else "")]
        rows = [(k, v) for k, v in rows if v]
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    now = now or datetime.now()
    band = airline_color(panel, f.callsign)
    top = _header(d, panel, u, band, f.callsign or f.hex.upper(),
                  ("Earlier · " + _clock(seen_at)) if seen_at else f.airline, pad, h=84,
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
        hint = "Swipe up for older · down for newer" if page else "Last seen " + _clock(seen_at)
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
    top = _header(d, panel, u, BLACK, "in the air", now.strftime("%a %b %-d"), pad, now=now)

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
        return f"{seen.origin} to {seen.destination}"
    return None


def _summary_scene(panel: Panel, s: Summary, now: datetime,
                   setup_url: str | None) -> Image.Image:
    """LCD In the Air screen with the last plane overhead and today's count."""
    from . import art
    from .aircraft import describe

    W, H = panel.width, panel.height
    u = H / 480
    pad = 24 * u
    img = art.vgradient((W, H), SCENE_TOP, SCENE_BOT).convert("RGB")
    d = ImageDraw.Draw(img)
    _header(d, panel, u, None, "in the air", now.strftime("%a %b %-d"), pad, now=now)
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
                   aircraft_name=name, kind=kind, registration=last.registration)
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
            route_label = _unpublished_route(img)
            _text(d, (tx, y + 4 * u), route_label, _fit(d, route_label, room,
                  22 * u, 13 * u), SCENE_SOFT, "la")
        y += 44 * u
        when = datetime.fromtimestamp(last.t).strftime("%-I:%M %p") if last.t else ""
        sub = " · ".join(v for v in (name or last.aircraft_type, f"seen at {when}" if when else "")
                         if v)
        _text(d, (tx, y), sub, _fit(d, sub, room, 18 * u, 11 * u), SCENE_DIM, "la")

    # The band: today's count, the next two planes, and the settings code.
    glass = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glass).rounded_rectangle([pad, band_y, W - pad, H - pad], radius=16 * u,
                                            fill=(8, 35, 75, 112))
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
    top = _header(d, panel, u, panel.nearest(RED), "offline", _clock(now), pad)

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
    hint = "Check the receiver and readsb service" if reason=="Receiver unavailable" else "Check the Wi-Fi and internet connection"
    _text(d, (W / 2, H - strip_h / 2), hint, _fit(d, hint, W - 2 * pad, 28 * u, 12 * u),
          sfg, "mm")
    return img


# --- Wi-Fi setup ----------------------------------------------------------------

def setup_wifi_zone(panel: Panel) -> tuple[float, float, float, float] | None:
    """The direct Wi-Fi shortcut is only available on a touch LCD."""
    return (0.64, 0.88, 0.98, 0.98) if HOME_BUTTON and panel.full_color else None


def render_setup(panel: Panel, ssid: str, url: str, now: datetime | None = None,
                 bluetooth: str | None = None, password: str = "", pin: str = "") -> Image.Image:
    """Shown while the board runs its own setup hotspot (no known Wi-Fi in range).

    With `bluetooth` (the board's BerryLan name), a second way in is listed underneath.
    """
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    now = now or datetime.now()
    top = _header(d, panel, u, panel.nearest(BLUE), "wi-fi setup", _clock(now), pad)

    shortcut = setup_wifi_zone(panel)
    bottom = 0.815 * H if shortcut else H
    qr = min(bottom - top - 2 * pad, W * 0.34)
    qx = W - pad - qr
    qy = top + (bottom - top - qr) / 2
    has_qr = _qr(img, (f"WIFI:T:WPA;S:{ssid};P:{password};;" if password else f"WIFI:T:nopass;S:{ssid};;"), (qx, qy, qx + qr, qy + qr))
    room = (qx - 2 * pad) if has_qr else W - 2 * pad

    y = top + pad + 10 * u
    _text(d, (pad, y), "Can't find a known Wi-Fi network", _fit(d, "Can't find a known Wi-Fi "
          "network", room, 34 * u, 16 * u, bold=True), BLACK, "la", bold=True)
    steps = [("1", "On your phone, join the Wi-Fi network"), ("", ssid + (" / " + password if password else "")),
             ("2", "Open this page in a browser"), ("", url),
             ("3", f"Enter {pin} and pick your Wi-Fi" if pin else "Pick your home network")]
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
    if shortcut:
        from . import theme

        look = LOOK or theme.DEFAULT
        x0, y0, x1, y1 = shortcut
        box = (x0 * W, y0 * H, x1 * W, y1 * H)
        d.rounded_rectangle(box, radius=12 * u, fill=look.accent_top)
        _text(d, (W * (x0 + x1) / 2, H * (y0 + y1) / 2), "Choose Wi-Fi",
              _font(26 * u, True), look.accent_fg, "mm", bold=True)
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


SKY_GRADIENTS = {
    "day": ((15, 29, 55), (39, 91, 120)),
    "night": ((10, 15, 33), (32, 48, 85)),
    "cloud": ((23, 32, 48), (66, 88, 103)),
    "rain": ((15, 29, 47), (39, 69, 89)),
    "storm": ((21, 19, 41), (62, 53, 88)),
    "snow": ((20, 33, 52), (65, 93, 119)),
}
SKY_INK = (245, 249, 255)
SKY_MUTED = (188, 207, 223)
SKY_COOL = (128, 221, 248)
SKY_WARM = (255, 200, 121)


def _sky_backdrop(w, now: datetime) -> tuple[RGB, RGB]:
    is_night = w.sky in {"moon", "partly_night"} or not (6 <= now.hour < 18)
    key = w.sky if w.sky in SKY_GRADIENTS else "cloud" if w.sky == "fog" else "day"
    if is_night and key in {"day", "cloud"}:
        key = "night"
    return SKY_GRADIENTS[key]


def _sky_panel(d, box, u):
    d.rounded_rectangle(box, radius=17 * u, fill=(20, 35, 57), outline=(71, 98, 120),
                        width=max(1, round(u)))


def _sky_header(d, panel, u, title, now, pad):
    right = _draw_header_buttons(d, panel, u, 38 * u, SKY_INK, pad)
    _text(d, (pad, 38 * u), title, _fit(d, title, right * .58, 36 * u, 20 * u, True),
          SKY_INK, "lm", bold=True)
    _text(d, (right - 13 * u, 38 * u), _clock(now), _font(19 * u), SKY_MUTED, "rm")


def _forecast_icon(d, kind, cx, cy, size):
    """Clean two-tone forecast symbols in a common, normalized grid."""
    from math import cos, sin, tau

    u = size / 48
    lw = max(1, round(2.4 * u))

    def box(x, y, r):
        return (cx + (x - r) * u, cy + (y - r) * u, cx + (x + r) * u, cy + (y + r) * u)

    def line(points, color):
        d.line([(cx + x * u, cy + y * u) for x, y in points], fill=color, width=lw, joint="curve")

    if kind in {"sun", "partly"}:
        x, y = (-8, -8) if kind == "partly" else (0, 0)
        d.ellipse(box(x, y, 9), fill=SKY_WARM)
        for i in range(8):
            angle = tau * i / 8
            line([(x + r * cos(angle), y + r * sin(angle)) for r in (13, 17)], SKY_WARM)
        if kind == "sun":
            return
    if kind in {"moon", "partly_night"}:
        x, y = (-6, -7) if kind == "partly_night" else (0, 0)
        # A single filled crescent has no background-color dependency.
        points = [(x + 14 * cos(-1 - 4.3 * i / 24), y + 14 * sin(-1 - 4.3 * i / 24))
                  for i in range(25)]
        for i in range(1, 16):
            t = i / 16
            points.append((x + 7 - 47 * t * (1 - t), y + 12 * (1 - 2 * t)))
        d.polygon([(cx + px * u, cy + py * u) for px, py in points], fill=SKY_COOL)
        if kind == "moon":
            return

    low = kind in {"partly", "partly_night"}
    y = 7 if low else (-5 if kind in {"rain", "snow", "storm", "fog"} else 0)
    cloud = (214, 229, 241)
    d.rounded_rectangle((cx - 17 * u, cy + (y - 4) * u, cx + 18 * u, cy + (y + 8) * u),
                        radius=6 * u, fill=cloud)
    d.ellipse(box(-5, y - 4, 8), fill=cloud)
    d.ellipse(box(6, y - 3, 7), fill=cloud)
    if kind == "storm":
        d.polygon([(cx + x * u, cy + yy * u) for x, yy in ((1, 2), (-6, 13), (0, 13),
                  (-2, 21), (8, 10), (2, 10), (5, 2))], fill=SKY_WARM)
    elif kind in {"rain", "snow"}:
        for x in (-10, 0, 10):
            if kind == "rain":
                line([(x + 2, 10), (x - 1, 17)], SKY_COOL)
            else:
                d.ellipse(box(x, 14, 2), fill=SKY_COOL)
    elif kind == "fog":
        for yy in (9, 15):
            line([(-13, yy), (13, yy)], SKY_COOL)


def _weather_scene(panel, w, now):
    from . import art

    W, H = panel.width, panel.height
    u = H / 480
    pad = 24 * u
    img = art.vgradient((W, H), *_sky_backdrop(w, now)).convert("RGB")
    d = ImageDraw.Draw(img)
    _sky_header(d, panel, u, "weather", now, pad)

    split = W * 0.39
    _text(d, (pad, 109 * u), (w.place or "local forecast").lower(),
          _fit(d, (w.place or "local forecast").lower(), split - pad - 10 * u, 21 * u, 12 * u),
          SKY_MUTED, "lm")
    _text(d, (pad, 171 * u), _deg(w.temp),
          _fit(d, _deg(w.temp), split * .63, 69 * u, 32 * u, True), SKY_INK, "lm", bold=True)
    _forecast_icon(d, w.sky, split * .83, 169 * u, 67 * u)
    _text(d, (pad, 231 * u), w.text,
          _fit(d, w.text, split - pad - 8 * u, 22 * u, 11 * u, True), SKY_INK, "lm", bold=True)
    high_low = f"high {_deg(w.high)}  ·  low {_deg(w.low)}" if w.high is not None else f"low {_deg(w.low)}"
    _text(d, (pad, 266 * u), high_low, _font(17 * u), SKY_MUTED, "lm")
    outlook = f"precipitation {w.rain}%"
    _text(d, (pad, 296 * u), outlook, _font(15 * u), SKY_COOL, "lm")
    if w.wind:
        _text(d, (pad, 321 * u), f"wind {w.wind}",
              _fit(d, f"wind {w.wind}", split - pad - 8 * u, 15 * u, 10 * u), SKY_MUTED, "lm")

    x0, x1 = split + 6 * u, W - pad
    _sky_panel(d, (x0, 87 * u, x1, 323 * u), u)
    _text(d, (x0 + 17 * u, 108 * u), "next hours", _font(19 * u, True), SKY_INK, "lm", bold=True)
    hours = w.hours[:6]
    if hours:
        col = (x1 - x0 - 18 * u) / len(hours)
        lo, hi = min(h.temp for h in hours), max(h.temp for h in hours)
        points = [(x0 + 9 * u + (i + .5) * col,
                   (215 - 36 * (h.temp - lo) / max(hi - lo, 5)) * u) for i, h in enumerate(hours)]
        if len(points) > 1:
            d.line(points, fill=SKY_WARM, width=max(2, round(2.5 * u)), joint="curve")
        for i, (h, (x, y)) in enumerate(zip(hours, points)):
            _forecast_icon(d, h.sky, x, 147 * u, 29 * u)
            dot = 3 * u
            d.ellipse((x - dot, y - dot, x + dot, y + dot), fill=SKY_WARM)
            _text(d, (x, y + 20 * u), _deg(h.temp), _font(16 * u, True), SKY_INK, "mm", bold=True)
            label = "now" if i == 0 else h.time.strftime("%-I%p").lower()
            _text(d, (x, 262 * u), label, _font(15 * u), SKY_MUTED, "mm")
            _text(d, (x, 290 * u), f"{h.rain}%", _font(13 * u), SKY_COOL, "mm")
        _text(d, (x1 - 14 * u, 310 * u), "precipitation", _font(10 * u), SKY_MUTED, "rm")
    else:
        _text(d, (x0 + 17 * u, 175 * u), "hourly outlook unavailable", _font(16 * u), SKY_MUTED, "lm")

    _sky_panel(d, (pad, 342 * u, W - pad, H - pad), u)
    days = w.days[:5]
    if days:
        col = (W - 2 * pad) / len(days)
        for i, day in enumerate(days):
            left = pad + col * i
            x = left + col / 2
            if i:
                d.line((left, 358 * u, left, H - pad - 13 * u), fill=(71, 98, 120))
            label = "today" if i == 0 and day.name != "Tonight" else day.name.lower()
            _text(d, (x, 362 * u), label, _font(15 * u, True), SKY_INK, "mm", bold=True)
            _forecast_icon(d, day.sky, x, 392 * u, 35 * u)
            high, low = _deg(day.high), _deg(day.low)
            _text(d, (x - 6 * u, 423 * u), high, _font(18 * u, True), SKY_WARM, "rm", bold=True)
            _text(d, (x + 6 * u, 423 * u), low, _font(16 * u), SKY_MUTED, "lm")
            _text(d, (x, 443 * u), f"{day.rain}%", _font(11 * u), SKY_COOL, "mm")
    else:
        _text(d, (pad + 17 * u, 397 * u), "daily outlook unavailable", _font(16 * u), SKY_MUTED, "lm")
    return img


def render_weather(panel: Panel, w, now: datetime | None = None) -> Image.Image:
    """Render a weather dashboard on LCD and a flat forecast on e-ink."""
    now = now or datetime.now()
    if panel.full_color:
        return _weather_scene(panel, w, now)
    img, d, u = _canvas(panel)
    W, H = panel.width, panel.height
    pad = 24 * u
    wide = panel.aspect > 2.2
    fg = dim = lo_c = BLACK
    hi_c, rain_c = panel.nearest(RED), panel.nearest(BLUE)
    top = _header(d, panel, u, panel.nearest(BLUE), (w.place or "weather").lower(),
                  f"{now.strftime('%a %b %-d')} · {_clock(now)}", pad)
    thin = max(1, int(2 * u))

    left_w = W * (0.3 if wide else 0.4)
    body_h = H - top
    x0, x1 = left_w + pad, W - pad
    mid = top + body_h * 0.5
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
    d.line([left_w, top + pad, left_w, H - pad], fill=BLACK, width=thin)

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
                _text(d, (cx, top + 164 * u), f"{h.rain}%", _font(18 * u), rain_c, "mm")
    d.line([x0, mid, x1, mid], fill=BLACK, width=thin)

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
        return _sun_moon_scene(panel, s, m, now, lat, lon)
    top = _header(d, panel, u, BLACK, "sun & moon", now.strftime("%a %b %-d"), pad, now=now)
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


def _sun_moon_scene(panel: Panel, s, m, now: datetime, lat: float, lon: float) -> Image.Image:
    """Solar path and lunar phase with the same visual treatment as the forecast."""
    import math
    from datetime import timedelta

    from . import art, astro

    W, H = panel.width, panel.height
    u, pad = H / 480, H / 20
    has_arc = bool(s.sunrise and s.sunset and s.sunset > s.sunrise)
    doy = now.timetuple().tm_yday
    declination = -23.44 * math.cos(math.tau * (doy + 10) / 365)
    up = s.sunrise <= now < s.sunset if has_arc else lat * declination > 0
    daylight = s.daylight.total_seconds() if has_arc else (24 * 3600 if up else 0)
    event_label = "next sunset" if up else "next sunrise"
    event = s.sunset if up else s.sunrise
    if has_arc and event and event <= now:
        tomorrow = astro.sun(now.date() + timedelta(days=1), lat, lon, now.tzinfo)
        event = tomorrow.sunset if up else tomorrow.sunrise
    top = (20, 28, 50) if up else (10, 15, 33)
    bottom = (88, 59, 77) if up else (35, 48, 83)
    img = art.vgradient((W, H), top, bottom).convert("RGB")
    if not up:
        art.stars(img, n=48, seed=now.toordinal(), bottom=.70)
    d = ImageDraw.Draw(img)
    _sky_header(d, panel, u, "sun & moon", now, pad)

    split = W * .64
    _sky_panel(d, (pad, 89 * u, split - 9 * u, 332 * u), u)
    _sky_panel(d, (split + 7 * u, 89 * u, W - pad, 332 * u), u)
    x0, x1 = pad + 22 * u, split - 29 * u
    if event:
        minutes = max(0, math.ceil((event - now).total_seconds() / 60))
        hours, remainder = divmod(minutes, 60)
        wait = f"in {hours}h {remainder:02d}m" if hours else f"in {remainder}m"
        _text(d, (x0, 116 * u), event_label, _font(18 * u, True), SKY_INK, "lm", bold=True)
        _text(d, (x1, 116 * u), wait, _font(16 * u, True), SKY_WARM, "rm", bold=True)
    else:
        label = "midnight sun" if up else "polar night"
        _text(d, (x0, 116 * u), label, _font(18 * u, True), SKY_INK, "lm", bold=True)

    baseline = 279 * u
    d.line((x0, baseline, x1, baseline), fill=(71, 98, 120), width=max(1, round(u)))
    if has_arc:
        noon_altitude = max(0.0, 90 - abs(lat - declination))
        amplitude = (48 + 68 * math.sin(math.radians(noon_altitude))) * u

        def point(fraction):
            return x0 + (x1 - x0) * fraction, baseline - amplitude * math.sin(math.pi * fraction)

        points = [point(i / 96) for i in range(97)]
        progress = min(1.0, max(0.0, (now - s.sunrise) / (s.sunset - s.sunrise)))
        done = round(progress * 96) if up else 0
        for i in range(done, 96, 4):
            d.line(points[i:i + 3], fill=(110, 142, 164), width=max(1, round(1.6 * u)))
        if done:
            d.line(points[:done + 1], fill=SKY_WARM, width=max(2, round(2.4 * u)), joint="curve")
        if up:
            x, y = point(progress)
            glow = art.sun_glow(round(58 * u))
            img.paste(glow, (round(x - glow.width / 2), round(y - glow.height / 2)), glow)
        for x, anchor, label in ((x0, "lm", "sunrise"), (x1, "rm", "sunset")):
            _text(d, (x, 305 * u), label, _font(13 * u), SKY_MUTED, anchor)
    else:
        _text(d, ((x0 + x1) / 2, 217 * u), "sun stays above the horizon" if up else
              "sun stays below the horizon", _font(17 * u), SKY_MUTED, "mm")

    moon_x = (split + 7 * u + W - pad) / 2
    moon_y = 191 * u
    size = round(136 * u)
    r = 65 * u
    d.ellipse((moon_x - r, moon_y - r, moon_x + r, moon_y + r), outline=(71, 98, 120),
              width=max(1, round(u)))
    if m.illumination >= .03:
        moon = art.moon_phase(round(m.age_days, 1), round(m.illumination, 2), size)
        img.paste(moon, (round(moon_x - size / 2), round(moon_y - size / 2)), moon)
    room = W - pad - split - 25 * u
    _text(d, (moon_x, 278 * u), m.name, _fit(d, m.name, room, 21 * u, 12 * u, True),
          SKY_INK, "mm", bold=True)
    _text(d, (moon_x, 308 * u), f"{round(m.illumination * 100)}% illuminated",
          _font(15 * u), SKY_COOL, "mm")

    _sky_panel(d, (pad, 351 * u, W - pad, H - pad), u)
    hrs, mins = divmod(int(daylight // 60), 60)
    info = (
        ("sunrise", _clock(s.sunrise) if s.sunrise else "—"),
        ("sunset", _clock(s.sunset) if s.sunset else "—"),
        ("daylight", f"{hrs}h {mins}m"),
        ("next full", m.next_full.strftime("%b %-d")),
        ("next new", m.next_new.strftime("%b %-d")),
    )
    col = (W - 2 * pad) / len(info)
    for i, (label, value) in enumerate(info):
        left = pad + i * col
        x = left + col / 2
        if i:
            d.line((left, 369 * u, left, H - pad - 16 * u), fill=(71, 98, 120))
        _text(d, (x, 380 * u), label, _font(14 * u), SKY_MUTED, "mm")
        _text(d, (x, 421 * u), value, _fit(d, value, col - 12 * u, 25 * u, 14 * u, True),
              SKY_WARM if i < 3 else SKY_COOL, "mm", bold=True)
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
                  "markets", status, pad, now=now)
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

FRAME_MODES = {"board":"Flight board", "flights":"Photos + flights", "only":"Photos only"}
MENU_ROWS = ("frame", "theme", "mode", "font", "planes", "text_size", "wifi")


def menu_zones(panel: Panel) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Tap targets as fractions of the screen: one per setting row, then Done."""
    top, row = 0.182, 0.092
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
    _header(d, panel, u, look.header or (40, 48, 60), "Quick settings", "Tap to change", pad, h=80)
    labels = {"frame": "Display mode", "theme": "Theme", "mode": "Light / dark", "font": "Font", "planes": "Plane pictures", "text_size": "Text size", "wifi": "Wi-Fi"}
    values = {
        "text_size": ap.get("text_size", "standard").capitalize(),
        "wifi": "Find networks",
        "frame": FRAME_MODES.get(ap.get("frame"),"Flight board"),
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
               "font": [""] + list(theme.FONTS), "planes": [""] + list(theme.PLANES),
               "text_size": list(theme.TEXT_SIZES)}[key]
    default = {"theme": "classic", "mode": "light", "text_size": "standard"}.get(key, "")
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
    look = LOOK if panel.full_color else None
    fg = look.fg if look else BLACK
    _draw_header_buttons(d, panel, u, 40 * u, fg, 24 * u)
    hm, ampm = (now.strftime("%H:%M"),"") if H24 else (now.strftime("%-I:%M"), now.strftime("%p"))
    f = _fit(d, hm, W * 0.75, 260 * u, 80 * u, bold=True)
    tw = d.textlength(hm, font=f)
    af = _font(f.size * 0.3)
    x = (W - tw - d.textlength(ampm, font=af) - 12 * u) / 2
    cy = H * 0.42
    _text(d, (x, cy), hm, f, fg, "lm", bold=True)
    ampm_ink = look.muted if look and look.dark else panel.nearest(RED)
    _text(d, (x + tw + 12 * u, cy + f.size * 0.28), ampm, af, ampm_ink, "ls", bold=True)
    date = now.strftime("%A, %B %-d")
    _text(d, (W / 2, H * 0.74), date, _fit(d, date, W * 0.9, 48 * u, 20 * u), fg, "mm")
    if line:
        _text(d, (W / 2, H * 0.88), line, _fit(d, line, W * 0.9, 28 * u, 14 * u),
              look.muted if look else panel.nearest(BLUE), "mm")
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
    top = _header(d, panel, u, BLACK, "sky map",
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
