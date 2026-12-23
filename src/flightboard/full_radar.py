"""Edge-to-edge LCD radar with selectable aircraft and cached translucent layers."""

import math

from PIL import Image, ImageDraw

from . import render as r, usmap
from .aircraft import describe
from .radar import RadarView, SWEEP, SWEEP_STEP, TEXT, TRAIL_DEG, alt_color

INK = (5, 19, 30)
MIST = (183, 211, 218)
GOLD = (255, 215, 110)


def _text(d, xy, value, width, size, color=TEXT, bold=False, anchor="lm"):
    font = r._fit(d, value, width, size, 12, bold)
    if d.textlength(value, font=font) > width:
        while value and d.textlength(value + "...", font=font) > width:
            value = value[:-1]
        value += "..."
    d.text(xy, value, font=font, fill=color, anchor=anchor)


class FullRadar(RadarView):
    min_glow = 0.72

    def _geometry(self, pad):
        w, h = self.panel.width, self.panel.height
        self.cx, self.cy = round(w * .36), round(h * .52)
        self.R = min(h * .45, w * .31)
        self.rx, self.ry = self.R * self.sx, self.R * self.sy
        self.proj = usmap.projector(self.lat, self.lon, self.range_mi, self.R,
                                    self.cx, self.cy, scale=(self.sx, self.sy))
        # Crop a larger geographic area so the coastline continues past the range rings.
        extent = math.ceil(math.hypot((w - self.cx) / self.sx, self.cy / self.sy))
        bounds = (extent + (10-self.cx)/self.sx, extent + (78*self.u-self.cy)/self.sy,
                  extent + (w*.68-self.cx)/self.sx, extent + (h-12-self.cy)/self.sy)
        disc = usmap.render_circle(
            self.lat, self.lon, self.range_mi * extent / self.R, 2 * extent,
            r._font(12 * self.u), style=usmap.Style(place=(104, 145, 139)),
            max_labels=16, label_bounds=bounds, detail_radius=self.R)
        self._map = disc.transform((w, h), Image.Transform.AFFINE,
            (1 / self.sx, 0, extent - self.cx / self.sx,
             0, 1 / self.sy, extent - self.cy / self.sy),
            Image.Resampling.BILINEAR).convert("RGB")
        self.extent = extent
        self.flights = {}
        self.rows = {}
        self.popup = None
        self.details = False
        self.overlay = None
        self.last_info = None
        self.lookup = None

    @property
    def map_box(self):
        return (0, 0, self.panel.width, self.panel.height)

    def _paint_sweep(self, img, step):
        # Cache only the visible wedge. Most bearings cover a fraction of the LCD.
        if step not in self._sweeps:
            w, h = img.size
            mask = Image.new("L", (w, h))
            d = ImageDraw.Draw(mask)
            origin = (self.cx, self.cy)

            def tip(deg):
                angle = math.radians(deg)
                return (self.cx + self.extent * self.sx * math.sin(angle),
                        self.cy - self.extent * self.sy * math.cos(angle))

            angle = step * SWEEP_STEP
            prev = tip(angle - TRAIL_DEG)
            for i in range(1, 71):
                end = tip(angle - TRAIL_DEG * (1 - i / 70))
                d.polygon([origin, prev, end], fill=round(95 * (i / 70) ** 2.2))
                prev = end
            d.line([origin, prev], fill=224, width=3)
            box = mask.getbbox()
            self._sweeps[step] = box, mask.crop(box)
        box, mask = self._sweeps[step]
        img.paste(SWEEP, box, mask)

    def clear_selection(self):
        if self.lookup is not None:
            self.lookup.cancel()
            self.lookup = None
        self.selected = None
        self.details = False
        self.overlay = None
        self.popup = None

    def tap(self, fx, fy):
        x, y = fx * self.panel.width, fy * self.panel.height
        if self.details:
            self.clear_selection()
            return
        hit = next((key for key, (l, t, right, b) in self.rows.items()
                    if l <= x <= right and t <= y <= b), None)
        if hit is None:
            near = [(math.hypot(x - px, y - py), key) for key, (px, py) in self.targets.items()]
            if near and min(near)[0] <= 19 * self.u:
                hit = min(near)[1]
            else:
                hit = next((key for key, (l, t, right, b) in self.label_boxes.items()
                            if l <= x <= right and t <= y <= b), None)
        self.details = hit is not None and self.selected == hit
        self.selected = hit
        self.overlay = None

    def _draw_base(self, now):
        self.inside = [p for p in self.planes if p[0] <= self.range_mi]
        if self.selected not in {a.hex for _, _, a in self.inside}:
            self.clear_selection()
        self.overlay = None
        img = self._map.copy()
        d = ImageDraw.Draw(img)
        x, y, u = self.cx, self.cy, self.u
        ring = (56, 133, 114)
        for n in range(1, 4):
            dx, dy = self.rx * n / 3, self.ry * n / 3
            d.ellipse((x-dx, y-dy, x+dx, y+dy), outline=ring)
            d.text((x+6*u, y-dy+4*u), f"{self.range_mi*n/3:.0f} mi",
                   font=r._font(12*u), fill=MIST, stroke_width=2, stroke_fill=INK)
        for deg in range(0, 360, 5):
            rad = math.radians(deg)
            dx, dy = self.rx * math.sin(rad), self.ry * math.cos(rad)
            k = .964 if deg % 30 == 0 else .985
            d.line((x+dx*k, y+dy*k, x+dx, y+dy), fill=MIST)
        d.text((x, y-self.ry-4*u), "N", fill=TEXT, anchor="md", font=r._font(16*u, True))
        d.polygon([(x,y-8), (x+8,y), (x,y+8), (x-8,y)], fill=GOLD, outline=INK)
        self.now = now
        return img

    def _list(self):
        w, h, u = self.panel.width, self.panel.height, self.u
        layer = Image.new("RGBA", (w, h))
        d = ImageDraw.Draw(layer)
        _text(d, (18*u, 26*u), "sky map", w*.25, 29*u, bold=True)
        _text(d, (18*u, 55*u), f"{self.range_mi:g} mi  /  {r._clock(self.now)}", w*.28, 15*u, MIST)
        r._draw_header_buttons(d, self.panel, u, 30*u, TEXT, 16*u)
        left, right = round(w*.694), w-round(12*u)
        width = right-left
        top, step = 88*u, 56*u
        _text(d, (left, top-15*u), f"NEAREST   /   {len(self.inside)} IN RANGE",
              width, 13*u, MIST, True)
        self.rows = {}
        rows = self.inside[:6]
        chosen = next((p for p in self.inside if p[2].hex == self.selected), None)
        if chosen and chosen not in rows:
            rows[-1] = chosen
        if not rows:
            _text(d, (left, top+20*u), "No aircraft in range", width, 17*u)
        for i, (dist, brg, a) in enumerate(rows):
            y = top + i*step
            active = a.hex == self.selected
            box = (left, y, right, y+step-4*u)
            self.rows[a.hex] = box
            color = alt_color(a.altitude_ft)
            d.rounded_rectangle(box, radius=9*u, fill=INK + (255 if active else 166,),
                                outline=color if active else None, width=2)
            d.rounded_rectangle((left+8*u, y+10*u, left+11*u, y+42*u), 2, fill=color)
            tx = left+19*u
            _text(d, (tx, y+16*u), a.callsign or a.registration or a.hex.upper(),
                  width*.5, 18*u, TEXT+(255 if active else 226,), True)
            _text(d, (right-9*u, y+16*u), f"{dist:.1f} mi {r._compass(brg)}",
                  width*.38, 14*u, TEXT if active else MIST, anchor="rm")
            values = [f"{a.altitude_ft:,} ft" if a.altitude_ft is not None else "",
                      f"{a.speed_kt:.0f} kt" if a.speed_kt is not None else ""]
            _text(d, (tx, y+36*u), "   /   ".join(filter(None, values)),
                  width-28*u, 14*u, TEXT if active else MIST+(230,))
        hint = "Tap again for details" if chosen else "Tap a plane or callsign"
        if self.details:
            hint = "Tap anywhere to close"
        _text(d, (left, h-24*u), hint, width, 14*u, SWEEP if chosen else MIST)
        self.popup = self._details(*chosen) if self.details and chosen else None
        # Leave the central map out of the alpha blend on every animation frame.
        boxes = [(0, 0, round(w*.31), round(76*u)), (left-2, 0, w, h)]
        return [(box, layer.crop(box)) for box in boxes]

    def _details(self, dist, brg, a):
        u = self.u
        f = self.last_info
        name, _ = describe(a.type_code, a.category)
        code = a.type_code or (f and f.aircraft_type)
        aircraft = (f and f.aircraft_name) or name or code

        def airport(key):
            return " ".join(filter(None, (getattr(f, key, None), getattr(f, key+"_city", None))))

        rows = [
            ("Operator", getattr(f, "airline", None)),
            ("From", airport("origin")),
            ("To", airport("destination")),
            ("Aircraft", aircraft),
            ("Type / category", "  /  ".join(filter(None, (code, a.category)))),
            ("Registration", a.registration or getattr(f, "registration", None)),
            ("ICAO address", a.hex.upper()),
            ("Altitude", f"{a.altitude_ft:,} ft" if a.altitude_ft is not None else None),
            ("Ground speed", f"{a.speed_kt:.0f} kt" if a.speed_kt is not None else None),
            ("Track", f"{a.track_deg:.0f}° {r._compass(a.track_deg)}" if a.track_deg is not None else None),
            ("From home", f"{dist:.1f} mi  /  {brg:.0f}° {r._compass(brg)}"),
            ("Position", f"{a.lat:.5f}, {a.lon:.5f}"),
        ]
        rows = [(k, v) for k, v in rows if v]
        w = round(min(self.panel.width*.62, 435*u))
        h = round((85+25*len(rows))*u)
        card = Image.new("RGBA", (w, h))
        d = ImageDraw.Draw(card)
        col = alt_color(a.altitude_ft)
        d.rounded_rectangle((0, 0, w-1, h-1), 14*u, fill=INK+(249,), outline=col, width=2)
        _text(d, (16*u, 26*u), a.callsign or a.registration or a.hex.upper(), w-75*u, 25*u, col, True)
        for sign in (-1, 1):
            d.line((w-33*u, (26-7*sign)*u, w-19*u, (26+7*sign)*u), fill=TEXT, width=3)
        for i, (k, v) in enumerate(rows):
            y = (60+i*25)*u
            _text(d, (16*u, y), k, w*.31, 14*u, MIST)
            _text(d, (w-16*u, y), v, w*.61, 16*u, TEXT, True, "rm")
        _text(d, (16*u, h-18*u), "Tap anywhere to close", w-32*u, 13*u, MIST)
        return card

    def frame(self, t):
        img = super().frame(t)
        info = self.flights.get(self.selected, (None,))[0] if self.details else None
        if info is None and self.details and self.lookup is not None and self.lookup.done():
            if not self.lookup.cancelled() and self.lookup.exception() is None:
                info = self.lookup.result()
        if self.overlay is None or info != self.last_info:
            self.last_info = info
            self.overlay = self._list()
        for box, layer in self.overlay:
            img.paste(layer, box, layer)
        if self.popup:
            img.paste(self.popup, (self.cx-self.popup.width//2, self.cy-self.popup.height//2), self.popup)
        return img
