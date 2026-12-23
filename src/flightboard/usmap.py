"""Offline US base map (built by tools/build_map.py from public-domain Census and
Natural Earth data): land, lakes, interstates/US highways and place names, drawn as a
circle around any location at any radius.
"""

from __future__ import annotations

import gzip
import math
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DATA = Path(__file__).parent / "data" / "usmap.bin.gz"
LAND, LAKE, ROAD = 0, 1, 2
MI_PER_DEG_LAT = 69.0
HEAD = struct.Struct("<BBB4iI")
PLACE = struct.Struct("<iiIB")


@dataclass(frozen=True)
class Style:
    water: tuple = (9, 26, 42)
    land: tuple = (18, 38, 30)
    coast: tuple = (52, 104, 84)
    road_i: tuple = (120, 96, 40)
    road_us: tuple = (78, 70, 44)
    place: tuple = (128, 160, 146)
    place_dot: tuple = (96, 130, 116)


@dataclass
class _Feature:
    kind: int
    tag: int
    label: str
    bbox: tuple[int, int, int, int]
    offset: int
    count: int


class USMap:
    def __init__(self, path: Path = DATA):
        self.raw = gzip.decompress(path.read_bytes())
        assert self.raw[:6] == b"USMAP1", "not a usmap file"
        nf, np_ = struct.unpack_from("<II", self.raw, 6)
        pos = 14
        self.features: list[_Feature] = []
        for _ in range(nf):
            kind, tag, ll, x0, y0, x1, y1, n = HEAD.unpack_from(self.raw, pos)
            pos += HEAD.size
            label = self.raw[pos:pos + ll].decode()
            pos += ll
            self.features.append(_Feature(kind, tag, label, (x0, y0, x1, y1), pos, n))
            pos += 8 * n
        self.places: list[tuple[float, float, int, str]] = []
        for _ in range(np_):
            x, y, rank, ll = PLACE.unpack_from(self.raw, pos)
            pos += PLACE.size
            self.places.append((x / 1e5, y / 1e5, rank, self.raw[pos:pos + ll].decode()))
            pos += ll

    def points(self, f: _Feature) -> list[tuple[float, float]]:
        return [(x / 1e5, y / 1e5) for x, y in struct.iter_unpack(
            "<ii", self.raw[f.offset:f.offset + 8 * f.count])]

    def near(self, lon0: float, lat0: float, dlon: float, dlat: float):
        x0, x1 = (lon0 - dlon) * 1e5, (lon0 + dlon) * 1e5
        y0, y1 = (lat0 - dlat) * 1e5, (lat0 + dlat) * 1e5
        for f in self.features:
            fx0, fy0, fx1, fy1 = f.bbox
            if fx1 >= x0 and fx0 <= x1 and fy1 >= y0 and fy0 <= y1:
                yield f


@lru_cache(maxsize=1)
def load() -> USMap | None:
    try:
        return USMap()
    except (OSError, AssertionError):
        return None


def projector(lat0: float, lon0: float, radius_mi: float, r_px: float, cx: float, cy: float,
              *, scale: tuple[float, float] = (1.0, 1.0)):
    """lat/lon → pixel, flat-earth around the center (fine at a few dozen miles)."""
    kx = r_px / radius_mi * MI_PER_DEG_LAT * math.cos(math.radians(lat0)) * scale[0]
    ky = r_px / radius_mi * MI_PER_DEG_LAT * scale[1]

    def proj(lon: float, lat: float) -> tuple[float, float]:
        return cx + (lon - lon0) * kx, cy - (lat - lat0) * ky
    return proj


def render_circle(lat0: float, lon0: float, radius_mi: float, diameter: int,
                  font: ImageFont.FreeTypeFont | None = None, style: Style = Style(),
                  max_labels: int = 9, *, label_bounds=None, detail_radius=None) -> Image.Image:
    """An RGBA disc of the map around (lat0, lon0); transparent outside the circle."""
    m = load()
    D = diameter
    r = D / 2
    img = Image.new("RGB", (D, D), style.water)
    if m is not None:
        d = ImageDraw.Draw(img)
        proj = projector(lat0, lon0, radius_mi, r, r, r)
        dlat = radius_mi / MI_PER_DEG_LAT * 1.05
        dlon = dlat / max(math.cos(math.radians(lat0)), 0.2)
        near = list(m.near(lon0, lat0, dlon, dlat))
        lw = max(1, round((detail_radius or r) / 200))
        for kind in (LAND, LAKE):
            for f in near:
                if f.kind == kind:
                    pts = [proj(*p) for p in m.points(f)]
                    fill = style.land if kind == LAND else style.water
                    d.polygon(pts, fill=fill, outline=style.coast, width=lw)
        for tag, col, w in ((2, style.road_us, lw), (1, style.road_i, lw + 1)):
            for f in near:
                if f.kind == ROAD and f.tag == tag:
                    d.line([proj(*p) for p in m.points(f)], fill=col, width=w, joint="curve")
        if font is not None:
            _labels(d, m, proj, lon0, lat0, dlon, dlat, r, font, style, max_labels, label_bounds, detail_radius)
    mask = Image.new("L", (D, D), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, D - 1, D - 1], fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


def _labels(d, m: USMap, proj, lon0, lat0, dlon, dlat, r, font, style, max_labels,
            label_bounds=None, detail_radius=None) -> None:
    cands = [p for p in m.places
             if abs(p[0] - lon0) < dlon and abs(p[1] - lat0) < dlat]
    cands.sort(key=lambda p: -p[2])
    boxes: list[tuple[float, float, float, float]] = []
    dot = max(2, (detail_radius or r) / 120)
    for lon, lat, _, name in cands:
        if len(boxes) >= max_labels:
            break
        x, y = proj(lon, lat)
        if (x - r) ** 2 + (y - r) ** 2 > (r * 0.86) ** 2:
            continue
        w = d.textlength(name, font=font)
        box = (x - dot, y - font.size * 0.6, x + dot + 6 + w, y + font.size * 0.6)
        if (box[2] - r) ** 2 + (y - r) ** 2 > (r * 0.94) ** 2:   # label must fit inside
            continue
        if label_bounds:
            l, t, right, bottom = label_bounds
            if box[0] < l or box[1] < t or box[2] > right or box[3] > bottom:
                continue
        if any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1]
               for b in boxes):
            continue
        boxes.append(box)
        d.ellipse([x - dot, y - dot, x + dot, y + dot], fill=style.place_dot)
        d.text((x + dot + 5, y), name, font=font, fill=style.place, anchor="lm")
