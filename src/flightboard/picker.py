"""Choose the one plane to show, without flapping between two close candidates."""

from __future__ import annotations

from dataclasses import dataclass

from .config import Filter, Location
from .geo import bearing_deg, distance_mi
from .sources import Aircraft


@dataclass(frozen=True)
class Candidate:
    ac: Aircraft
    distance_mi: float
    bearing_deg: float


def overhead(aircraft: list[Aircraft], home: Location, f: Filter) -> list[Candidate]:
    """Airborne planes inside the radius and altitude band, nearest first."""
    out = []
    for a in aircraft:
        if a.on_ground or a.altitude_ft is None:
            continue
        if not (f.min_altitude_ft <= a.altitude_ft <= f.max_altitude_ft):
            continue
        dist = distance_mi(home.lat, home.lon, a.lat, a.lon)
        if dist <= f.radius_mi:
            out.append(Candidate(a, dist, bearing_deg(home.lat, home.lon, a.lat, a.lon)))
    return sorted(out, key=lambda c: c.distance_mi)


class Picker:
    """Sticky nearest-plane selection.

    The shown plane is kept while it is still overhead. A different plane takes
    over only after it has been nearest for `hold_s` seconds. This avoids
    burning a 20-second e-ink refresh every time two planes trade places.
    """

    def __init__(self, hold_s: float = 30):
        self.hold_s = hold_s
        self.current: str | None = None
        self._challenger: str | None = None
        self._challenger_since = 0.0

    def pick(self, cands: list[Candidate], now: float) -> Candidate | None:
        if not cands:
            self.current = self._challenger = None
            return None
        by_hex = {c.ac.hex: c for c in cands}
        nearest = cands[0]
        if self.current not in by_hex:
            self.current, self._challenger = nearest.ac.hex, None
            return nearest
        if nearest.ac.hex == self.current:
            self._challenger = None
        elif nearest.ac.hex != self._challenger:
            self._challenger, self._challenger_since = nearest.ac.hex, now
        elif now - self._challenger_since >= self.hold_s:
            self.current, self._challenger = nearest.ac.hex, None
        return by_hex[self.current]
