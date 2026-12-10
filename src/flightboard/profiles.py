"""True-proportion side profiles of common airliners, built from published dimensions.

Each type is drawn with its length = 100 units, nose to the right, fuselage bottom at y=28,
so a 777 and an E175 show the same width but their own proportions: fuselage depth,
fin height and sweep, nose shape, engine size and position, and winglet style.
Output uses the role-tagged parts format of silhouette.PARTS (see art.plane).
"""

from __future__ import annotations

from dataclasses import dataclass

from .silhouette import _bez

BOTTOM = 28.0


@dataclass(frozen=True)
class Spec:
    name: str
    length_m: float
    height_m: float        # ground to fin tip
    fuselage_m: float      # fuselage depth
    fan_m: float           # engine nacelle diameter
    nose: str = "boeing"   # boeing | airbus | 787 | regional
    winglet: str = "none"  # none | blended | split | sharklet | raked | small
    fin_sweep: float = 0.85  # horizontal run of the fin's leading edge / fin height
    rear_engines: bool = False
    t_tail: bool = False
    wing_x: float = 0.40   # wing root position (fraction of length from the tail)
    engines: int = 2


TYPES: dict[str, Spec] = {
    "B737": Spec("Boeing 737-700", 33.6, 12.5, 3.76, 1.75, winglet="blended"),
    "B738": Spec("Boeing 737-800", 39.5, 12.5, 3.76, 1.75, winglet="blended"),
    "B739": Spec("Boeing 737-900", 42.1, 12.5, 3.76, 1.75, winglet="blended"),
    "B38M": Spec("Boeing 737 MAX 8", 39.5, 12.3, 3.76, 1.9, winglet="split"),
    "B39M": Spec("Boeing 737 MAX 9", 42.2, 12.3, 3.76, 1.9, winglet="split"),
    "A319": Spec("Airbus A319", 33.8, 11.8, 4.14, 1.9, nose="airbus", winglet="sharklet"),
    "A320": Spec("Airbus A320", 37.6, 11.8, 4.14, 1.9, nose="airbus", winglet="sharklet"),
    "A20N": Spec("Airbus A320neo", 37.6, 11.8, 4.14, 2.2, nose="airbus", winglet="sharklet"),
    "A321": Spec("Airbus A321", 44.5, 11.8, 4.14, 1.9, nose="airbus", winglet="sharklet"),
    "A21N": Spec("Airbus A321neo", 44.5, 11.8, 4.14, 2.2, nose="airbus", winglet="sharklet"),
    "BCS3": Spec("Airbus A220-300", 38.7, 11.5, 3.7, 2.0, nose="regional"),
    "B752": Spec("Boeing 757-200", 47.3, 13.6, 4.0, 2.2, winglet="blended", wing_x=0.42),
    "B763": Spec("Boeing 767-300", 54.9, 15.9, 5.41, 2.9, winglet="none"),
    "B788": Spec("Boeing 787-8", 56.7, 16.9, 5.9, 3.3, nose="787", winglet="raked"),
    "B789": Spec("Boeing 787-9", 62.8, 17.0, 5.9, 3.3, nose="787", winglet="raked"),
    "B77W": Spec("Boeing 777-300ER", 73.9, 18.5, 6.2, 3.9, winglet="raked"),
    "B772": Spec("Boeing 777-200", 63.7, 18.5, 6.2, 3.7, winglet="none"),
    "A332": Spec("Airbus A330-200", 58.8, 17.4, 5.64, 3.0, nose="airbus", winglet="small"),
    "A333": Spec("Airbus A330-300", 63.7, 16.8, 5.64, 3.0, nose="airbus", winglet="small"),
    "A359": Spec("Airbus A350-900", 66.8, 17.1, 6.1, 3.6, nose="787", winglet="raked"),
    "E75L": Spec("Embraer E175", 31.7, 9.7, 3.35, 1.6, nose="regional", winglet="small"),
    "E75S": Spec("Embraer E175", 31.7, 9.7, 3.35, 1.6, nose="regional", winglet="small"),
    "E170": Spec("Embraer E170", 29.9, 9.7, 3.35, 1.6, nose="regional", winglet="small"),
    "E190": Spec("Embraer E190", 36.2, 10.6, 3.35, 1.8, nose="regional", winglet="small"),
    "CRJ2": Spec("Bombardier CRJ200", 26.8, 6.2, 2.7, 1.3, nose="regional", rear_engines=True,
                 t_tail=True, winglet="small", wing_x=0.45, fin_sweep=1.1),
    "CRJ7": Spec("Bombardier CRJ700", 32.5, 7.3, 2.7, 1.4, nose="regional", rear_engines=True,
                 t_tail=True, winglet="small", wing_x=0.45, fin_sweep=1.1),
    "CRJ9": Spec("Bombardier CRJ900", 36.2, 7.5, 2.7, 1.4, nose="regional", rear_engines=True,
                 t_tail=True, winglet="small", wing_x=0.45, fin_sweep=1.1),
}
# Freighter and variant codes that share an outline.
for alias, base in (("B38X", "B38M"), ("B3XM", "B39M"), ("A21X", "A21N"), ("B78X", "B789"),
                    ("B77L", "B772"), ("A339", "A333"), ("E195", "E190"), ("BCS1", "BCS3")):
    TYPES.setdefault(alias, TYPES[base])


