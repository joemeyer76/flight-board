"""Sunrise, sunset and moon phase, worked out locally (no internet).

Sun times use NOAA's standard sunrise equation (within a minute or so); the moon phase
counts synodic months from a known new moon (within a few hours).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

SYNODIC = 29.530588853
KNOWN_NEW = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)


@dataclass(frozen=True)
class SunDay:
    dawn: datetime | None      # civil twilight begins
    sunrise: datetime | None
    noon: datetime
    sunset: datetime | None
    dusk: datetime | None
    daylight: timedelta


@dataclass(frozen=True)
class Moon:
    age_days: float            # 0 = new, ~14.8 = full
    illumination: float        # 0..1
    name: str                  # "Waxing Crescent"
    next_full: datetime
    next_new: datetime


def _sun_event(d: date, lat: float, lon: float, zenith: float) -> tuple[float, float | None]:
    """(solar noon, half-day length) in UTC hours for the sun reaching zenith degrees."""
    jd = d.toordinal() + 1721424.5 + 0.5 - lon / 360
    n = jd - 2451545.0
    m = math.radians((357.5291 + 0.98560028 * n) % 360)
    c = 1.9148 * math.sin(m) + 0.02 * math.sin(2 * m) + 0.0003 * math.sin(3 * m)
    lam = math.radians((math.degrees(m) + c + 180 + 102.9372) % 360)
    transit = 2451545.0 + n + 0.0053 * math.sin(m) - 0.0069 * math.sin(2 * lam)
    decl = math.asin(math.sin(lam) * math.sin(math.radians(23.44)))
    cos_h = ((math.cos(math.radians(zenith)) - math.sin(math.radians(lat)) * math.sin(decl))
             / (math.cos(math.radians(lat)) * math.cos(decl)))
    noon_h = (transit - (d.toordinal() + 1721424.5)) * 24  # hours after 00:00 UTC
    if abs(cos_h) > 1:
        return noon_h, None  # polar day/night
    return noon_h, math.degrees(math.acos(cos_h)) / 15


def sun(d: date, lat: float, lon: float, tz=None) -> SunDay:
    base = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)

    def at(h: float | None) -> datetime | None:
        if h is None:
            return None
        t = base + timedelta(hours=h)
        return t.astimezone(tz) if tz else t.astimezone()

    noon, half = _sun_event(d, lat, lon, 90.833)
    _, half_civil = _sun_event(d, lat, lon, 96.0)
    return SunDay(
        dawn=at(noon - half_civil) if half_civil else None,
        sunrise=at(noon - half) if half else None,
        noon=at(noon),
        sunset=at(noon + half) if half else None,
        dusk=at(noon + half_civil) if half_civil else None,
        daylight=timedelta(hours=2 * half) if half else timedelta(0))


def moon(when: datetime) -> Moon:
    w = when if when.tzinfo else when.astimezone()
    age = ((w - KNOWN_NEW).total_seconds() / 86400) % SYNODIC
    illum = (1 - math.cos(2 * math.pi * age / SYNODIC)) / 2
    names = ["New Moon", "Waxing Crescent", "First Quarter", "Waxing Gibbous",
             "Full Moon", "Waning Gibbous", "Last Quarter", "Waning Crescent"]
    name = names[int((age / SYNODIC) * 8 + 0.5) % 8]
    to_full = (SYNODIC / 2 - age) % SYNODIC
    to_new = (SYNODIC - age) % SYNODIC
    return Moon(age, illum, name, w + timedelta(days=to_full), w + timedelta(days=to_new))
