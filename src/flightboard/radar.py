"""Animated radar-style sky map for the LCD.

A dark US base map cropped to a circle around home, a green sweep going round, and
every plane in range moving smoothly between receiver updates (dead reckoning from its
speed and track). Planes glow brightest just after the sweep passes, then fade, like a
radar scope. The static parts are drawn once per data update; each frame only adds the
sweep (pre-rotated, one 2° step per frame) and the planes (anti-aliased, at sub-pixel
positions), so it runs at a steady 20 frames a second on a Pi 4.
"""

from __future__ import annotations

import math
from datetime import datetime

from PIL import Image, ImageDraw

from . import usmap
from .panels import Panel
from . import render as r

BG = (8, 12, 16)
RING = (34, 120, 80)
RING_TEXT = (60, 170, 115)
SWEEP = (57, 255, 136)
TEXT = (226, 236, 232)
DIM = (130, 150, 142)
FRAME_S = 0.05           # the app draws a frame every 50 ms (20 fps)
SWEEP_STEP = 2.0         # degrees the sweep turns per frame: even, stutter-free motion
SWEEP_S = 360 / SWEEP_STEP * FRAME_S   # one turn of the sweep (9 s)
BLEND_S = 2.0            # after new receiver data, slide planes to it over this long
SPRITE_SS = 4            # supersampling for planes, so they glide at sub-pixel positions
TRAIL_DEG = 70           # length of the fading tail behind the sweep line
KT_TO_MPS = 1.15078 / 3600  # knots → miles per second


def alt_color(alt: int | None) -> tuple:
    if alt is None:
        return DIM
    if alt < 5000:
        return (255, 110, 74)     # low: orange-red
    if alt < 15000:
        return (255, 211, 74)     # mid: amber
    return (90, 180, 255)         # high: blue