def spec_for(code: str | None) -> Spec | None:
    return TYPES.get((code or "").upper())


def parts(sp: Spec) -> list:
    k = 100 / sp.length_m                 # metres -> units
    h = sp.fuselage_m * k                 # fuselage depth
    bot, top = BOTTOM, BOTTOM - h
    gear = 1.9 * k                        # fuselage belly height above the ground
    fin_top = BOTTOM + gear - sp.height_m * k
    fin_top = max(fin_top, 0.6)

    # fuselage: nose to the right, tail cone sweeping up to the left
    nose_len = {"boeing": 1.75, "airbus": 1.45, "787": 2.1, "regional": 1.6}[sp.nose] * h
    cone = 3.0 * h if sp.nose != "regional" else 2.6 * h
    tail_tip_y = top + h * 0.22
    nx = 99.6
    blunt = {"boeing": (0.15, 0.55), "airbus": (0.45, 0.62), "787": (0.05, 0.6),
             "regional": (0.3, 0.58)}[sp.nose]
    body = [(cone, top), (nx - nose_len, top)]
    body += _bez((nx - nose_len, top), (nx - nose_len * blunt[0], top),
                 (nx, top + h * (blunt[1] - 0.3)), (nx, top + h * blunt[1]))[1:]
    body += _bez((nx, top + h * blunt[1]), (nx, top + h * 0.9),
                 (nx - nose_len * 0.3, bot), (nx - nose_len * 0.85, bot))[1:]
    body += [(cone * 1.05, bot)]
    body += _bez((cone * 1.05, bot), (cone * 0.6, bot), (h * 0.5, tail_tip_y + h * 0.35),
                 (0.4, tail_tip_y))[1:]
    body += [(0.4, tail_tip_y - h * 0.18)]
    body += _bez((0.4, tail_tip_y - h * 0.18), (cone * 0.3, top), (cone * 0.6, top),
                 (cone, top))[1:]

    # fin: root over the tail cone, swept leading edge, tip chord ~ 35% of the root
    fin_h = top - fin_top
    root = min(cone * 1.05, 18.0 if not sp.t_tail else 15.0, 3.6 * h)
    x0 = cone * 0.12
    lead_run = fin_h * sp.fin_sweep
    tip_c = root * (0.36 if not sp.t_tail else 0.5)
    fin = [(x0, top + 0.4), (x0 + lead_run * 0.35, fin_top), (x0 + lead_run * 0.35 + tip_c, fin_top)]
    fin += [(x0 + root * 0.78, top - fin_h * 0.15)]
    fin += _bez((x0 + root * 0.78, top - fin_h * 0.15), (x0 + root * 0.85, top - 0.2),
                (x0 + root * 0.95, top), (x0 + root * 1.35, top + 0.2))[1:]

    out = []
    # tailplane: low on the tail cone, or on top of the fin
    if sp.t_tail:
        ty = fin_top + 0.4
        tx = x0 + lead_run * 0.35
        out.append(("tailplane", "poly", [(tx - 3, ty + 0.9), (tx + 2, ty - 0.3),
                                          (tx + tip_c + 4, ty + 0.4), (tx + tip_c + 3, ty + 1.6),
                                          (tx - 2, ty + 1.7)]))
    else:
        ty = top + h * 0.3
        out.append(("tailplane", "poly", [(0.8, ty), (5.0, ty - h * 0.12),
                                          (10.5, ty + h * 0.05), (10, ty + h * 0.18),
                                          (1.2, ty + h * 0.2)]))

    # wing in true side view: a thin airfoil section at the root, below the centerline,
    # with the winglet standing up at the (swept-back) tip
    wx = sp.wing_x * 100
    chord = (0.16 if not sp.rear_engines else 0.13) * 100
    wy = top + h * (0.78 if not sp.rear_engines else 0.72)
    th = h * 0.22
    wing = [(wx, wy)] + _bez((wx, wy), (wx + chord * 0.1, wy - th), (wx + chord * 0.5, wy - th * 0.9),
                             (wx + chord, wy - th * 0.2))[1:]
    wing += _bez((wx + chord, wy - th * 0.2), (wx + chord * 0.6, wy + th * 0.5),
                 (wx + chord * 0.2, wy + th * 0.3), (wx, wy))[1:]
    wl = sp.winglet
    tip_x = wx - chord * 0.05
    wl_h = {"blended": 2.4, "split": 2.9, "sharklet": 2.4, "small": 1.2}.get(wl, 0) * k
    if wl_h:
        base = wy - th * 0.6
        out.append(("wing", "poly", [(tip_x, base), (tip_x + chord * 0.35, base),
                                     (tip_x + chord * 0.12 + wl_h * 0.25, base - wl_h),
                                     (tip_x + wl_h * 0.45, base - wl_h)] if wl != "blended" else
                    [(tip_x, base)] + _bez((tip_x, base), (tip_x + wl_h * 0.1, base - wl_h * 0.5),
                                           (tip_x + wl_h * 0.2, base - wl_h * 0.9),
                                           (tip_x + wl_h * 0.5, base - wl_h))[1:] +
                    [(tip_x + wl_h * 0.9, base - wl_h), (tip_x + chord * 0.4, base)]))
        if wl == "split":
            out.append(("wing", "poly", [(tip_x + chord * 0.05, base), (tip_x + chord * 0.3, base),
                                         (tip_x + chord * 0.22, base + 0.9 * k),
                                         (tip_x + chord * 0.12, base + 0.9 * k)]))
    elif wl == "raked":
        out.append(("wing", "poly", [(tip_x - chord * 0.1, wy - th * 0.4), (tip_x + chord * 0.2, wy - th * 0.6),
                                     (tip_x + chord * 0.15, wy - th * 0.2)]))

    fan = sp.fan_m * k
    eng_len = fan * (2.1 if not sp.rear_engines else 2.6)
    if sp.rear_engines:
        ex1 = cone * 1.3 + eng_len * 0.6
        ey = top - fan * 0.35
        eng = (ex1 - eng_len, ey - fan / 2, ex1, ey + fan / 2)
        pylon = [(eng[0] + eng_len * 0.3, ey + fan * 0.3), (eng[2] - eng_len * 0.35, ey + fan * 0.3),
                 (eng[2] - eng_len * 0.25, top + 0.6), (eng[0] + eng_len * 0.25, top + 0.6)]
    else:
        ex1 = wx + chord + eng_len * 0.45        # nacelle sits forward of the wing
        ey = wy + fan * 0.55
        eng = (ex1 - eng_len, ey - fan / 2, ex1, ey + fan / 2)
        pylon = [(eng[0] + eng_len * 0.2, eng[1] + 0.3), (eng[2] - eng_len * 0.3, eng[1] + 0.3),
                 (wx + chord * 0.85, wy - th * 0.3), (wx + chord * 0.2, wy - th * 0.3)]
    out += [("body", "poly", body), ("fin", "poly", fin), ("wing", "poly", wing),
            ("pylon", "poly", pylon), ("engine", "rrect", eng, fan * 0.42)]
    return out


