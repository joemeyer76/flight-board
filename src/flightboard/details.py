"""Detail views: more ways to look at an idle screen's data (touch LCD).

Swipe up on a screen listed in VIEWS to step through its detail views, and down to step
back. Weather: rain chance by hour, the next 7 days, wind. Sun & Moon: the moon's next
phases, daylight through the year.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from PIL import Image, ImageDraw

from . import art, astro
from . import render as r
from .panels import Panel

VIEWS: dict[str, tuple[str, ...]] = {
    "weather": ("rain", "week", "wind"),
    "sun": ("moon", "daylight"),
}
TITLES = {"rain": "Rain Chance", "week": "Next 7 Days", "wind": "Wind",
          "moon": "Moon Phases", "daylight": "Daylight"}

WHITE = (255, 255, 255)
SOFT = (226, 236, 248)
DIM = (190, 208, 232)
RAIN = (150, 210, 255)
GLASS = (255, 255, 255, 38)     # only for _glass(), which composites it
FAINT = (160, 188, 222)          # gridlines and tracks (RGB: the image has no alpha)


def _base(panel: Panel, top_c, bot_c, title: str, now: datetime, page: tuple[int, int]):
    W, H = panel.width, panel.height
    u = H / 480
    img = art.vgradient((W, H), top_c, bot_c).convert("RGB")
    d = ImageDraw.Draw(img)
    top = r._header(d, panel, u, None, title, f"{now.strftime('%a %b %-d')} · {r._clock(now)}",
                    24 * u)
    _dots(d, panel, u, *page)
    return img, d, u, top


def _dots(d, panel: Panel, u: float, i: int, n: int) -> None:
    """A small column of dots on the right edge: which view this is, swipe up/down for more."""
    W, H = panel.width, panel.height
    gap, rr = 16 * u, 4 * u
    y0 = H / 2 - gap * (n - 1) / 2
    for k in range(n):
        y = y0 + k * gap
        d.ellipse([W - 12 * u - rr, y - rr, W - 12 * u + rr, y + rr], fill=WHITE if k == i else None,
                  outline=WHITE, width=max(1, round(1.2 * u)))


def _glass(img: Image.Image, box, radius: float) -> Image.Image:
    g = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(g).rounded_rectangle(box, radius=radius, fill=GLASS)
    return Image.alpha_composite(img.convert("RGBA"), g).convert("RGB")


# --- weather ---------------------------------------------------------------------------

def render_rain(panel: Panel, w, now: datetime, page=(1, 4)) -> Image.Image:
    """The next 24 hours: chance of rain as bars, temperature as a line over them."""
    img, d, u, top = _base(panel, *r._sky_backdrop(w, now), "Rain Chance", now, page)
    W, H = panel.width, panel.height
    pad = 24 * u
    hours = w.hours[:24]
    if not hours:
        r._text(d, (W / 2, H / 2), "No hourly forecast right now", r._font(28 * u), WHITE, "mm")
        return img
    peak = max(hours, key=lambda h: h.rain)
    if peak.rain < 10:
        line = "No rain expected in the next 24 hours"
    else:
        wet = [h for h in hours if h.rain >= 50]
        if len(wet) >= 2:
            line = (f"Rain likely {wet[0].time.strftime('%-I %p')} to "
                    f"{(wet[-1].time + timedelta(hours=1)).strftime('%-I %p')}, up to {peak.rain}%")
        else:
            line = f"Best chance {peak.rain}% around {peak.time.strftime('%-I %p')}"
    r._text(d, (pad, top + 30 * u), line, r._fit(d, line, W - 2 * pad - 30 * u, 28 * u, 16 * u, bold=True),
            WHITE, "lm", bold=True)

    x0, x1 = pad + 34 * u, W - pad - 30 * u
    y0, y1 = top + 70 * u, H - pad - 34 * u
    img = _glass(img, [pad - 6 * u, y0 - 14 * u, W - pad - 14 * u, H - pad + 2 * u], 18 * u)
    d = ImageDraw.Draw(img)
    for pct in (0, 50, 100):                     # gridlines
        y = y1 - (y1 - y0) * pct / 100
        d.line([x0, y, x1, y], fill=FAINT if pct else SOFT, width=1)
        r._text(d, (x0 - 8 * u, y), f"{pct}%", r._font(14 * u), DIM, "rm")
    n = len(hours)
    bw = (x1 - x0) / n
    for i, h in enumerate(hours):
        bh = (y1 - y0) * h.rain / 100
        if bh > 0:
            d.rounded_rectangle([x0 + i * bw + 2 * u, y1 - bh, x0 + (i + 1) * bw - 2 * u, y1],
                                radius=3 * u, fill=RAIN)
        if i % 3 == 0:
            lab = "Now" if i == 0 else h.time.strftime("%-I%p").lower()
            r._text(d, (x0 + (i + 0.5) * bw, y1 + 16 * u), lab, r._font(15 * u), SOFT, "mm")
    # temperature line, scaled to the chart's upper part
    lo, hi = min(h.temp for h in hours), max(h.temp for h in hours)
    span = max(1, hi - lo)
    pts = [(x0 + (i + 0.5) * bw, y0 + 26 * u + (y1 - y0) * 0.45 * (hi - h.temp) / span)
           for i, h in enumerate(hours)]
    d.line(pts, fill=(255, 214, 120), width=max(2, round(3 * u)), joint="curve")
    for i in (0, n // 2, n - 1):
        x, y = pts[i]
        r._text(d, (x, y - 14 * u), r._deg(hours[i].temp), r._font(16 * u, True), WHITE, "mb",
                bold=True)
    return img


def render_week(panel: Panel, w, now: datetime, page=(2, 4)) -> Image.Image:
    """Seven days as rows: name, icon, forecast, rain chance and a low-to-high bar."""
    img, d, u, top = _base(panel, *r._sky_backdrop(w, now), "Next 7 Days", now, page)
    W, H = panel.width, panel.height
    pad = 24 * u
    days = w.days[:7]
    if not days:
        r._text(d, (W / 2, H / 2), "No forecast right now", r._font(28 * u), WHITE, "mm")
        return img
    img = _glass(img, [pad - 6 * u, top + 8 * u, W - pad - 14 * u, H - pad + 2 * u], 18 * u)
    d = ImageDraw.Draw(img)
    lows = [x.low for x in days if x.low is not None]
    highs = [x.high for x in days if x.high is not None]
    tmin, tmax = min(lows + highs), max(lows + highs)
    span = max(1, tmax - tmin)
    row = (H - pad - top - 16 * u) / len(days)
    bx0, bx1 = W * 0.66, W - pad - 90 * u
    for i, day in enumerate(days):
        cy = top + 16 * u + row * (i + 0.5)
        r._text(d, (pad + 10 * u, cy), "Today" if i == 0 and day.name != "Tonight" else day.name,
                r._font(22 * u, True), WHITE, "lm", bold=True)
        r._weather_icon(d, panel, day.sky, pad + 130 * u, cy, min(40 * u, row * 0.8))
        txt = day.text
        tx0 = pad + 166 * u
        room = (bx0 - 118 * u) - tx0              # stop before the rain % column
        r._text(d, (tx0, cy), txt, r._fit(d, txt, room, 19 * u, 10 * u), SOFT, "lm")
        if day.rain >= 20:
            r._text(d, (bx0 - 58 * u, cy), f"{day.rain}%", r._font(18 * u, True), RAIN, "rm", bold=True)
        if day.high is None:                     # "Tonight": only a low
            r._text(d, (bx1 + 12 * u, cy), f"Low {r._deg(day.low)}", r._font(20 * u), DIM, "rm")
            continue
        lo = day.low if day.low is not None else day.high
        hi = day.high
        r._text(d, (bx0 - 10 * u, cy), r._deg(lo), r._font(20 * u), DIM, "rm")
        r._text(d, (bx1 + 12 * u, cy), r._deg(hi), r._font(20 * u, True), WHITE, "lm", bold=True)
        d.rounded_rectangle([bx0, cy - 3 * u, bx1, cy + 3 * u], radius=3 * u, fill=FAINT)
        a = bx0 + (bx1 - bx0) * (lo - tmin) / span
        b = bx0 + (bx1 - bx0) * (hi - tmin) / span
        d.rounded_rectangle([a, cy - 3 * u, max(b, a + 6 * u), cy + 3 * u], radius=3 * u,
                            fill=(255, 196, 90))
    return img


def render_wind(panel: Panel, w, now: datetime, page=(3, 4)) -> Image.Image:
    """Wind now (big, with an arrow showing where it blows) and the next 24 hours."""
    img, d, u, top = _base(panel, *r._sky_backdrop(w, now), "Wind", now, page)
    W, H = panel.width, panel.height
    pad = 24 * u
    hours = [h for h in w.hours[:24] if h.wind_mph is not None]
    left = W * 0.34
    dirn, mph = (hours[0].wind_dir, hours[0].wind_mph) if hours else (w.wind.split(" ")[0] if w.wind else "", None)
    cx, cy = left / 2, top + (H - top) * 0.40
    R = 78 * u
    d.ellipse([cx - R, cy - R, cx + R, cy + R], outline=FAINT, width=max(1, round(2 * u)))
    for k, lab in enumerate("NESW"):
        a = math.radians(k * 90)
        r._text(d, (cx + (R + 16 * u) * math.sin(a), cy - (R + 16 * u) * math.cos(a)), lab,
                r._font(16 * u, True), DIM, "mm", bold=True)
    frm = _bearing(dirn)
    if frm is not None:                       # arrow points where the wind is going
        a = math.radians((frm + 180) % 360)
        tip = (cx + R * 0.8 * math.sin(a), cy - R * 0.8 * math.cos(a))
        tail = (cx - R * 0.6 * math.sin(a), cy + R * 0.6 * math.cos(a))
        d.line([tail, tip], fill=WHITE, width=max(3, round(5 * u)))
        for side in (2.6, -2.6):
            d.line([tip, (tip[0] + 22 * u * math.sin(a + side), tip[1] - 22 * u * math.cos(a + side))],
                   fill=WHITE, width=max(3, round(5 * u)))
    big = f"{mph} mph" if mph is not None else (w.wind or "Calm")
    r._text(d, (cx, cy + R + 52 * u), big, r._fit(d, big, left - 2 * pad, 40 * u, 18 * u, bold=True),
            WHITE, "mm", bold=True)
    if dirn:
        r._text(d, (cx, cy + R + 92 * u), f"from the {_compass_word(dirn)}", r._font(20 * u), SOFT, "mm")

    x0, x1 = left + pad, W - pad - 30 * u
    y0, y1 = top + 40 * u, H - pad - 34 * u
    img = _glass(img, [x0 - 30 * u, top + 8 * u, W - pad - 14 * u, H - pad + 2 * u], 18 * u)
    d = ImageDraw.Draw(img)
    if not hours:
        r._text(d, ((x0 + x1) / 2, (y0 + y1) / 2), "No hourly wind forecast", r._font(22 * u), SOFT, "mm")
        return img
    top_mph = max(10, max(h.wind_mph for h in hours))
    r._text(d, (x0 - 16 * u, y0 - 18 * u), "Next 24 hours", r._font(17 * u, True), DIM, "lm", bold=True)
    bw = (x1 - x0) / len(hours)
    for i, h in enumerate(hours):
        bh = (y1 - y0 - 30 * u) * h.wind_mph / top_mph
        d.rounded_rectangle([x0 + i * bw + 2 * u, y1 - bh, x0 + (i + 1) * bw - 2 * u, y1],
                            radius=3 * u, fill=(200, 230, 255))
        if i % 3 == 0:
            bx = x0 + (i + 0.5) * bw
            lab = "Now" if i == 0 else h.time.strftime("%-I%p").lower()
            r._text(d, (bx, y1 + 16 * u), lab, r._font(15 * u), SOFT, "mm")
            r._text(d, (bx, y1 - bh - 10 * u), str(h.wind_mph), r._font(14 * u, True), WHITE, "mb", bold=True)
    return img


_POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW",
           "NW", "NNW"]
_WORDS = {"N": "north", "E": "east", "S": "south", "W": "west"}


def _bearing(d: str | None) -> float | None:
    d = (d or "").upper()
    return _POINTS.index(d) * 22.5 if d in _POINTS else None


def _compass_word(d: str) -> str:
    d = d.upper()
    if d in _WORDS:
        return _WORDS[d]
    if len(d) == 2:
        return _WORDS[d[0]] + _WORDS[d[1]]
    if len(d) == 3:
        return f"{_WORDS[d[0]]}-{_WORDS[d[1]]}{_WORDS[d[2]]}"
    return d


# --- sun & moon ------------------------------------------------------------------------

QUARTER = astro.SYNODIC / 4


def moon_phases(now: datetime, count: int = 4) -> list[tuple[str, datetime, float]]:
    """The next `count` principal phases: (name, when, age in days)."""
    m = astro.moon(now)
    start = m.next_new - timedelta(days=astro.SYNODIC)
    names = ["New Moon", "First Quarter", "Full Moon", "Last Quarter"]
    out = []
    k = 0
    while len(out) < count:
        when = start + timedelta(days=QUARTER * k)
        if when > now:
            out.append((names[k % 4], when, (k % 4) * QUARTER))
        k += 1
    return out


def render_moon(panel: Panel, now: datetime, page=(2, 3)) -> Image.Image:
    """Tonight's moon, big, and the next four phases with their dates."""
    now = now if now.tzinfo else now.astimezone()
    img, d, u, top = _base(panel, (10, 16, 40), (34, 44, 86), "Moon Phases", now, page)
    art.stars(img, 90, seed=now.toordinal(), bottom=0.6)
    d = ImageDraw.Draw(img)
    W, H = panel.width, panel.height
    pad = 24 * u
    m = astro.moon(now)
    big = int(230 * u)
    if m.illumination < 0.03:                 # new moon: nothing to see, just a faint ring
        mc = (pad - 10 * u + big / 2, top + 6 * u + big / 2)
        rr = big * 0.32
        d.ellipse([mc[0] - rr, mc[1] - rr, mc[0] + rr, mc[1] + rr], outline=(130, 140, 176),
                  width=max(1, round(1.5 * u)))
    else:
        moon = art.moon_phase(round(m.age_days, 1), round(m.illumination, 2), big)
        img.paste(moon, (int(pad - 10 * u), int(top + 6 * u)), moon)
    tx = pad + big * 0.86
    r._text(d, (tx, top + 60 * u), "TONIGHT", r._font(15 * u, True), DIM, "la", bold=True)
    r._text(d, (tx, top + 84 * u), m.name, r._fit(d, m.name, W - tx - 40 * u, 40 * u, 20 * u, bold=True),
            WHITE, "la", bold=True)
    age = round(m.age_days)
    r._text(d, (tx, top + 138 * u), f"{round(m.illumination * 100)}% lit · {age} day{'' if age == 1 else 's'} old",
            r._font(20 * u), SOFT, "la")
    phases = moon_phases(now)
    cy0, cy1 = H - pad - 150 * u, H - pad
    gap = 14 * u
    cw = (W - 2 * pad - 20 * u - gap * 3) / 4
    img = _glass(img, [pad - 6 * u, cy0, W - pad - 14 * u, cy1], 18 * u)
    d = ImageDraw.Draw(img)
    for i, (name, when, age) in enumerate(phases):
        cx = pad + i * (cw + gap) + cw / 2
        illum = (1 - math.cos(2 * math.pi * age / astro.SYNODIC)) / 2
        if illum < 0.03:
            rr = 26 * u
            d.ellipse([cx - rr, cy0 + 50 * u - rr, cx + rr, cy0 + 50 * u + rr],
                      outline=(130, 140, 176), width=max(1, round(1.5 * u)))
        else:
            sm = int(84 * u)
            ph = art.moon_phase(round(age, 1), round(illum, 2), sm)
            img.paste(ph, (int(cx - sm / 2), int(cy0 + 50 * u - sm / 2)), ph)
        d = ImageDraw.Draw(img)
        r._text(d, (cx, cy0 + 100 * u), name, r._fit(d, name, cw - 8 * u, 18 * u, 11 * u, bold=True),
                WHITE, "mm", bold=True)
        r._text(d, (cx, cy0 + 126 * u), when.strftime("%a %b %-d"), r._font(16 * u), SOFT, "mm")
    return img


