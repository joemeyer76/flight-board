"""Turn a raw Candidate into a display-ready Flight using adsbdb, with a SQLite cache.

adsbdb (https://www.adsbdb.com) is free and needs no key. Every lookup is
cached, including "not found", so each callsign/airframe is fetched once
per TTL and the board keeps working offline for planes it has seen before.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Callable

from .aircraft import describe
from .geo import route_plausible
from .model import Flight
from .stats import open_db
from .picker import Candidate
from .sources import http_json

log = logging.getLogger(__name__)

ADSBDB = "https://api.adsbdb.com/v0"
ROUTE_TTL_S = 24 * 3600        # routes change; refresh daily
AIRCRAFT_TTL_S = 30 * 24 * 3600
MISS_TTL_S = 12 * 3600

Fetch = Callable[[str], "dict | None"]


class Cache:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = open_db(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, t REAL)")

    def get(self, key: str, ttl: float, miss_ttl: float) -> tuple[bool, dict | None]:
        row = self.db.execute("SELECT v, t FROM kv WHERE k = ?", (key,)).fetchone()
        if not row:
            return False, None
        v, t = row
        value = json.loads(v)
        age = time.time() - t
        return (age < (ttl if value is not None else miss_ttl)), value

    def put(self, key: str, value: dict | None) -> None:
        # A cache is an optimization: a write failure (locked or read-only file, full SD
        # card) must never take the board down.
        try:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES (?, ?, ?)",
                            (key, json.dumps(value), time.time()))
            self.db.commit()
        except sqlite3.Error as e:
            log.warning("cache write %s failed: %s", key, e)


class Enricher:
    def __init__(self, cache: Cache, fetch: Fetch = http_json):
        self.cache = cache
        self.fetch = fetch

    def _lookup(self, key: str, url: str, ttl: float) -> dict | None:
        fresh, value = self.cache.get(key, ttl, MISS_TTL_S)
        if fresh:
            return value
        try:
            data = self.fetch(url)
        except Exception as e:  # network down: fall back to stale cache, if any
            log.warning("lookup %s failed: %s", key, e)
            return value
        value = (data or {}).get("response") if data else None
        if isinstance(value, str):  # adsbdb answers "unknown callsign" as a string
            value = None
        self.cache.put(key, value)
        return value

    def route(self, callsign: str) -> dict | None:
        r = self._lookup(f"route:{callsign}", f"{ADSBDB}/callsign/{callsign}", ROUTE_TTL_S)
        return (r or {}).get("flightroute")

    def aircraft(self, hex_: str) -> dict | None:
        r = self._lookup(f"aircraft:{hex_}", f"{ADSBDB}/aircraft/{hex_}", AIRCRAFT_TTL_S)
        return (r or {}).get("aircraft")

    def flight(self, c: Candidate) -> Flight:
        a = c.ac
        route = self.route(a.callsign) if a.callsign else None
        info = self.aircraft(a.hex)

        origin = dest = None
        if route:
            o, d = route.get("origin") or {}, route.get("destination") or {}
            try:
                ok = route_plausible(a.lat, a.lon, (o["latitude"], o["longitude"]),
                                     (d["latitude"], d["longitude"]))
            except (KeyError, TypeError):
                ok = False
            if ok:
                origin, dest = o, d
            else:
                log.info("dropping implausible route %s for %s",
                         f"{o.get('iata_code')}-{d.get('iata_code')}", a.callsign)

        airline = ((route or {}).get("airline") or {}).get("name")
        if not airline and info:
            airline = info.get("registered_owner")

        type_code = a.type_code or (info or {}).get("icao_type")
        name, kind = describe(type_code, a.category, info)
        return Flight(
            hex=a.hex,
            callsign=a.callsign,
            airline=airline,
            origin=(origin or {}).get("iata_code") or (origin or {}).get("icao_code"),
            origin_city=(origin or {}).get("municipality"),
            destination=(dest or {}).get("iata_code") or (dest or {}).get("icao_code"),
            destination_city=(dest or {}).get("municipality"),
            aircraft_type=type_code,
            aircraft_name=name,
            kind=kind,
            altitude_ft=a.altitude_ft,
            speed_kt=round(a.speed_kt) if a.speed_kt is not None else None,
            distance_mi=c.distance_mi,
            bearing_deg=c.bearing_deg,
            registration=a.registration or (info or {}).get("registration"),
        )
