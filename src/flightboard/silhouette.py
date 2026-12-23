"""Simple side-view plane silhouettes, nose pointing right (toward the destination).

Original, generic shapes built from polygons, one per broad aircraft kind. They're
drawn in a 100 x 36 unit frame and scaled into the target box.
"""

from __future__ import annotations

from PIL import ImageDraw

from .aircraft import BIZJET, HELI, NARROW, PISTON_HIGH, PISTON_LOW, REGIONAL, TURBOPROP, WIDE

FRAME_W, FRAME_H = 100, 36

# Each shape: ("poly", [(x, y), ...]) | ("rrect", (x0, y0, x1, y1), radius)
#           | ("ellipse", (x0, y0, x1, y1)) | ("line", [(x, y), ...], width)

_AIRLINER = [
    ("rrect", (6, 14, 94, 24), 5),                       # fuselage
    ("ellipse", (86, 14, 100, 24)),                      # nose
    ("poly", [(1, 13), (20, 14), (20, 22), (10, 21)]),   # tail cone, upswept
    ("poly", [(2, 14), (3, 1), (9, 1), (22, 14)]),       # fin
    ("poly", [(0, 16), (11, 15), (13, 17), (1, 18)]),    # tailplane
    ("poly", [(34, 22), (60, 21), (50, 25), (28, 26)]),  # wing root
    ("rrect", (47, 24, 62, 30), 3),                      # engine
    ("poly", [(52, 22), (56, 22), (56, 25), (52, 25)]),  # pylon
]

_WIDE = [
    ("rrect", (5, 12, 94, 25), 6),
    ("ellipse", (84, 12, 100, 25)),
    ("poly", [(0, 11), (20, 12), (20, 23), (9, 21)]),
    ("poly", [(1, 12), (2, 0), (9, 0), (23, 12)]),
    ("poly", [(0, 15), (12, 14), (14, 16), (1, 17)]),
    ("poly", [(32, 23), (62, 22), (52, 27), (24, 28)]),
    ("rrect", (46, 25, 64, 33), 4),
    ("poly", [(53, 23), (57, 23), (57, 26), (53, 26)]),
]

_REGIONAL = [  # rear-mounted engines, T-tail
    ("rrect", (8, 15, 94, 23), 4),
    ("ellipse", (87, 15, 100, 23)),
    ("poly", [(3, 14), (22, 15), (22, 22), (12, 21)]),
    ("poly", [(4, 15), (6, 2), (12, 2), (22, 15)]),
    ("poly", [(1, 1), (15, 0), (16, 3), (2, 4)]),        # T-tail stabilizer
    ("poly", [(40, 22), (62, 21), (54, 24), (34, 25)]),
    ("rrect", (17, 10, 33, 16), 3),                      # rear engine
    ("poly", [(24, 15), (28, 15), (28, 17), (24, 17)]),
]

_BIZJET = [
    ("rrect", (14, 15, 92, 23), 4),
    ("poly", [(84, 15), (100, 20), (84, 23)]),           # pointy nose
    ("poly", [(8, 14), (28, 15), (28, 22), (16, 21)]),
    ("poly", [(9, 15), (11, 2), (17, 2), (27, 15)]),
    ("poly", [(6, 1), (20, 0), (21, 3), (7, 4)]),
    ("poly", [(46, 22), (66, 21), (58, 24), (40, 25)]),
    ("rrect", (22, 10, 37, 16), 3),
    ("poly", [(28, 15), (32, 15), (32, 17), (28, 17)]),
]

_TURBOPROP = [  # high wing, under-wing nacelle, propeller
    ("rrect", (8, 15, 92, 24), 4),
    ("ellipse", (84, 15, 98, 24)),
    ("poly", [(3, 14), (22, 15), (22, 22), (12, 21)]),
    ("poly", [(4, 15), (6, 1), (12, 1), (24, 15)]),
    ("poly", [(1, 1), (15, 0), (16, 3), (2, 4)]),
    ("poly", [(40, 12), (66, 12), (66, 15), (40, 15)]),  # wing on top
    ("rrect", (52, 13, 68, 19), 3),                      # nacelle
    ("line", [(69, 5), (69, 27)], 1.6),                  # prop disc edge
    ("ellipse", (67, 14, 71, 18)),                       # spinner
]