class RadarView:
    min_glow = 0.45

    def __init__(self, panel: Panel, lat: float, lon: float, range_mi: float = 25, *,
                 pixel_aspect: float = 1.0):
        self.panel, self.lat, self.lon, self.range_mi = panel, lat, lon, range_mi
        H = panel.height
        self.u = u = H / 480
        self.top = 72 * u
        pad = 14 * u
        self.R = (H - self.top - 2 * pad) / 2
        # Shorten the axis with longer physical pixels so the range rings stay round.
        self.sx, self.sy = min(1.0, 1 / pixel_aspect), min(1.0, pixel_aspect)
        self._geometry(pad)
        self.base: Image.Image | None = None
        self.planes: list = []
        self.t0 = 0.0
        self.highlight: str | None = None
        self.trails: dict[str, list[tuple[float, float]]] = {}
        self.offsets: dict[str, tuple[float, float]] = {}
        self._sweeps: dict[int, Image.Image] = {}
        self.selected = None
        self.targets = {}
        self.label_boxes = {}

    def _geometry(self, pad):
        lat, lon, range_mi, u = self.lat, self.lon, self.range_mi, self.u
        self.rx, self.ry = self.R * self.sx, self.R * self.sy
        self.scope_size = (max(1, round(2 * self.rx)), max(1, round(2 * self.ry)))
        self.cx, self.cy = pad + self.rx + 6 * u, self.top + pad + self.R
        self.proj = usmap.projector(lat, lon, range_mi, self.R, self.cx, self.cy,
                                    scale=(self.sx, self.sy))
        self._map = usmap.render_circle(lat, lon, range_mi, round(2 * self.R),
                                        r._font(round(14 * u)))
        if self._map.size != self.scope_size:
            self._map = self._map.resize(self.scope_size, Image.Resampling.LANCZOS)
        self._sweep_half = self._make_sweep(round(self.R))   # rotated at half size (soft)

    # -- static layer (redrawn when the data changes) --
    def update(self, aircraft, t: float, highlight: str | None = None,
               now: datetime | None = None) -> None:
        from .geo import bearing_deg, distance_mi

        planes = []
        for a in aircraft:
            if a.on_ground or a.lat is None:
                continue
            dist = distance_mi(self.lat, self.lon, a.lat, a.lon)
            if dist <= self.range_mi * 1.15:
                planes.append((dist, bearing_deg(self.lat, self.lon, a.lat, a.lon), a))
        planes.sort(key=lambda p: p[0])
        # Where each plane is drawn right now, so it can slide to its new position
        # instead of jumping when dead reckoning and the new report disagree.
        before = {a.hex: self._pos(a, t) for _, _, a in self.planes}
        self.offsets = {}
        for _, _, a in planes:
            if a.hex in before:
                dlon, dlat = before[a.hex][0] - a.lon, before[a.hex][1] - a.lat
                if abs(dlat) < 0.03 and abs(dlon) < 0.03:      # about 2 mi: else just move
                    self.offsets[a.hex] = (dlon, dlat)
        self.planes, self.t0, self.highlight = planes, t, highlight
        for _, _, a in planes:                     # remember where each plane has been
            tr = self.trails.setdefault(a.hex, [])
            tr.append((a.lon, a.lat))
            del tr[:-6]
        seen = {a.hex for _, _, a in planes}
        for h in [h for h in self.trails if h not in seen]:
            del self.trails[h]
        self.base = self._draw_base(now or datetime.now())

    def _draw_base(self, now: datetime) -> Image.Image:
        W, H, u = self.panel.width, self.panel.height, self.u
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        inside = [p for p in self.planes if p[0] <= self.range_mi]
        n = len(inside)
        r._header(d, self.panel, u, (0, 0, 0), "sky map",
                  f"{n} plane{'s' if n != 1 else ''} · {r._clock(now)}", 16 * u, h=72)
        rx, ry, cx, cy = self.rx, self.ry, self.cx, self.cy
        img.paste(self._map, (round(cx - rx), round(cy - ry)), self._map)
        lw = max(1, round(u))
        for frac in (1 / 3, 2 / 3, 1):
            dx, dy = rx * frac, ry * frac
            d.ellipse([cx - dx, cy - dy, cx + dx, cy + dy], outline=RING, width=lw)
            d.text((cx + 4 * u, cy - dy + 3 * u), f"{self.range_mi * frac:.0f} mi",
                   font=r._font(13 * u), fill=RING_TEXT)
        d.line([cx, cy - ry, cx, cy + ry], fill=RING, width=1)
        d.line([cx - rx, cy, cx + rx, cy], fill=RING, width=1)
        d.text((cx, cy - ry - 2 * u), "N", font=r._font(17 * u, True), fill=RING_TEXT, anchor="md")
        hr = 6 * u
        d.polygon([(cx, cy - hr), (cx + hr, cy), (cx, cy + hr), (cx - hr, cy)],
                  fill=(255, 230, 80), outline=BG)

        # Side list.
        x = cx + rx + 26 * u
        room = W - x - 16 * u
        y = self.top + 14 * u
        d.text((x, y), "NEAREST", font=r._font(17 * u, True), fill=DIM)
        y += 30 * u
        if not inside:
            d.text((x, y + 8 * u), "Nothing in range", font=r._font(24 * u), fill=TEXT)
        for dist, brg, a in inside[:6]:
            name = (a.callsign or a.hex).strip()
            col = alt_color(a.altitude_ft)
            d.rounded_rectangle([x, y + 5 * u, x + 11 * u, y + 16 * u], radius=3 * u, fill=col)
            f = r._font(22 * u, a.hex == self.highlight)
            d.text((x + 19 * u, y), name, font=f, fill=TEXT)
            d.text((x + room, y + 2 * u), f"{dist:.1f} mi {r._compass(brg)}",
                   font=r._font(17 * u), fill=DIM, anchor="ra")
            alt = f"{a.altitude_ft:,} ft" if a.altitude_ft else ""
            spd = f"{round(a.speed_kt)} kt" if a.speed_kt else ""
            d.text((x + 19 * u, y + 25 * u), "  ·  ".join(v for v in (alt, spd) if v),
                   font=r._font(15 * u), fill=DIM)
            y += 52 * u
        ky = H - 22 * u
        kx = x
        for label, alt in (("under 5k ft", 1000), ("5-15k", 9000), ("higher", 30000)):
            d.rounded_rectangle([kx, ky - 5 * u, kx + 10 * u, ky + 5 * u], radius=2 * u,
                                fill=alt_color(alt))
            f = r._font(14 * u)
            d.text((kx + 15 * u, ky), label, font=f, fill=DIM, anchor="lm")
            kx += d.textlength(label, font=f) + 34 * u
        return img

    # -- per frame --
    def _make_sweep(self, D: int) -> Image.Image:
        """A wedge pointing up (north) whose glow fades counter-clockwise behind it."""
        img = Image.new("RGBA", (D, D), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        R = D / 2
        steps = 140
        for i in range(steps):
            a0 = -90 - TRAIL_DEG * (i + 1) / steps
            a1 = -90 - TRAIL_DEG * i / steps
            alpha = int(95 * (1 - i / steps) ** 2.2)
            d.pieslice([0, 0, D - 1, D - 1], a0, a1 + 0.8, fill=SWEEP + (alpha,))
        d.line([R, R, R, 0], fill=SWEEP + (235,), width=2)
        return img

    @property
    def map_box(self) -> tuple[int, int, int, int]:
        """The screen area that changes from frame to frame."""
        rx, ry, cx, cy = self.rx, self.ry, self.cx, self.cy
        return (max(0, int(cx - rx - 20 * self.u)), max(0, int(cy - ry - 4)),
                min(self.panel.width, int(cx + rx + 4)), min(self.panel.height, int(cy + ry + 4)))

    def _pos(self, a, t: float) -> tuple[float, float]:
        """(lon, lat) where plane a is drawn at time t: dead reckoning plus any blend."""
        dt = max(0.0, t - self.t0)
        lon, lat = a.lon, a.lat
        if a.speed_kt and a.track_deg is not None and dt < 60:   # dead reckoning
            step = a.speed_kt * KT_TO_MPS * dt
            tr = math.radians(a.track_deg)
            lat += step * math.cos(tr) / usmap.MI_PER_DEG_LAT
            lon += step * math.sin(tr) / (usmap.MI_PER_DEG_LAT * math.cos(math.radians(lat)))
        off = self.offsets.get(a.hex)
        if off and dt < BLEND_S:
            k = 1 - dt / BLEND_S
            k = k * k * (3 - 2 * k)                  # ease out
            lon, lat = lon + off[0] * k, lat + off[1] * k
        return lon, lat

    def _sweep(self, step: int) -> Image.Image:
        """The sweep rotated to `step` (in SWEEP_STEP degrees), at half size; cached."""
        img = self._sweeps.get(step)
        if img is None:
            img = self._sweep_half.rotate(-step * SWEEP_STEP, resample=Image.Resampling.BICUBIC)
            self._sweeps[step] = img
        return img

    def _sprite(self, px: float, py: float, trk_deg: float, sz: float, col) -> None:
        """Paste an anti-aliased plane arrow centered at a sub-pixel position."""
        S = SPRITE_SS
        half = math.ceil(sz) + 2
        ox, oy = math.floor(px) - half, math.floor(py) - half
        fx, fy = px - ox, py - oy                     # center inside the patch, fractional
        n = 2 * half + 1
        m = Image.new("L", (n * S, n * S), 0)
        trk = math.radians(trk_deg)
        pts = []
        for frac, ang in ((1.0, 0.0), (0.65, 2.45), (0.25, math.pi), (0.65, -2.45)):
            pts.append(((fx + sz * self.sx * frac * math.sin(trk + ang)) * S,
                        (fy - sz * self.sy * frac * math.cos(trk + ang)) * S))
        ImageDraw.Draw(m).polygon(pts, fill=255)
        m = m.resize((n, n), Image.Resampling.BOX)
        self._frame_img.paste(Image.new("RGB", (n, n), col), (ox, oy), m)

    def _paint_sweep(self, img, step):
        wedge = self._sweep(step).resize(self.scope_size, Image.Resampling.BILINEAR)
        img.paste(wedge, (round(self.cx - self.rx), round(self.cy - self.ry)), wedge)

    def frame(self, t: float) -> Image.Image:
        """The full screen at time t (seconds, same clock as update())."""
        if self.base is None:
            self.update([], t)
        img = self._frame_img = self.base.copy()
        R, cx, cy, u = self.R, self.cx, self.cy, self.u
        steps = round(360 / SWEEP_STEP)
        step = round(t / FRAME_S) % steps             # exactly one step per 20 fps frame
        sweep_deg = step * SWEEP_STEP
        self._paint_sweep(img, step)
        self.targets = {}
        self.label_boxes = {}
        d = ImageDraw.Draw(img)
        labels = []                               # placed after the planes, nearest first
        for dist, brg, a in reversed(self.planes):
            lon, lat = self._pos(a, t)
            px, py = self.proj(lon, lat)
            dx, dy = (px - cx) / self.sx, (py - cy) / self.sy
            if dx * dx + dy * dy > R * R:
                continue
            # Brightest just after the sweep passes this bearing, fading over one turn.
            bearing = math.degrees(math.atan2(dx, -dy)) % 360
            since = (sweep_deg - bearing) % 360 / 360
            glow = self.min_glow + (1 - self.min_glow) * (1 - since) ** 1.5
            col = tuple(int(c * glow) for c in alt_color(a.altitude_ft))
            for i, (tlon, tlat) in enumerate(self.trails.get(a.hex, [])[:-1]):
                tx, ty = self.proj(tlon, tlat)
                txr, tyr = 1.5 * u * self.sx, 1.5 * u * self.sy
                d.ellipse([tx - txr, ty - tyr, tx + txr, ty + tyr], fill=tuple(c // 2 for c in col))
            self.targets[a.hex] = (px, py)
            big = a.hex == (self.selected or self.highlight)
            if self.selected is not None and a.hex == self.selected:
                col = alt_color(a.altitude_ft)
                glow = 1.0
            sz = (12 if big else 9) * u
            self._sprite(px, py, a.track_deg or 0, sz, col)
            if big:
                pxr, pyr = 17 * u * self.sx, 17 * u * self.sy
                d.ellipse([px - pxr, py - pyr, px + pxr, py + pyr],
                          outline=SWEEP, width=max(1, round(2 * u)))
            if a.callsign and (dist < self.range_mi * 0.7 or big):
                labels.append((not big, dist, px, py, a.callsign.strip(), big,
                               tuple(int(c * glow) for c in TEXT), a.hex))
        self._labels(d, labels)
        return img

    def _labels(self, d, labels) -> None:
        """Callsigns beside their planes. A dark outline in the scope's color keeps them
        readable over town names and roads; if a label would overlap one already placed,
        try the plane's other three sides, else leave it off this frame (the plane is
        still in the list). The highlighted plane, then the nearest, go first."""
        u = self.u
        sw = max(2, round(2.5 * u))
        placed: list[tuple[float, float, float, float]] = []
        for _, _, px, py, text, big, fill, *key in sorted(labels, key=lambda x: (x[0], x[1])):
            font = r._font(14 * u, big)
            for dx, dy, anchor in ((11, 6, "la"), (11, -6, "ld"), (-11, 6, "ra"), (-11, -6, "rd")):
                pos = (px + dx * u, py + dy * u)
                box = d.textbbox(pos, text, font=font, anchor=anchor, stroke_width=sw)
                if all(box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]
                       for b in placed):
                    d.text(pos, text, font=font, fill=fill, anchor=anchor, stroke_width=sw,
                           stroke_fill=BG)
                    if key:
                        self.label_boxes[key[0]] = box
                    placed.append(box)
                    break