# --- helicopters ------------------------------------------------------------------------

@dataclass(frozen=True)
class HSpec:
    name: str
    length_m: float        # fuselage length, nose to tail (rotors excluded)
    rotor_m: float         # main rotor diameter
    height_m: float        # ground to rotor head
    cabin_m: float         # cabin depth
    tail: str = "open"     # open | fenestron | notar
    gear: str = "skids"    # skids | wheels
    bubble: bool = False   # round bubble canopy (R22, R44, MD 500)
    cabin: float = 0.46    # cabin length / fuselage length
    hump_m: float = 0.5    # engine/transmission fairing above the cabin
    twin: bool = False


HELIS: dict[str, HSpec] = {
    "R22": HSpec("Robinson R22", 6.3, 7.7, 2.7, 1.6, bubble=True, cabin=0.38, hump_m=0.25),
    "R44": HSpec("Robinson R44", 8.9, 10.1, 3.3, 1.8, bubble=True, cabin=0.40, hump_m=0.3),
    "R66": HSpec("Robinson R66", 9.1, 10.1, 3.5, 1.9, bubble=True, cabin=0.42, hump_m=0.45),
    "H500": HSpec("MD 500", 7.0, 8.1, 2.6, 1.9, bubble=True, cabin=0.5, hump_m=0.2),
    "EXPL": HSpec("MD 902 Explorer", 9.9, 10.3, 3.7, 2.0, tail="notar", cabin=0.5, twin=True),
    "AS50": HSpec("Airbus H125", 10.9, 10.7, 3.3, 2.1, cabin=0.44),
    "EC30": HSpec("Airbus H130", 10.7, 10.7, 3.6, 2.2, tail="fenestron", cabin=0.46),
    "EC35": HSpec("Airbus H135", 10.2, 10.2, 3.5, 2.0, tail="fenestron", cabin=0.5, twin=True),
    "EC45": HSpec("Airbus H145", 11.6, 11.0, 4.0, 2.3, tail="fenestron", cabin=0.52, twin=True,
                  hump_m=0.7),
    "AS65": HSpec("Airbus H155 / Dauphin", 12.0, 11.9, 4.0, 2.2, tail="fenestron",
                  gear="wheels", cabin=0.5, twin=True),
    "B06": HSpec("Bell 206 JetRanger", 9.5, 10.2, 2.9, 1.8, cabin=0.42),
    "B505": HSpec("Bell 505", 9.6, 11.3, 3.2, 1.9, cabin=0.44),
    "B407": HSpec("Bell 407", 10.6, 10.7, 3.6, 1.9, cabin=0.44),
    "B429": HSpec("Bell 429", 11.0, 11.0, 4.0, 2.2, cabin=0.5, twin=True, hump_m=0.6),
    "B412": HSpec("Bell 412", 12.9, 14.0, 4.6, 2.4, cabin=0.5, twin=True, hump_m=0.7),
    "S76": HSpec("Sikorsky S-76", 13.2, 13.4, 4.4, 2.3, gear="wheels", cabin=0.52, twin=True),
    "A109": HSpec("Leonardo AW109", 11.4, 11.0, 3.5, 2.0, gear="wheels", cabin=0.5, twin=True),
    "A119": HSpec("Leonardo AW119", 11.1, 10.8, 3.6, 2.0, cabin=0.48),
    "A139": HSpec("Leonardo AW139", 13.8, 13.8, 5.0, 2.5, gear="wheels", cabin=0.52, twin=True,
                  hump_m=0.8),
    "H60": HSpec("Sikorsky UH-60 Black Hawk", 15.3, 16.4, 5.1, 2.4, gear="wheels", cabin=0.48,
                 twin=True, hump_m=0.9),
}
for _a, _b in (("EC30", "EC30"), ("AS55", "AS50"), ("EC20", "AS50"), ("B206", "B06"),
               ("B06T", "B06"), ("S70", "H60"), ("UH60", "H60"), ("A169", "A109"),
               ("EC55", "AS65"), ("H160", "AS65"), ("B427", "B429")):
    HELIS.setdefault(_a, HELIS[_b])


