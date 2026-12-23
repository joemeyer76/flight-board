"""Aircraft position sources.

Both adsb.lol's API and the Pi's local readsb write the same `{"ac": [...]}`
record format, so one parser serves both.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .config import Location

USER_AGENT = "flightboard/0.1"
NM_PER_MI = 0.868976


@dataclass(frozen=True)
class Aircraft:
    hex: str
    lat: float
    lon: float
    callsign: str | None = None
    altitude_ft: int | None = None  # None when on the ground or unknown
    on_ground: bool = False
    speed_kt: float | None = None
    track_deg: float | None = None
    type_code: str | None = None  # ICAO type, e.g. "A319"
    registration: str | None = None
    category: str | None = None  # ADS-B emitter category, e.g. "A3" (large), "A7" (rotor)


def parse(payload: dict) -> list[Aircraft]:
    out = []
    import math

    records = payload.get("ac") or payload.get("aircraft") or []
    invalid = 0
    for row in records:
        try:
            if not isinstance(row, dict):
                raise ValueError
            if "lat" not in row or "lon" not in row:
                continue
            a = dict(row)
            if (
                not a.get("hex")
                or not -90 <= float(a["lat"]) <= 90
                or not -180 <= float(a["lon"]) <= 180
            ):
                raise ValueError
            for k in ("track", "gs"):
                if a.get(k) is not None:
                    a[k] = float(a[k])
                    if not math.isfinite(a[k]):
                        raise ValueError
            for k in ("hex", "flight", "t", "r", "category"):
                if a.get(k) is not None and not isinstance(a[k], str):
                    raise ValueError
            out.extend(_one(a))
        except (ValueError, AttributeError, TypeError, KeyError, OverflowError):
            invalid += 1
    if invalid:
        import logging

        logging.getLogger(__name__).warning("Skipped %d invalid aircraft", invalid)
        if not out:
            raise ValueError("No valid aircraft positions")
    return out


def _one(a):
    alt = a.get("alt_baro")
    on_ground = alt == "ground"
    return [
        Aircraft(
            hex=a["hex"].lower().lstrip("~"),
            lat=float(a["lat"]),
            lon=float(a["lon"]),
            callsign=(a.get("flight") or "").strip() or None,
            altitude_ft=None if on_ground or alt is None else int(alt),
            on_ground=on_ground,
            speed_kt=a.get("gs"),
            track_deg=a.get("track"),
            type_code=a.get("t"),
            registration=a.get("r"),
            category=a.get("category"),
        )
    ]


class Source(Protocol):
    def fetch(self) -> list[Aircraft]: ...


def http_json(url: str, timeout: float = 10) -> dict | None:
    """GET JSON; returns None on 404 so callers can cache 'unknown'."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


class ApiSource:
    """adsb.lol community API (free, no key). Used on the Mac and as the Pi's fallback."""

    BASE = "https://api.adsb.lol/v2/point"

    def __init__(self, home: Location, radius_mi: float):
        nm = max(1, round(radius_mi * NM_PER_MI + 0.5))
        self.url = f"{self.BASE}/{home.lat:.4f}/{home.lon:.4f}/{nm}"

    def fetch(self) -> list[Aircraft]:
        return parse(http_json(self.url) or {})


class ReadsbSource:
    """Local readsb/dump1090 aircraft.json (Stage 3+). Stale files count as no data."""

    def __init__(self, path: Path, max_age_s: float = 30):
        self.path = path
        self.max_age_s = max_age_s

    def fetch(self) -> list[Aircraft]:
        if time.time() - self.path.stat().st_mtime > self.max_age_s:
            raise RuntimeError(f"{self.path} is stale")
        return parse(json.loads(self.path.read_text()))