_PISTON_HIGH = [  # high-wing single (Cessna-style)
    ("poly", [(8, 17), (60, 13), (86, 14), (92, 16), (92, 23), (84, 25),
              (56, 24), (8, 20)]),                       # tapering fuselage
    ("poly", [(54, 13), (62, 9), (78, 9), (84, 14)]),    # cabin
    ("poly", [(50, 8), (82, 8), (82, 10), (50, 10)]),    # wing on top
    ("line", [(64, 10), (60, 22)], 1.2),                 # strut
    ("poly", [(3, 17), (6, 4), (12, 4), (22, 16)]),      # fin
    ("poly", [(1, 18), (14, 17), (15, 19), (2, 20)]),
    ("line", [(94, 4), (94, 32)], 1.6),                  # prop
    ("ellipse", (91, 16, 97, 22)),                       # spinner
    ("line", [(80, 24), (82, 31)], 1.2), ("ellipse", (79, 29, 85, 34)),   # nose gear
    ("line", [(62, 23), (58, 31)], 1.2), ("ellipse", (55, 29, 61, 34)),   # main gear
]

_PISTON_LOW = [  # low-wing single (Piper/Cirrus-style)
    ("poly", [(8, 17), (60, 14), (86, 15), (92, 17), (92, 23), (84, 25),
              (56, 25), (8, 20)]),
    ("poly", [(56, 14), (64, 8), (78, 8), (86, 15)]),    # bubble canopy
    ("poly", [(50, 23), (80, 23), (80, 26), (50, 26)]),  # wing underneath
    ("poly", [(3, 17), (6, 4), (12, 4), (22, 16)]),
    ("poly", [(1, 18), (14, 17), (15, 19), (2, 20)]),
    ("line", [(94, 4), (94, 32)], 1.6),
    ("ellipse", (91, 16, 97, 22)),
    ("line", [(80, 24), (82, 31)], 1.2), ("ellipse", (79, 29, 85, 34)),
    ("line", [(64, 25), (62, 31)], 1.2), ("ellipse", (59, 29, 65, 34)),
]

_HELI = [
    ("ellipse", (46, 9, 88, 30)),                        # cabin
    ("poly", [(2, 15), (50, 14), (50, 21), (2, 18)]),    # tail boom
    ("poly", [(0, 8), (5, 8), (8, 17), (3, 17)]),        # tail fin
    ("ellipse", (0, 10, 8, 18)),                         # tail rotor hub area
    ("rrect", (64, 4, 68, 10), 1),                       # mast
    ("line", [(26, 4), (100, 4)], 1.6),                  # main rotor
    ("line", [(56, 29), (54, 34)], 1.2), ("line", [(78, 29), (80, 34)], 1.2),
    ("line", [(44, 34), (90, 34)], 1.6),                 # skid
]

SHAPES = {NARROW: _AIRLINER, WIDE: _WIDE, REGIONAL: _REGIONAL, BIZJET: _BIZJET,
          TURBOPROP: _TURBOPROP, PISTON_HIGH: _PISTON_HIGH, PISTON_LOW: _PISTON_LOW,
          HELI: _HELI, "ufo": [("ellipse", (25, 3, 75, 25)), ("ellipse", (3, 14, 97, 33))]}


