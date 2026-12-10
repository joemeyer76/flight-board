"""A small SQLite log of every plane seen overhead, for the empty-sky "today" card."""

from __future__ import annotations

import logging
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .model import Flight

log = logging.getLogger(__name__)

REPEAT_S = 30 * 60  # the same airframe within 30 min counts once (circling, go-arounds)


@dataclass(frozen=True)
class Seen:
    t: float
    callsign: str | None
    airline: str | None
    origin: str | None
    destination: str | None
    aircraft_type: str | None
    altitude_ft: int | None
    hex: str | None = None


@dataclass(frozen=True)
class Summary:
    count: int
    recent: list[Seen] = field(default_factory=list)  # newest first
    top_airline: str | None = None
    top_airline_count: int = 0


SAMPLE_SUMMARY = Summary(
    count=37,
    recent=[
        Seen(1733080000, "SWA1422", "Southwest Airlines", "BWI", "TPA", "B38M", 6200),
        Seen(1733079000, "AAY2670", "Allegiant Air", "TOL", "PIE", "A320", 1850),
        Seen(1733078000, "N512JX", None, None, None, "C172", 2500),
        Seen(1733077000, "DAL1187", "Delta Air Lines", "ATL", "SRQ", "A321", 9400),
        Seen(1733076000, "JBU1031", "JetBlue Airways", "TPA", "BOS", "A320", 11800),
    ],
    top_airline="Southwest Airlines",
    top_airline_count=9,
)


def open_db(path: Path) -> sqlite3.Connection:
    """Open a SQLite file so a sudden power cut can't leave it broken.

    WAL mode keeps the main file consistent mid-write. If the file is damaged anyway,
    it's moved aside and a fresh one started: this data is a log and a cache, so losing
    it beats a board that won't start.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        db = sqlite3.connect(path)
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("quick_check failed")
    except sqlite3.DatabaseError as e:
        log.warning("%s is damaged (%s); starting a fresh one", path, e)
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(path) + suffix)
            if p.exists():
                p.replace(Path(str(p) + ".bad"))
        db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    return db


class Stats:
    def __init__(self, path: Path):
        self.db = open_db(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS seen (
            hex TEXT, callsign TEXT, airline TEXT, origin TEXT, destination TEXT,
            aircraft_type TEXT, altitude_ft INTEGER, t REAL)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS seen_t ON seen (t)")

    def record(self, f: Flight, t: float) -> bool:
        """Log a plane overhead. Returns False if it was already logged recently."""
        row = self.db.execute("SELECT 1 FROM seen WHERE hex = ? AND t > ?",
                              (f.hex, t - REPEAT_S)).fetchone()
        if row:
            return False
        try:
            self.db.execute("INSERT INTO seen VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (f.hex, f.callsign, f.airline, f.origin, f.destination,
                             f.aircraft_type, f.altitude_ft, t))
            self.db.commit()
        except sqlite3.Error as e:  # stats are nice-to-have; never fatal
            log.warning("stats write failed: %s", e)
            return False
        return True

    def recent(self, limit: int) -> list[Seen]:
        """The last `limit` planes logged, newest first (any day)."""
        rows = self.db.execute(
            "SELECT t, callsign, airline, origin, destination, aircraft_type, altitude_ft, hex "
            "FROM seen ORDER BY t DESC LIMIT ?", (max(0, limit),)).fetchall()
        return [Seen(*r) for r in rows]

    def today(self, now: datetime) -> Summary:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        rows = self.db.execute(
            "SELECT t, callsign, airline, origin, destination, aircraft_type, altitude_ft "
            "FROM seen WHERE t >= ? ORDER BY t DESC", (start,)).fetchall()
        seen = [Seen(*r) for r in rows]
        airlines = Counter(s.airline for s in seen if s.airline)
        top = airlines.most_common(1)
        return Summary(count=len(seen), recent=seen[:5],
                       top_airline=top[0][0] if top else None,
                       top_airline_count=top[0][1] if top else 0)