def _fmt_len(seconds: float) -> str:
    h, rem = divmod(int(round(seconds)), 3600)
    return f"{h}h {rem // 60}m"


def _fmt_change(seconds: float) -> str:
    s = int(round(seconds))
    sign = "+" if s >= 0 else "−"
    s = abs(s)
    return f"{sign}{s // 60}m {s % 60}s" if s >= 60 else f"{sign}{s}s"


def render_daylight(panel: Panel, lat: float, lon: float, now: datetime, page=(3, 3)) -> Image.Image:
    """Hours of daylight through the year, today marked, and how fast it's changing."""
    now = now if now.tzinfo else now.astimezone()
    tz = now.tzinfo
    img, d, u, top = _base(panel, (40, 104, 180), (120, 176, 228), "Daylight", now, page)
    W, H = panel.width, panel.height
    pad = 24 * u
    year = now.year
    days = [date(year, 1, 1) + timedelta(days=i) for i in range(366 if year % 4 == 0 else 365)]
    lengths = [astro.sun(x, lat, lon, tz).daylight.total_seconds() for x in days]
    today_i = (now.date() - days[0]).days
    tl = astro.sun(now.date(), lat, lon, tz).daylight.total_seconds()
    tm = astro.sun(now.date() + timedelta(days=1), lat, lon, tz).daylight.total_seconds()
    short_i = min(range(len(lengths)), key=lambda i: lengths[i])
    long_i = max(range(len(lengths)), key=lambda i: lengths[i])

    # tiles
    tiles = [("Today", _fmt_len(tl)),
             ("Tomorrow", _fmt_change(tm - tl)),
             ("Shortest day", f"{days[short_i]:%b %-d} · {_fmt_len(lengths[short_i])}"),
             ("Longest day", f"{days[long_i]:%b %-d} · {_fmt_len(lengths[long_i])}")]
    ty0, ty1 = top + 10 * u, top + 104 * u
    gap = 14 * u
    tw = (W - 2 * pad - 20 * u - gap * 3) / 4
    glass = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glass)
    for i in range(4):
        x = pad + i * (tw + gap)
        gd.rounded_rectangle([x, ty0, x + tw, ty1], radius=16 * u, fill=(255, 255, 255, 46))
    cy0, cy1 = ty1 + 26 * u, H - pad
    gd.rounded_rectangle([pad - 6 * u, cy0 - 10 * u, W - pad - 14 * u, cy1 + 2 * u], radius=18 * u, fill=GLASS)
    img = Image.alpha_composite(img.convert("RGBA"), glass).convert("RGB")
    d = ImageDraw.Draw(img)
    for i, (lab, val) in enumerate(tiles):
        x = pad + i * (tw + gap) + tw / 2
        r._text(d, (x, ty0 + 30 * u), lab, r._font(17 * u), SOFT, "mm")
        r._text(d, (x, ty0 + 66 * u), val, r._fit(d, val, tw - 12 * u, 28 * u, 13 * u, bold=True), WHITE,
                "mm", bold=True)

    # the year curve
    x0, x1 = pad + 40 * u, W - pad - 34 * u
    y0, y1 = cy0 + 16 * u, cy1 - 30 * u
    lo, hi = min(lengths), max(lengths)
    lo_h, hi_h = math.floor(lo / 3600), math.ceil(hi / 3600)
    span = max(1, (hi_h - lo_h) * 3600)
    for hh in range(lo_h, hi_h + 1):
        y = y1 - (y1 - y0) * (hh * 3600 - lo_h * 3600) / span
        d.line([x0, y, x1, y], fill=(96, 150, 206), width=1)
        r._text(d, (x0 - 8 * u, y), f"{hh}h", r._font(14 * u), SOFT, "rm")
    n = len(lengths)
    pts = [(x0 + (x1 - x0) * i / (n - 1), y1 - (y1 - y0) * (lengths[i] - lo_h * 3600) / span)
           for i in range(n)]
    d.line(pts, fill=(255, 226, 140), width=max(2, round(3 * u)), joint="curve")
    for mth in range(1, 13):
        i = (date(year, mth, 1) - days[0]).days
        x = x0 + (x1 - x0) * i / (n - 1)
        r._text(d, (x + 2 * u, y1 + 16 * u), date(year, mth, 1).strftime("%b")[0], r._font(14 * u), SOFT, "lm")
    tx, ty = pts[today_i]
    rr = 8 * u
    d.ellipse([tx - rr, ty - rr, tx + rr, ty + rr], fill=WHITE, outline=(255, 180, 60), width=max(2, round(3 * u)))
    r._text(d, (tx, ty - 16 * u), "Today", r._font(15 * u, True), WHITE, "mb", bold=True)
    return img


def render(name: str, view: str, panel: Panel, now: datetime, w=None, lat: float = 0.0,
           lon: float = 0.0) -> Image.Image | None:
    """Draw detail `view` of screen `name`; None if its data isn't available."""
    views = VIEWS.get(name, ())
    page = (views.index(view) + 1 + 1, len(views) + 1) if view in views else (1, 1)
    if name == "weather":
        if w is None:
            return None
        return {"rain": render_rain, "week": render_week, "wind": render_wind}[view](panel, w, now, page)
    if name == "sun":
        if view == "moon":
            return render_moon(panel, now, page)
        return render_daylight(panel, lat, lon, now, page)
    return None
