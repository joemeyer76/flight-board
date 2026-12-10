"""Small spherical-earth helpers (miles, degrees)."""

from __future__ import annotations

import math

EARTH_MI = 3958.8


def distance_mi(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_MI * math.asin(math.sqrt(a))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial bearing from point 1 to point 2, 0 = north, clockwise."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def route_plausible(lat: float, lon: float, o: tuple[float, float], d: tuple[float, float],
                    slack: float = 1.25, margin_mi: float = 150) -> bool:
    """True if a plane at (lat, lon) could reasonably be flying o → d.

    Route databases are keyed by callsign and often stale; a detour ratio test
    (o→plane→d versus o→d) rejects obviously wrong routes cheaply.
    """
    direct = distance_mi(*o, *d)
    via = distance_mi(*o, lat, lon) + distance_mi(lat, lon, *d)
    return via <= direct * slack + margin_mi
