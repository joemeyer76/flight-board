"""Full-color artwork for the LCD: weather icons and plane illustrations.

Everything is drawn at SS× size and scaled down (smooth, anti-aliased edges), with
gradients and soft shadows. Each function returns an RGBA image to paste onto a card.
E-ink panels keep the flat drawings in render.py and silhouette.py.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SS = 4  # supersampling factor

# --- helpers --------------------------------------------------------------------


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def vgradient(size, top, bottom) -> Image.Image:
    """Vertical gradient image (RGB or RGBA, matching the colors' length)."""
    w, h = size
    mode = "RGBA" if len(top) == 4 else "RGB"
    col = Image.new(mode, (1, max(h, 1)))
    for y in range(h):
        col.putpixel((0, y), _lerp(top, bottom, y / max(h - 1, 1)))
    return col.resize((w, h))


def rgradient(size, center, edge, cx=0.5, cy=0.5, r=0.5) -> Image.Image:
    """Radial gradient filling `size`, center color at (cx, cy) fading to edge at r."""
    w, h = size
    small = 64
    img = Image.new("RGB", (small, small))
    px = img.load()
    for y in range(small):
        for x in range(small):
            d = math.hypot(x / (small - 1) - cx, y / (small - 1) - cy) / r
            px[x, y] = _lerp(center, edge, min(d, 1.0))
    return img.resize((w, h), Image.Resampling.BICUBIC)


def _fill(canvas: Image.Image, mask: Image.Image, paint: Image.Image | tuple) -> None:
    """Paint `paint` (an image or color) onto canvas through mask."""
    if isinstance(paint, tuple):
        paint = Image.new("RGBA", canvas.size, paint if len(paint) == 4 else paint + (255,))
    else:
        paint = paint.convert("RGBA") if paint.mode != "RGBA" else paint.copy()
        if paint.size != canvas.size:
            full = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            full.paste(paint, (0, 0))
            paint = full
    # the mask becomes the paint's alpha (blending colors with transparent black darkens)
    paint.putalpha(ImageChops.multiply(paint.getchannel("A"), mask))
    canvas.alpha_composite(paint)


def _shadow(canvas: Image.Image, mask: Image.Image, dx, dy, blur, alpha=90) -> None:
    sh = Image.new("L", canvas.size, 0)
    sh.paste(mask.point(lambda v: v * alpha // 255), (int(dx), int(dy)))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    _fill(canvas, sh, (0, 0, 0, 255))


def _finish(big: Image.Image, size: int | tuple) -> Image.Image:
    size = (size, size) if isinstance(size, int) else size
    return big.resize(size, Image.Resampling.LANCZOS)


def _mask(size) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    m = Image.new("L", size, 0)
    return m, ImageDraw.Draw(m)


# --- weather icons ------------------------------------------------------------------

SUN_IN, SUN_OUT = (255, 226, 90), (255, 166, 0)
CLOUD_TOP, CLOUD_BOT = (255, 255, 255), (214, 224, 236)
DARK_TOP, DARK_BOT = (178, 188, 200), (112, 124, 140)
DROP_TOP, DROP_BOT = (110, 200, 255), (30, 120, 230)
MOON_IN, MOON_OUT = (255, 249, 222), (226, 210, 160)


def _sun(c: Image.Image, cx, cy, r, glow=True) -> None:
    S = c.size
    if glow:
        g, gd = _mask(S)
        gd.ellipse([cx - r * 1.3, cy - r * 1.3, cx + r * 1.3, cy + r * 1.3], fill=120)
        _fill(c, g.filter(ImageFilter.GaussianBlur(r * 0.22)), (255, 200, 60, 255))
    m, d = _mask(S)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    grad = Image.new("RGB", S, SUN_OUT)
    disc = rgradient((int(2 * r), int(2 * r)), SUN_IN, SUN_OUT, 0.38, 0.35, 0.75)
    grad.paste(disc, (int(cx - r), int(cy - r)))
    _fill(c, m, grad)


def _moon(c: Image.Image, cx, cy, r) -> None:
    S = c.size
    g, gd = _mask(S)
    gd.ellipse([cx - r * 1.25, cy - r * 1.25, cx + r * 1.25, cy + r * 1.25], fill=70)
    _fill(c, g.filter(ImageFilter.GaussianBlur(r * 0.2)), (255, 240, 190, 255))
    m, d = _mask(S)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    d.ellipse([cx - r * 0.35, cy - r * 1.25, cx + r * 1.55, cy + r * 0.55], fill=0)
    grad = Image.new("RGB", S, MOON_OUT)
    grad.paste(rgradient((int(2 * r), int(2 * r)), MOON_IN, MOON_OUT, 0.3, 0.6, 0.9),
               (int(cx - r), int(cy - r)))
    _fill(c, m, grad)


def _cloud_mask(S, cx, cy, w) -> Image.Image:
    """A fluffy cloud about w wide, centered at (cx, cy)."""
    m, d = _mask(S)
    h = w * 0.55
    base_y = cy + h * 0.32
    for ox, oy, rr in ((-0.26, 0.05, 0.22), (0.02, -0.12, 0.30), (0.28, 0.06, 0.21)):
        x, y, r_ = cx + ox * w, cy + oy * w, rr * w
        d.ellipse([x - r_, y - r_, x + r_, y + r_], fill=255)
    d.rounded_rectangle([cx - w * 0.47, cy - h * 0.02, cx + w * 0.47, base_y],
                        radius=h * 0.32, fill=255)
    return m


def _cloud(c: Image.Image, cx, cy, w, dark=False) -> None:
    S = c.size
    m = _cloud_mask(S, cx, cy, w)
    _shadow(c, m, 0, w * 0.04, w * 0.05, 70)
    top, bot = (DARK_TOP, DARK_BOT) if dark else (CLOUD_TOP, CLOUD_BOT)
    grad = Image.new("RGB", S, bot)
    gh = int(w * 0.6)
    grad.paste(vgradient((S[0], gh), top, bot), (0, int(cy - w * 0.42)))
    _fill(c, m, grad)


def _drops(c: Image.Image, cx, top, w, n=3) -> None:
    S = c.size
    m, d = _mask(S)
    for i in range(n):
        x = cx + (i - (n - 1) / 2) * w * 0.26
        y = top + (i % 2) * w * 0.10
        r_ = w * 0.055
        d.ellipse([x - r_, y + r_ * 1.4, x + r_, y + r_ * 3.4], fill=255)
        d.polygon([(x - r_ * 0.95, y + r_ * 2.2), (x + r_ * 0.95, y + r_ * 2.2),
                   (x + r_ * 0.15, y - r_ * 0.4)], fill=255)
    m = m.rotate(-14, center=(cx, top + w * 0.15), resample=Image.Resampling.BICUBIC)
    grad = Image.new("RGB", S, DROP_BOT)
    grad.paste(vgradient((S[0], int(w * 0.3)), DROP_TOP, DROP_BOT), (0, int(top)))
    _fill(c, m, grad)


def _bolt(c: Image.Image, cx, top, w) -> None:
    S = c.size
    m, d = _mask(S)
    s = w * 0.5
    pts = [(0.12, 0), (-0.22, 0.5), (0.0, 0.5), (-0.14, 0.95), (0.3, 0.36),
           (0.07, 0.36), (0.26, 0)]
    d.polygon([(cx + x * s, top + y * s) for x, y in pts], fill=255)
    _shadow(c, m, 0, w * 0.02, w * 0.02, 80)
    grad = Image.new("RGB", S, (255, 176, 0))
    grad.paste(vgradient((S[0], int(s)), (255, 236, 120), (255, 160, 0)), (0, int(top)))
    _fill(c, m, grad)


def _flakes(c: Image.Image, cx, top, w) -> None:
    S = c.size
    m, d = _mask(S)
    for i, (ox, oy) in enumerate(((-0.24, 0.05), (0.0, 0.17), (0.24, 0.05))):
        x, y, r_ = cx + ox * w, top + oy * w + w * 0.06, w * 0.065
        for k in range(3):
            a = math.pi / 3 * k
            d.line([x - r_ * math.cos(a), y - r_ * math.sin(a),
                    x + r_ * math.cos(a), y + r_ * math.sin(a)], fill=255, width=max(2, int(w / 45)))
    _fill(c, m, (210, 236, 255))


def _fog(c: Image.Image, cx, top, w) -> None:
    S = c.size
    m, d = _mask(S)
    for k, (a, b) in enumerate(((-0.42, 0.32), (-0.3, 0.44))):
        y = top + k * w * 0.11
        d.rounded_rectangle([cx + a * w, y, cx + b * w, y + w * 0.06], radius=w * 0.03, fill=255)
    _fill(c, m, (200, 210, 222))


@lru_cache(maxsize=64)
def weather_icon(kind: str, size: int) -> Image.Image:
    """RGBA icon, size × size: sun, moon, partly, partly_night, cloud, rain, storm, snow, fog."""
    S = size * SS
    c = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mid = S / 2
    if kind == "sun":
        _sun(c, mid, mid, S * 0.27)
    elif kind == "moon":
        _moon(c, mid, mid, S * 0.3)
    elif kind in ("partly", "partly_night"):
        if kind == "partly":
            _sun(c, S * 0.38, S * 0.36, S * 0.21)
        else:
            _moon(c, S * 0.38, S * 0.36, S * 0.21)
        _cloud(c, S * 0.56, S * 0.6, S * 0.66)
    elif kind == "cloud":
        _cloud(c, S * 0.36, S * 0.42, S * 0.5, dark=True)
        _cloud(c, S * 0.54, S * 0.56, S * 0.72)
    elif kind == "fog":
        _cloud(c, mid, S * 0.4, S * 0.72)
        _fog(c, mid, S * 0.7, S)
    else:  # rain, storm, snow
        _cloud(c, mid, S * 0.36, S * 0.78, dark=kind == "storm")
        top = S * 0.56
        if kind == "storm":
            _drops(c, mid - S * 0.16, top, S * 0.55, 2)
            _bolt(c, mid + S * 0.08, top - S * 0.02, S * 0.66)
        elif kind == "snow":
            _flakes(c, mid, top, S * 0.78)
        else:
            _drops(c, mid, top, S * 0.78)
    return _finish(c, size)


# Richer airline colors for the LCD (the e-ink uses its 6-color palette instead).
LIVERY = {
    "UAL": (0, 51, 160), "AAL": (0, 120, 210), "DAL": (170, 20, 45), "SWA": (48, 70, 190),
    "JBU": (0, 46, 120), "ASA": (0, 85, 140), "NKS": (250, 205, 0), "AAY": (0, 92, 185),
    "FFT": (0, 130, 70), "SCX": (230, 120, 0), "BAW": (30, 40, 110), "DLH": (5, 22, 77),
    "ACA": (210, 30, 40), "WJA": (0, 120, 135), "AMX": (0, 40, 90), "VIR": (200, 0, 40),
    "EDV": (170, 20, 45), "FDX": (77, 20, 140), "UPS": (90, 60, 30), "GTI": (40, 40, 60),
    "MXY": (0, 150, 210),
}
DEFAULT_LIVERY = (40, 90, 170)
PRIVATE_LIVERY = (176, 34, 44)     # classic white with red trim for private planes


def livery(callsign: str | None) -> tuple:
    prefix = (callsign or "")[:3].upper()
    if not prefix.isalpha():
        return PRIVATE_LIVERY
    return LIVERY.get(prefix, DEFAULT_LIVERY)


# --- plane illustrations ---------------------------------------------------------

WHITE_TOP, WHITE_BOT = (255, 255, 255), (208, 216, 226)
METAL_TOP, METAL_BOT = (226, 230, 236), (130, 138, 150)
WINDOW = (44, 58, 78)


def _shade(col, k):
    return tuple(max(0, min(255, int(c * k))) for c in col)


@lru_cache(maxsize=64)
def plane(kind: str, livery: tuple, width: int, type_code: str | None = None,
          style: str = "color", airline: str | None = None) -> Image.Image:
    """Side view, nose right. RGBA, about 2.4:1.

    With a known ICAO type code the true-proportion profile is used (profiles.py);
    otherwise the generic shape for its kind. style: "color" (shaded, airline colors)
    or "blueprint" (CAD-style line drawing).
    """
    from . import profiles
    from .silhouette import PARTS, PARTS_SMOOTH

    sp = profiles.spec_for(type_code)
    hsp = profiles.heli_spec(type_code) if not sp else None
    if hsp:
        kind = "heli"
    spec = (profiles.parts(sp) if sp else profiles.heli_parts(hsp) if hsp else
            PARTS_SMOOTH.get(kind) or PARTS.get(kind) or PARTS["narrow"])
    if style == "blueprint":
        return _blueprint(spec, width, kind, sp)
    W = width * SS
    s = W / 100
    H = int(42 * s)   # room below for the soft shadow
    c = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    def P(x, y):
        return (x * s, y * s + s)

    def mask_of(roles) -> Image.Image:
        m, d = _mask((W, H))
        for role, shape, *args in spec:
            if role not in roles:
                continue
            if shape == "poly":
                d.polygon([P(*p) for p in args[0]], fill=255)
            elif shape == "ellipse":
                a, b, cc, e = args[0]
                d.ellipse([*P(a, b), *P(cc, e)], fill=255)
            elif shape == "rrect":
                a, b, cc, e = args[0]
                a, cc = sorted((a, cc))
                b, e = sorted((b, e))
                d.rounded_rectangle([*P(a, b), *P(cc, e)], radius=min(args[1] * s, (e - b) * s / 2,
                                                                      (cc - a) * s / 2), fill=255)
            elif shape == "line":
                d.line([P(*p) for p in args[0]], fill=255, width=max(1, int(args[1] * s)))
        return m

    every = mask_of({"body", "fin", "tailplane", "wing", "engine", "pylon", "canopy",
                     "prop", "gear", "rotor", "wing_far"})
    _shadow(c, every, s * 0.4, s * 2.2, s * 1.6, 60)
    # a fine outline round the whole aircraft, so it holds up on light backgrounds
    k = max(3, int(s * 0.5) | 1)
    _fill(c, every.filter(ImageFilter.MaxFilter(k)), (96, 108, 124))

    _fill(c, mask_of({"wing_far"}), vgradient((W, H), _shade(METAL_BOT, 0.9), _shade(METAL_BOT, 0.7)))
    scheme = SCHEMES.get((airline or "").upper()) or _generic_scheme(livery)
    body = mask_of({"body"})
    _paint(c, scheme, body, mask_of({"fin"}), mask_of({"tailplane"}), W, H, s)
    bx0, by0, bx1, by1 = body.getbbox() or (0, 0, W, H)
    bh = by1 - by0
    _fill(c, mask_of({"canopy"}), vgradient((W, H), (120, 170, 210), (40, 60, 90)))
    # windows: a row of small rounded slots, plus a cockpit window near the nose
    if kind in ("narrow", "wide", "regional", "bizjet", "turboprop"):
        wm, wd = _mask((W, H))
        wy = by0 + bh * 0.3
        wh = max(bh * 0.15, s * 0.9)
        x = bx0 + (bx1 - bx0) * (0.24 if kind != "bizjet" else 0.42)
        end = bx0 + (bx1 - bx0) * 0.84
        step = s * (2.0 if kind == "wide" else 2.3 if kind != "bizjet" else 4.2)
        ww = s * (1.0 if kind != "bizjet" else 2.2)
        while x < end:
            wd.rounded_rectangle([x, wy, x + ww, wy + wh], radius=ww / 2, fill=255)
            x += step
        nose = bx1 - (bx1 - bx0) * 0.035
        wd.polygon([(nose - s * 4.4, wy - s * 0.2), (nose - s * 1.3, wy - s * 0.2),
                    (nose - s * 0.1, wy + wh), (nose - s * 4.4, wy + wh)], fill=255)
        _fill(c, ImageChops.multiply(body, wm), WINDOW)
    # wing, pylons and engines in metal; dark intakes
    _fill(c, mask_of({"wing", "pylon", "gear", "rotor"}), vgradient((W, H), METAL_TOP, METAL_BOT))
    eng = mask_of({"engine"})
    ec = scheme.get("engine")
    _fill(c, eng, vgradient((W, H), _shade(ec, 1.3), _shade(ec, 0.7)) if ec else
          vgradient((W, H), (240, 242, 246), (120, 128, 140)))
    eb = eng.getbbox()
    if eb:
        ex0, ey0, ex1, ey1 = eb
        im, idr = _mask((W, H))
        # each engine pod's front: darken a narrow band at its right end
        idr.rectangle([ex1 - s * 1.4, 0, ex1, H], fill=255)
        _fill(c, ImageChops.multiply(eng, im), (46, 50, 58))
    _fill(c, mask_of({"prop"}), (70, 76, 86, 200))
    disc = mask_of({"disc"})
    if disc.getbbox():   # spinning rotors: a soft translucent blur
        _fill(c, disc.filter(ImageFilter.GaussianBlur(s * 0.25)), (150, 160, 176, 70))
    return _finish(c, (width, max(1, H // SS)))


# --- moon and sky scenes ---------------------------------------------------------------

_CRATERS = ((-0.35, -0.3, 0.16), (0.2, -0.42, 0.11), (0.3, 0.15, 0.2), (-0.2, 0.35, 0.13),
            (-0.5, 0.1, 0.09), (0.05, -0.05, 0.08), (0.5, -0.2, 0.07))


@lru_cache(maxsize=16)
def moon_phase(age_days: float, illum: float, size: int) -> Image.Image:
    """A realistic moon: textured disc, lit side for the phase, faint earthshine, soft glow."""
    S = size * SS
    c = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cx = cy = S / 2
    r = S * 0.32
    g, gd = _mask((S, S))
    gd.ellipse([cx - r * 1.12, cy - r * 1.12, cx + r * 1.12, cy + r * 1.12], fill=int(30 + 90 * illum))
    _fill(c, g.filter(ImageFilter.GaussianBlur(r * 0.1)), (255, 246, 214, 255))
    disc, dd = _mask((S, S))
    dd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    surface = rgradient((S, S), (252, 248, 232), (206, 200, 184), 0.4, 0.38, 0.55).convert("RGBA")
    sd = ImageDraw.Draw(surface)
    for ox, oy, rr in _CRATERS:   # maria and craters
        x, y, k = cx + ox * r, cy + oy * r, rr * r
        sd.ellipse([x - k, y - k, x + k, y + k], fill=(198, 192, 178))
    surface = surface.filter(ImageFilter.GaussianBlur(r * 0.06))
    # lit area: half the disc plus/minus a terminator ellipse
    lit, ld = _mask((S, S))
    waxing = age_days < 14.765
    ld.pieslice([cx - r, cy - r, cx + r, cy + r], -90 if waxing else 90, 90 if waxing else 270, fill=255)
    ex = r * abs(1 - 2 * illum)
    ld.ellipse([cx - ex, cy - r, cx + ex, cy + r], fill=255 if illum > 0.5 else 0)
    lit = ImageChops.multiply(lit.filter(ImageFilter.GaussianBlur(r * 0.025)), disc)
    dark = surface.point(lambda v: v * 0.11)
    _fill(c, disc, dark)                 # earthshine
    _fill(c, lit, surface)
    return _finish(c, size)


SKY = {  # top, bottom
    "night": ((6, 12, 34), (28, 44, 86)),
    "dawn": ((40, 60, 120), (250, 160, 110)),
    "day": ((36, 110, 206), (150, 200, 246)),
    "dusk": ((44, 40, 104), (246, 120, 80)),
}


def sky(size, phase: str) -> Image.Image:
    return vgradient(size, *SKY[phase])


def stars(img: Image.Image, n=90, seed=7, bottom=1.0) -> None:
    import random
    rnd = random.Random(seed)
    d = ImageDraw.Draw(img)
    for _ in range(n):
        x, y = rnd.random() * img.width, rnd.random() * img.height * bottom
        b = rnd.randint(110, 255)
        r = rnd.choice((0.6, 0.8, 1.2))
        d.ellipse([x - r, y - r, x + r, y + r], fill=(b, b, min(255, b + 20)))


def sun_glow(size: int) -> Image.Image:
    S = size * SS
    c = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    _sun(c, S / 2, S / 2, S * 0.17, glow=False)
    g, gd = _mask((S, S))
    gd.ellipse([S * 0.24, S * 0.24, S * 0.76, S * 0.76], fill=110)
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    _fill(layer, g.filter(ImageFilter.GaussianBlur(S * 0.07)), (255, 214, 120, 255))
    layer.alpha_composite(c)
    return _finish(layer, size)


# --- blueprint / CAD style ------------------------------------------------------------

BP_LINE = (225, 240, 255)


def _blueprint(spec, width: int, kind: str, sp) -> Image.Image:
    """White line drawing of every part's outline, a dimension line under it, transparent
    background (the card draws the blue grid)."""
    W = width * SS
    s = W / 100
    H = int(42 * s)
    c = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    lw = max(2, int(s * 0.28))

    def P(x, y):
        return (x * s, y * s + s)

    for role, shape, *args in spec:
        if role == "disc":   # rotor disc: a faint outline
            a, b, cc, e = args[0]
            d.ellipse([*P(a, b), *P(cc, e)], outline=BP_LINE[:3] + (90,), width=max(1, lw // 2))
            continue
        if shape == "poly":
            pts = [P(*p) for p in args[0]]
            d.line(pts + pts[:1], fill=BP_LINE, width=lw, joint="curve")
        elif shape == "ellipse":
            a, b, cc, e = args[0]
            d.ellipse([*P(a, b), *P(cc, e)], outline=BP_LINE, width=lw)
        elif shape == "rrect":
            a, b, cc, e = args[0]
            a, cc = sorted((a, cc))
            b, e = sorted((b, e))
            d.rounded_rectangle([*P(a, b), *P(cc, e)], radius=min(args[1] * s, (e - b) * s / 2,
                                                                  (cc - a) * s / 2),
                                outline=BP_LINE, width=lw)
            if role == "engine":   # fan face and exhaust lines
                d.line([P(cc - (e - b) * 0.18, b + 0.3), P(cc - (e - b) * 0.18, e - 0.3)],
                       fill=BP_LINE, width=max(1, lw // 2))
                d.line([P(a + (cc - a) * 0.3, b + 0.2), P(a + (cc - a) * 0.3, e - 0.2)],
                       fill=BP_LINE, width=max(1, lw // 2))
        elif shape == "line":
            d.line([P(*p) for p in args[0]], fill=BP_LINE, width=lw)
    # window row and door outlines as thin lines
    body = [a for r, sh, *a in spec if r == "body" and sh == "poly"]
    if body and kind in ("narrow", "wide", "regional", "bizjet"):
        ys = [p[1] for p in body[0][0]]
        top, bot = min(ys), max(ys)
        wy = top + (bot - top) * 0.32
        x = 14.0
        while x < 88:
            d.rounded_rectangle([*P(x, wy), *P(x + 0.7, wy + (bot - top) * 0.14)],
                                radius=s * 0.3, outline=BP_LINE, width=max(1, lw // 2))
            x += 1.9 if kind == "wide" else 2.2
        d.line([P(2, (top + bot) / 2), P(98, (top + bot) / 2)], fill=(150, 190, 230),
               width=max(1, lw // 3))  # centerline
    # dimension line with the length
    if sp:
        y = 39.0
        d.line([P(0.5, y), P(99.5, y)], fill=BP_LINE, width=max(1, lw // 2))
        for x in (0.5, 99.5):
            d.line([P(x, y - 1.2), P(x, y + 1.2)], fill=BP_LINE, width=max(1, lw // 2))
    return _finish(c, (width, max(1, H // SS)))


def blueprint_panel(size) -> Image.Image:
    """Blueprint paper: deep blue with a fine grid."""
    w, h = size
    img = vgradient((w, h), (18, 62, 128), (12, 44, 98))
    d = ImageDraw.Draw(img)
    for x in range(0, w, 16):
        d.line([x, 0, x, h], fill=(36, 84, 152) if x % 80 else (52, 104, 176))
    for y in range(0, h, 16):
        d.line([0, y, w, y], fill=(36, 84, 152) if y % 80 else (52, 104, 176))
    return img


# --- airline paint schemes ---------------------------------------------------------------
# Simplified, logo-free renditions of each airline's current look:
#   body      fuselage base color          crown  (color, to_frac): upper part painted
#   belly     (color, from_frac, sweep)    sweep>0 raises the belly line toward the tail
#   stripes   [(from_frac, to_frac, color)] across the fuselage (0 = top, 1 = bottom)
#   tail      ("solid", c) | ("split", c1, c2) | ("bands", [c...]) | ("circle", bg, fg)
#             | ("sunset", [c...]) | ("dots", bg, fg) | ("flag", bg, c1, c2)
#   tailplane color, engine color (None = metal)

NAVY = (12, 34, 84)
SCHEMES: dict[str, dict] = {
    "DAL": dict(belly=((18, 36, 82), 0.62, 0.0), tail=("split", (198, 26, 50), (122, 14, 36)),
                tailplane=(18, 36, 82), engine=(18, 36, 82)),
    "UAL": dict(belly=((20, 54, 140), 0.5, 0.12), tail=("circle", (12, 42, 110), (232, 238, 248)),
                tailplane=(12, 42, 110), engine=(20, 54, 140)),
    "AAL": dict(body=(204, 210, 218), stripes=[(0.66, 0.7, (190, 30, 45)), (0.71, 0.75, (0, 120, 210))],
                tail=("flag", (0, 70, 160), (200, 30, 45), (240, 240, 244)),
                tailplane=(170, 176, 186), engine=(170, 176, 186)),
    "SWA": dict(body=(48, 70, 190), belly=((196, 32, 44), 0.74, 0.0),
                stripes=[(0.68, 0.74, (250, 190, 30))],
                tail=("bands", [(48, 70, 190), (48, 70, 190), (250, 190, 30), (196, 32, 44)]),
                tailplane=(48, 70, 190), engine=(48, 70, 190)),
    "JBU": dict(belly=((0, 40, 110), 0.7, 0.0), tail=("dots", (0, 40, 110), (60, 150, 220)),
                tailplane=(0, 40, 110), engine=(0, 40, 110)),
    "NKS": dict(body=(252, 214, 0), tail=("solid", (252, 214, 0)), tailplane=(252, 214, 0),
                engine=(30, 30, 30), stripes=[(0.82, 1.0, (30, 30, 30))]),
    "FFT": dict(belly=((0, 120, 72), 0.72, 0.15), tail=("solid", (0, 120, 72)),
                tailplane=(0, 120, 72), engine=(0, 120, 72)),
    "ASA": dict(stripes=[(0.6, 0.64, (0, 150, 160)), (0.65, 0.69, (0, 70, 130))],
                tail=("bands", [(10, 40, 80), (10, 40, 80), (0, 150, 160)]),
                tailplane=(10, 40, 80), engine=(10, 40, 80)),
    "AAY": dict(tail=("sunset", [(255, 196, 40), (250, 120, 30), (0, 92, 185)]),
                tailplane=(0, 92, 185), engine=(0, 92, 185)),
    "SCX": dict(belly=(NAVY, 0.72, 0.0), tail=("circle", NAVY, (250, 140, 20)),
                tailplane=NAVY, engine=NAVY),
    "MXY": dict(stripes=[(0.66, 0.72, (90, 180, 230))], tail=("solid", (10, 40, 90)),
                tailplane=(10, 40, 90), engine=(10, 40, 90)),
    "FDX": dict(belly=((150, 156, 166), 0.7, 0.0), tail=("split", (77, 20, 140), (77, 20, 140)),
                crown=((77, 20, 140), 0.18), tailplane=(77, 20, 140), engine=(200, 204, 210)),
    "UPS": dict(belly=((80, 50, 30), 0.68, 0.0),
                tail=("circle", (80, 50, 30), (250, 180, 30)), tailplane=(80, 50, 30)),
    "ACA": dict(tail=("circle", (20, 20, 22), (214, 30, 40)), tailplane=(20, 20, 22),
                engine=(20, 20, 22), belly=((60, 64, 70), 0.78, 0.0)),
    "WJA": dict(tail=("solid", (0, 120, 135)), tailplane=(0, 120, 135), engine=(0, 120, 135),
                belly=((0, 50, 90), 0.75, 0.0)),
    "BAW": dict(belly=((20, 30, 90), 0.66, 0.0), tail=("flag", (20, 30, 90), (200, 20, 40), (240, 240, 246)),
                tailplane=(20, 30, 90), engine=(20, 30, 90)),
    "VIR": dict(body=(232, 234, 238), belly=((120, 40, 110), 0.72, 0.0), tail=("solid", (200, 0, 40)),
                tailplane=(200, 0, 40), engine=(120, 40, 110)),
    "AMX": dict(belly=((0, 34, 80), 0.6, 0.1), tail=("circle", (0, 34, 80), (220, 228, 240)),
                tailplane=(0, 34, 80), engine=(0, 34, 80)),
    "DLH": dict(belly=((5, 22, 77), 0.66, 0.0), tail=("circle", (5, 22, 77), (240, 240, 244)),
                tailplane=(5, 22, 77), engine=(5, 22, 77)),
}
# regional partners flying in their mainline's colors
for _code, _main in (("EDV", "DAL"), ("ENY", "AAL"), ("PDT", "AAL"), ("JIA", "AAL"),
                     ("ASH", "UAL"), ("GJS", "UAL"), ("QXE", "ASA")):
    SCHEMES[_code] = SCHEMES[_main]


def _generic_scheme(color) -> dict:
    return dict(belly=(_shade(color, 0.95), 0.66, 0.0), stripes=[(0.56, 0.62, _shade(color, 1.1))],
                tail=("solid", color), tailplane=color)


def _paint(c, sc, body, fin, tailplane, W, H, s) -> None:
    bx0, by0, bx1, by1 = body.getbbox() or (0, 0, W, H)
    bh = by1 - by0
    base = sc.get("body", (255, 255, 255))
    tp = sc.get("tailplane") or base
    _fill(c, tailplane, vgradient((W, H), _shade(tp, 1.2), _shade(tp, 0.8)))
    _fill(c, body, vgradient((W, H), _shade(base, 1.06) if base != (255, 255, 255) else WHITE_TOP,
                             _shade(base, 0.84)))

    def band(y0, y1, color, sweep=0.0, upper=False):
        m, d = _mask((W, H))
        if upper:
            d.rectangle([0, 0, W, by0 + bh * y1], fill=255)
        elif sweep:
            rise = bh * sweep
            d.polygon([(bx0, by0 + bh * y0 - rise * 2), (bx1, by0 + bh * y0 + rise * 0.3),
                       (bx1, H), (bx0, H)], fill=255)
        else:
            d.rectangle([0, by0 + bh * y0, W, by0 + bh * y1], fill=255)
        _fill(c, ImageChops.multiply(body, m), vgradient((W, H), _shade(color, 1.15), _shade(color, 0.8)))

    if sc.get("crown"):
        col, frac = sc["crown"]
        if frac:
            band(0, frac, col, upper=True)
    if sc.get("belly"):
        col, frac, sweep = sc["belly"]
        band(frac, 1.0, col, sweep)
    for y0, y1, col in sc.get("stripes", []):
        band(y0, y1, col)
    # soft highlight along the crown
    hl, hd = _mask((W, H))
    hd.rectangle([0, by0 + bh * 0.1, W, by0 + bh * 0.22], fill=80)
    _fill(c, ImageChops.multiply(body, hl).filter(ImageFilter.GaussianBlur(s * 0.6)), (255, 255, 255, 255))
    _paint_tail(c, sc["tail"], fin, W, H)


def _paint_tail(c, tail, fin, W, H) -> None:
    fx0, fy0, fx1, fy1 = fin.getbbox() or (0, 0, 1, 1)
    fw, fh = fx1 - fx0, fy1 - fy0
    base = tail[1][0] if isinstance(tail[1], list) else tail[1]
    art = Image.new("RGB", (W, H), base)
    d = ImageDraw.Draw(art)
    kind = tail[0]
    if kind == "split":    # lower-rear triangle in the second color (Delta widget)
        d.polygon([(fx0, fy1), (fx1, fy1), (fx1, fy0 + fh * 0.2)], fill=tail[2])
    elif kind == "bands":
        cols = tail[1]
        n = len(cols)
        for i, col in enumerate(cols):
            d.polygon([(fx0 - fw, fy0 + fh * i / n + fh * 0.4), (fx1 + fw, fy0 + fh * i / n - fh * 0.4),
                       (fx1 + fw, fy0 + fh * (i + 1) / n - fh * 0.4), (fx0 - fw, fy0 + fh * (i + 1) / n + fh * 0.4)],
                      fill=col)
    elif kind == "sunset":
        art.paste(vgradient((fw, fh), tail[1][0], tail[1][1]), (fx0, fy0))
        d.polygon([(fx0, fy1), (fx1, fy1), (fx1, fy0 + fh * 0.55), (fx0, fy0 + fh * 0.85)], fill=tail[1][2])
    elif kind == "circle":
        r = min(fw, fh) * 0.22
        cx, cy = fx0 + fw * 0.42, fy0 + fh * 0.5
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=tail[2])
    elif kind == "dots":
        step = max(4, int(fw / 7))
        for yy in range(fy0, fy1, step):
            for xx in range(fx0 + (yy // step % 2) * step // 2, fx1, step):
                d.ellipse([xx, yy, xx + step * 0.45, yy + step * 0.45], fill=tail[2])
    elif kind == "flag":   # sweeping stripes across a dark tail
        for i, col in enumerate((tail[2], tail[3], tail[2])):
            o = fh * (0.35 + i * 0.09)
            d.polygon([(fx0, fy0 + o + fh * 0.25), (fx1, fy0 + o - fh * 0.15),
                       (fx1, fy0 + o - fh * 0.1), (fx0, fy0 + o + fh * 0.3)], fill=col)
    shade = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shade).rectangle([fx0, fy0, fx1, fy1], fill=255)
    tint = vgradient((W, H), (255, 255, 255), (205, 205, 205))
    art = ImageChops.multiply(art, tint)
    _fill(c, fin, art)
