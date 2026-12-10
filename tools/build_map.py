"""Build src/flightboard/data/usmap.bin.gz from public-domain US map data.

Sources (download and unzip into one folder first):
  Census cb_2023_us_state_500k        state outlines (land and coast)
  Census tl_2023_us_primaryroads      interstates and US highways
  Census 2023_Gaz_place_national      towns and cities
  Natural Earth ne_10m_lakes          large lakes

    python tools/build_map.py <folder>      (needs: pip install pyshp)
"""

from __future__ import annotations

import gzip
import struct
import sys
from pathlib import Path

import shapefile  # pyshp

OUT = Path(__file__).parent.parent / "src/flightboard/data/usmap.bin.gz"
TOL = {"land": 0.0006, "lake": 0.0008, "road": 0.0006}   # degrees (~60-90 m)
LAND, LAKE, ROAD = 0, 1, 2


def simplify(pts, tol):
    """Douglas-Peucker, iterative."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    t2 = tol * tol
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        L = dx * dx + dy * dy
        best, idx = -1.0, -1
        for i in range(a + 1, b):
            x, y = pts[i]
            if L == 0:
                d = (x - x1) ** 2 + (y - y1) ** 2
            else:
                t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / L))
                d = (x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2
            if d > best:
                best, idx = d, i
        if best > t2:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def parts(shape):
    idx = list(shape.parts) + [len(shape.points)]
    return [shape.points[idx[i]:idx[i + 1]] for i in range(len(idx) - 1)]


def feature(kind, tag, label, pts):
    q = [(round(x * 1e5), round(y * 1e5)) for x, y in pts]
    xs, ys = [p[0] for p in q], [p[1] for p in q]
    lb = label.encode()[:40]
    head = struct.pack("<BBB4iI", kind, tag, len(lb), min(xs), min(ys), max(xs), max(ys), len(q))
    return head + lb + b"".join(struct.pack("<ii", *p) for p in q)


def main(src: Path) -> None:
    feats, n = [], {"land": 0, "lake": 0, "road": 0}
    for rec in shapefile.Reader(str(src / "cb_2023_us_state_500k")).iterShapes():
        for ring in parts(rec):
            s = simplify(ring, TOL["land"])
            if len(s) >= 3:
                feats.append(feature(LAND, 0, "", s)); n["land"] += len(s)
    for sr in shapefile.Reader(str(src / "ne_10m_lakes")).iterShapeRecords():
        x0, y0, x1, y1 = sr.shape.bbox
        if x1 < -180 or x0 > -60 or y1 < 15 or y0 > 72:
            continue
        for ring in parts(sr.shape):
            s = simplify(ring, TOL["lake"])
            if len(s) >= 3:
                feats.append(feature(LAKE, 0, "", s)); n["lake"] += len(s)
    for sr in shapefile.Reader(str(src / "tl_2023_us_primaryroads")).iterShapeRecords():
        typ = sr.record["RTTYP"]
        if typ not in ("I", "U"):
            continue
        name = (sr.record["FULLNAME"] or "").replace("I- ", "I-").replace("US Hwy ", "US ")
        for line in parts(sr.shape):
            s = simplify(line, TOL["road"])
            if len(s) >= 2:
                feats.append(feature(ROAD, 1 if typ == "I" else 2, name, s)); n["road"] += len(s)

    places = []
    lines = (src / "2023_Gaz_place_national.txt").read_text(encoding="latin-1").splitlines()
    cols = [c.strip() for c in lines[0].split("\t")]
    for line in lines[1:]:
        r = dict(zip(cols, (v.strip() for v in line.split("\t"))))
        name = r["NAME"]
        for suffix in (" city", " town", " village", " CDP", " borough", " municipality"):
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
        rank = int(float(r["ALAND_SQMI"]) * 10)
        lb = name.encode()[:40]
        places.append(struct.pack("<iiIB", round(float(r["INTPTLONG"]) * 1e5),
                                  round(float(r["INTPTLAT"]) * 1e5), rank, len(lb)) + lb)

    body = b"USMAP1" + struct.pack("<II", len(feats), len(places)) + b"".join(feats) + b"".join(places)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(gzip.compress(body, 9))
    print(f"{len(feats)} features, {n} points, {len(places)} places -> {OUT} "
          f"({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