def heli_spec(code: str | None) -> HSpec | None:
    return HELIS.get((code or "").upper())


def heli_parts(sp: HSpec) -> list:
    """heli_parts, scaled and shifted so the whole thing (rotor tips included) fits the frame."""
    parts = _heli_parts(sp)
    xs, ys = [], []
    for _role, shape, *args in parts:
        pts = args[0] if shape in ("poly", "line") else [args[0][:2], args[0][2:]]
        xs += [p[0] for p in pts]
        ys += [p[1] for p in pts]
    x0, x1, y1 = min(xs), max(xs), max(ys)
    f = min(1.0, 98 / (x1 - x0))
    ox = (100 - (x1 - x0) * f) / 2

    def T(p):
        return (ox + (p[0] - x0) * f, 40.8 - (y1 - p[1]) * f)

    out = []
    for role, shape, *args in parts:
        if shape in ("poly", "line"):
            out.append((role, shape, [T(p) for p in args[0]], *args[1:]))
        else:
            a, b = T(args[0][:2]), T(args[0][2:])
            rest = [v * f for v in args[1:]]
            out.append((role, shape, (*a, *b), *rest))
    return out


def _heli_parts(sp: HSpec) -> list:
    """Side view of a helicopter, nose right, ground at y=40, in the 100 x 42 frame."""
    L, D = sp.length_m, sp.rotor_m
    k = min(96 / max(L, D), 37 / sp.height_m)
    span = L * k
    x0 = (100 - span) / 2 - 1      # tail end
    x1 = x0 + span                 # nose
    ground = 40.5
    lift = (0.55 if sp.gear == "skids" else 0.45) * k
    yb = ground - lift             # cabin bottom
    ch = sp.cabin_m * k
    yt = yb - ch                   # cabin top
    cl = sp.cabin * span
    xc0 = x1 - cl                  # cabin back

    out = []
    # tail boom: tapered from the cabin back to the tail
    th = 0.22 * k
    ty = yt + ch * 0.28
    boom = [(xc0 + cl * 0.08, yt + ch * 0.12), (x0 + span * 0.05, ty - th),
            (x0 + span * 0.02, ty), (x0 + span * 0.05, ty + th),
            (xc0 + cl * 0.08, yt + ch * (0.62 if not sp.bubble else 0.5))]
    if sp.tail == "notar":   # fat boom with a thruster at the end
        boom = [(xc0 + cl * 0.08, yt + ch * 0.1), (x0 + span * 0.04, ty - th * 1.8),
                (x0 + span * 0.01, ty), (x0 + span * 0.04, ty + th * 1.8),
                (xc0 + cl * 0.08, yt + ch * 0.6)]
    out.append(("body", "poly", boom))

    # cabin
    if sp.bubble:
        r = ch * 0.62
        cab = [(xc0, yt + ch * 0.15), (x1 - r * 1.2, yt)]
        cab += _bez((x1 - r * 1.2, yt), (x1 - r * 0.3, yt), (x1 + r * 0.1, yt + ch * 0.4),
                    (x1, yt + ch * 0.7))[1:]
        cab += _bez((x1, yt + ch * 0.7), (x1 - r * 0.1, yb), (x1 - r * 0.6, yb),
                    (x1 - r * 1.1, yb))[1:]
        cab += [(xc0 + cl * 0.1, yb), (xc0, yb - ch * 0.3)]
    else:
        nose = ch * 0.95
        cab = [(xc0, yt + ch * 0.1), (xc0 + cl * 0.1, yt), (x1 - nose, yt)]
        cab += _bez((x1 - nose, yt), (x1 - nose * 0.35, yt + ch * 0.02),
                    (x1, yt + ch * 0.45), (x1, yt + ch * 0.68))[1:]
        cab += _bez((x1, yt + ch * 0.68), (x1, yt + ch * 0.9), (x1 - nose * 0.3, yb),
                    (x1 - nose * 0.7, yb))[1:]
        cab += [(xc0 + cl * 0.12, yb), (xc0, yb - ch * 0.25)]
    out.append(("body", "poly", cab))

    # canopy / windows
    if sp.bubble:
        r = ch * 0.62
        out.append(("canopy", "poly", [(x1 - cl * 0.62, yt + ch * 0.05), (x1 - r * 1.1, yt + ch * 0.03)] +
                    _bez((x1 - r * 1.1, yt + ch * 0.03), (x1 - r * 0.3, yt + ch * 0.04),
                         (x1 - ch * 0.02, yt + ch * 0.4), (x1 - ch * 0.05, yt + ch * 0.68))[1:] +
                    [(x1 - cl * 0.35, yt + ch * 0.62), (x1 - cl * 0.62, yt + ch * 0.55)]))
    else:
        out.append(("canopy", "poly", [(x1 - ch * 1.05, yt + ch * 0.08), (x1 - ch * 0.45, yt + ch * 0.1),
                                       (x1 - ch * 0.06, yt + ch * 0.55), (x1 - ch * 1.0, yt + ch * 0.55)]))
        out.append(("canopy", "rrect", (xc0 + cl * 0.3, yt + ch * 0.12, x1 - ch * 1.15,
                                        yt + ch * 0.5), ch * 0.08))

    # engine / transmission fairing, mast and main rotor
    hump = sp.hump_m * k
    hx0, hx1 = xc0 + cl * 0.02, xc0 + cl * (0.62 if not sp.bubble else 0.45)
    out.append(("body", "rrect", (hx0, yt - hump, hx1, yt + ch * 0.2), max(hump, 0.6) * 0.6))
    xr = xc0 + cl * (0.38 if not sp.bubble else 0.28)
    head = ground - sp.height_m * k
    out.append(("gear", "rrect", (xr - 0.12 * k, head, xr + 0.12 * k, yt - hump + 0.3), 0.3))
    out.append(("rotor", "ellipse", (xr - 0.35 * k, head - 0.22 * k, xr + 0.35 * k, head + 0.3 * k)))
    out.append(("disc", "ellipse", (xr - D / 2 * k, head - 0.5 * k, xr + D / 2 * k, head + 0.5 * k)))
    out.append(("rotor", "rrect", (xr - D / 2 * k, head - 0.07 * k, xr + D / 2 * k, head + 0.07 * k),
                0.06 * k))

    # tail: fin, stabilizer, tail rotor
    fin_h = (1.3 if sp.tail != "fenestron" else 1.5) * k
    fx = x0 + span * 0.02
    if sp.tail == "fenestron":
        out.append(("fin", "poly", [(fx - 0.2 * k, ty + th * 2.5), (fx + 1.6 * k, ty + th),
                                    (fx + 1.2 * k, ty - fin_h), (fx + 0.3 * k, ty - fin_h * 1.05)]))
        fr = 0.45 * k
        out.append(("engine", "ellipse", (fx + 0.6 * k - fr, ty - fr * 0.6 - fr, fx + 0.6 * k + fr,
                                          ty - fr * 0.6 + fr)))
    else:
        out.append(("fin", "poly", [(fx, ty), (fx + 0.9 * k, ty), (fx + 0.5 * k, ty - fin_h),
                                    (fx - 0.1 * k, ty - fin_h * 1.05)]))
        if sp.tail == "open":
            tr = D * 0.085 * k
            out.append(("disc", "ellipse", (fx + 0.3 * k - tr, ty - fin_h * 0.6 - tr,
                                            fx + 0.3 * k + tr, ty - fin_h * 0.6 + tr)))
            out.append(("prop", "rrect", (fx + 0.3 * k - 0.08 * k, ty - fin_h * 0.6 - tr,
                                          fx + 0.3 * k + 0.08 * k, ty - fin_h * 0.6 + tr), 0.05 * k))
    sx = x0 + span * 0.2
    out.append(("tailplane", "rrect", (sx, ty - th * 0.4, sx + 1.3 * k, ty + th * 1.2), 0.15 * k))

    # landing gear
    if sp.gear == "skids":
        sy = ground - 0.12 * k
        a, b = xc0 + cl * 0.12, x1 - cl * 0.2
        out += [("gear", "line", [(a, yb - 0.1), (a - 0.3 * k, sy)], 0.14 * k),
                ("gear", "line", [(b, yb - 0.1), (b + 0.2 * k, sy)], 0.14 * k),
                ("gear", "rrect", (a - 0.9 * k, sy - 0.07 * k, b + 0.8 * k, sy + 0.12 * k), 0.08 * k),
                ("gear", "line", [(b + 0.75 * k, sy), (b + 1.15 * k, sy - 0.35 * k)], 0.14 * k)]
    else:
        wr = 0.33 * k
        for wx in (xc0 + cl * 0.1, x1 - cl * 0.12):
            out += [("gear", "line", [(wx, yb - 0.1), (wx, ground - wr)], 0.12 * k),
                    ("gear", "ellipse", (wx - wr, ground - 2 * wr, wx + wr, ground))]
    return out