def draw(d: ImageDraw.ImageDraw, kind: str, box: tuple[float, float, float, float],
         fill) -> None:
    """Draw the silhouette for `kind`, centered and aspect-fit in box (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = box
    s = min((x1 - x0) / FRAME_W, (y1 - y0) / FRAME_H)
    ox = x0 + ((x1 - x0) - FRAME_W * s) / 2
    oy = y0 + ((y1 - y0) - FRAME_H * s) / 2

    def p(x, y):
        return (ox + x * s, oy + y * s)

    for shape in SHAPES.get(kind, _AIRLINER):
        k = shape[0]
        if k == "poly":
            d.polygon([p(*pt) for pt in shape[1]], fill=fill)
        elif k == "ellipse":
            a, b, c, e = shape[1]
            d.ellipse([*p(a, b), *p(c, e)], fill=fill)
        elif k == "rrect":
            a, b, c, e = shape[1]
            d.rounded_rectangle([*p(a, b), *p(c, e)], radius=shape[2] * s, fill=fill)
        elif k == "line":
            d.line([p(*pt) for pt in shape[1]], fill=fill, width=max(1, round(shape[2] * s)))


# --- role-tagged parts for the full-color illustrations (art.plane) -------------------
# (role, shape, args...). Roles: body, fin, tailplane, wing, wing_far, engine, pylon,
# canopy, prop, gear, rotor. Same 100 x 36 frame, nose to the right.

PARTS = {
    NARROW: [
        ("wing_far", "poly", [(36, 19), (52, 18), (64, 12), (60, 12)]),
        ("tailplane", "poly", [(1, 15), (13, 14.5), (15, 17), (2, 18)]),
        ("body", "rrect", (8, 13.5, 93, 23.5), 5),
        ("body", "poly", [(1, 13.6), (20, 13.5), (20, 22.5), (12, 21), (4, 17)]),
        ("body", "poly", [(86, 13.5), (93, 14.2), (99, 17.5), (99.5, 19.5), (96, 22.4), (88, 23.5)]),
        ("fin", "poly", [(2, 14), (4, 1.5), (10, 1.5), (23, 14)]),
        ("wing", "poly", [(33, 21.5), (60, 20.5), (52, 26), (28, 27.5)]),
        ("pylon", "poly", [(51, 21.5), (56, 21.5), (57, 25), (52, 25)]),
        ("engine", "rrect", (46, 24, 62, 30), 3),
    ],
    WIDE: [
        ("wing_far", "poly", [(34, 18), (54, 17), (68, 10), (63, 10)]),
        ("tailplane", "poly", [(0, 14.5), (13, 14), (15, 16.5), (1, 17.5)]),
        ("body", "rrect", (7, 12, 93, 25), 6.5),
        ("body", "poly", [(0, 11.5), (20, 12), (20, 23.5), (11, 21.5), (3, 16)]),
        ("body", "poly", [(85, 12), (93, 12.8), (99, 16.5), (99.5, 19.5), (96, 23.5), (87, 25)]),
        ("fin", "poly", [(1, 12), (3, 0), (10, 0), (24, 12)]),
        ("wing", "poly", [(31, 23), (62, 22), (52, 27.5), (24, 29)]),
        ("pylon", "poly", [(52, 23), (57, 23), (58, 26.5), (53, 26.5)]),
        ("engine", "rrect", (45, 25, 64, 33.5), 4),
    ],
    REGIONAL: [
        ("wing_far", "poly", [(40, 19), (56, 18.5), (66, 14), (62, 14)]),
        ("body", "rrect", (9, 15, 93, 23), 4),
        ("body", "poly", [(3, 14.5), (22, 15), (22, 22), (13, 21), (6, 18)]),
        ("body", "poly", [(87, 15), (93, 15.5), (99, 18), (99.5, 19.5), (96, 22), (89, 23)]),
        ("fin", "poly", [(4, 15), (6, 2), (12, 2), (22, 15)]),
        ("tailplane", "poly", [(1, 1.2), (15, 0.5), (16, 3), (2, 3.8)]),
        ("wing", "poly", [(40, 22), (62, 21), (54, 24.5), (34, 25.5)]),
        ("pylon", "poly", [(24, 14.5), (29, 14.5), (29, 16.5), (24, 16.5)]),
        ("engine", "rrect", (17, 10, 33, 15.8), 3),
    ],
    BIZJET: [
        ("wing_far", "poly", [(46, 19), (60, 18.5), (68, 14), (64, 14)]),
        ("body", "rrect", (15, 15, 90, 23), 4),
        ("body", "poly", [(8, 14), (28, 15), (28, 22), (17, 21), (10, 18)]),
        ("body", "poly", [(82, 15), (92, 16), (100, 19.5), (92, 22.6), (82, 23)]),
        ("fin", "poly", [(9, 15), (11, 2), (17, 2), (27, 15)]),
        ("tailplane", "poly", [(6, 1.2), (20, 0.5), (21, 3), (7, 3.8)]),
        ("wing", "poly", [(46, 22), (66, 21), (58, 24.5), (40, 25.5)]),
        ("pylon", "poly", [(28, 14.5), (32, 14.5), (32, 16.5), (28, 16.5)]),
        ("engine", "rrect", (22, 10, 37, 15.8), 3),
    ],
    TURBOPROP: [
        ("body", "rrect", (9, 15, 92, 24), 4),
        ("body", "poly", [(3, 14.5), (22, 15), (22, 22), (12, 21), (5, 18)]),
        ("body", "poly", [(85, 15), (92, 15.5), (97.5, 18.5), (97.5, 21), (94, 23.5), (86, 24)]),
        ("fin", "poly", [(4, 15), (6, 1), (12, 1), (24, 15)]),
        ("tailplane", "poly", [(1, 1.2), (15, 0.5), (16, 3), (2, 3.8)]),
        ("wing", "rrect", (40, 11.5, 67, 15), 1.5),
        ("engine", "rrect", (52, 12.5, 69, 19.5), 3),
        ("prop", "rrect", (69, 4, 70.6, 28), 0.8),
        ("gear", "ellipse", (67.5, 14.5, 72, 18)),
    ],
    PISTON_HIGH: [
        ("body", "poly", [(8, 17), (60, 13), (86, 14), (92, 16), (92, 23), (84, 25),
                          (56, 24), (8, 20)]),
        ("canopy", "poly", [(56, 13.5), (63, 9.6), (77, 9.6), (82, 14)]),
        ("fin", "poly", [(3, 17), (6, 4), (12, 4), (22, 16)]),
        ("tailplane", "poly", [(1, 18), (14, 17), (15, 19), (2, 20)]),
        ("wing", "rrect", (50, 7.6, 83, 10.2), 1.2),
        ("gear", "line", [(64, 10), (60, 22)], 1.2),
        ("gear", "line", [(80, 24), (82, 31)], 1.2), ("gear", "ellipse", (79, 29, 85, 34)),
        ("gear", "line", [(62, 23), (58, 31)], 1.2), ("gear", "ellipse", (55, 29, 61, 34)),
        ("prop", "rrect", (93.5, 3, 95, 33), 0.7),
        ("engine", "ellipse", (91, 16, 97, 22)),
    ],
    PISTON_LOW: [
        ("body", "poly", [(8, 17), (60, 14), (86, 15), (92, 17), (92, 23), (84, 25),
                          (56, 25), (8, 20)]),
        ("canopy", "poly", [(57, 14.5), (64, 8.6), (77, 8.6), (85, 15)]),
        ("fin", "poly", [(3, 17), (6, 4), (12, 4), (22, 16)]),
        ("tailplane", "poly", [(1, 18), (14, 17), (15, 19), (2, 20)]),
        ("wing", "rrect", (50, 22.5, 81, 26), 1.2),
        ("gear", "line", [(80, 24), (82, 31)], 1.2), ("gear", "ellipse", (79, 29, 85, 34)),
        ("gear", "line", [(64, 25), (62, 31)], 1.2), ("gear", "ellipse", (59, 29, 65, 34)),
        ("prop", "rrect", (93.5, 3, 95, 33), 0.7),
        ("engine", "ellipse", (91, 16, 97, 22)),
    ],
    HELI: [
        ("body", "ellipse", (46, 9, 88, 30)),
        ("body", "poly", [(2, 15), (50, 13.5), (50, 21.5), (2, 18)]),
        ("canopy", "poly", [(70, 11), (84, 13), (88, 20), (72, 20)]),
        ("fin", "poly", [(0, 7), (5, 7), (9, 17.5), (3, 17.5)]),
        ("rotor", "rrect", (63.5, 4, 68.5, 10), 1),
        ("rotor", "rrect", (22, 3, 100, 4.8), 0.9),
        ("gear", "line", [(56, 29), (54, 34)], 1.2), ("gear", "line", [(78, 29), (80, 34)], 1.2),
        ("gear", "rrect", (42, 33.2, 92, 35), 0.9),
        ("prop", "ellipse", (-2, 9, 8, 19)),
    ],
}


# --- smoother airliner outlines (curves), used by the full-color art ------------------

def _bez(p0, p1, p2, p3, n=14):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def _fuselage(tail_x, nose_x, top, bot, upsweep=0.55, nose_len=11):
    """Closed outline: rounded nose (right), straight cabin, upswept tail cone (left)."""
    h = bot - top
    tail_top = top + h * 0.06
    tail_tip_y = top + h * (0.5 - upsweep * 0.45)
    pts = [(tail_x + 14, top)]
    pts += [(nose_x - nose_len, top)]
    pts += _bez((nose_x - nose_len, top), (nose_x - nose_len * 0.35, top),
                (nose_x, top + h * 0.28), (nose_x, top + h * 0.6))[1:]
    pts += _bez((nose_x, top + h * 0.6), (nose_x, top + h * 0.85),
                (nose_x - nose_len * 0.3, bot), (nose_x - nose_len * 0.9, bot))[1:]
    pts += [(tail_x + 26, bot)]
    pts += _bez((tail_x + 26, bot), (tail_x + 15, bot), (tail_x + 6, tail_tip_y + h * 0.35),
                (tail_x, tail_tip_y))[1:]
    pts += _bez((tail_x, tail_tip_y), (tail_x + 3, tail_top), (tail_x + 8, top),
                (tail_x + 14, top))[1:]
    return pts


def _fin(x, base_y, height, chord, sweep):
    """Swept fin with a curved dorsal fillet blending into the fuselage."""
    tip_y = base_y - height
    pts = [(x, base_y)]
    pts += [(x + sweep, tip_y), (x + sweep + chord * 0.42, tip_y)]
    pts += _bez((x + sweep + chord * 0.42, tip_y), (x + chord * 0.75, base_y - height * 0.45),
                (x + chord * 0.85, base_y - 1.5), (x + chord * 1.35, base_y))[1:]
    return pts


def _wing(root_x, root_y, span_drop, chord, sweep, winglet=True):
    """Near wing seen slightly from below: root at the fuselage, tip lower and further back."""
    tip_x = root_x - sweep
    tip_y = root_y + span_drop
    pts = [(root_x + chord, root_y), (root_x, root_y + 0.6),
           (tip_x, tip_y), (tip_x + chord * 0.32, tip_y - 0.6)]
    if winglet:
        pts += [(tip_x - 1.2, tip_y + 3.0), (tip_x + 1.6, tip_y + 3.0), (tip_x + chord * 0.4, tip_y)]
    pts += [(root_x + chord * 0.95, root_y + 1.6)]
    return pts


def _airliner(length_top, bot, fin_h, eng, wide=False):
    top = length_top
    body = _fuselage(2, 99.5, top, bot, upsweep=0.6, nose_len=12 if not wide else 13)
    h = bot - top
    parts = [
        ("wing_far", "poly", [(40, top + h * 0.55), (55, top + h * 0.5), (68, top - 4.5),
                              (64, top - 4.5)]),
        ("tailplane", "poly", [(1.5, top + h * 0.2), (8, top + h * 0.05), (17, top + h * 0.25),
                               (15, top + h * 0.38), (2.5, top + h * 0.36)]),
        ("body", "poly", body),
        ("fin", "poly", _fin(5, top + 0.4, fin_h, 22, 3.5)),
        ("wing", "poly", _wing(38, top + h * 0.72, 7.5 if not wide else 8.5, 22 if not wide else 25,
                               15 if not wide else 17)),
    ]
    ex0, ey0, ex1, ey1 = eng
    parts += [("pylon", "poly", [(ex0 + 4, ey0 + 0.5), (ex1 - 2, top + h * 0.78),
                                 (ex1 - 0.5, top + h * 0.8), (ex1 - 3, ey0 + 1.5)]),
              ("engine", "rrect", eng, (ey1 - ey0) / 2)]
    return parts


PARTS_SMOOTH = {
    NARROW: _airliner(13.5, 23.5, 12.5, (45, 24.4, 61, 30.4)),
    WIDE: _airliner(12, 25, 13.5, (43, 25.6, 63, 33.4), wide=True),
}


def _rear_jet(nose_len, top, bot, eng, fin_h, wing):
    h = bot - top
    return [
        ("wing_far", "poly", [(44, top + h * 0.55), (58, top + h * 0.5), (67, top - 3), (63, top - 3)]),
        ("body", "poly", _fuselage(3, 99.5, top, bot, upsweep=0.5, nose_len=nose_len)),
        ("fin", "poly", _fin(5, top + 0.4, fin_h, 17, 6)),
        ("tailplane", "poly", [(4.5, top - fin_h + 0.2), (10, top - fin_h - 0.8),
                               (22, top - fin_h + 0.6), (20, top - fin_h + 1.9), (5, top - fin_h + 1.6)]),
        ("wing", "poly", _wing(wing, top + h * 0.75, 6, 18, 12)),
        ("pylon", "poly", [(eng[0] + 5, eng[3] - 0.5), (eng[2] - 4, eng[3] - 0.5),
                           (eng[2] - 2, top + 1.2), (eng[0] + 7, top + 1.2)]),
        ("engine", "rrect", eng, (eng[3] - eng[1]) / 2),
    ]


PARTS_SMOOTH[REGIONAL] = _rear_jet(11, 15, 23, (15, 10.2, 32, 15.6), 12.5, 42)
PARTS_SMOOTH[BIZJET] = _rear_jet(16, 15.2, 22.8, (19, 10.6, 35, 15.6), 12.5, 47)
