"""Data model shared between data sources, enrichment and rendering."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Flight:
    hex: str                         # ICAO 24-bit address, e.g. "a1b2c3"
    callsign: str | None = None      # e.g. "UAL1234"
    airline: str | None = None       # e.g. "United Airlines"
    origin: str | None = None        # IATA, e.g. "DEN"
    origin_city: str | None = None
    destination: str | None = None
    destination_city: str | None = None
    aircraft_type: str | None = None  # e.g. "B738"
    aircraft_name: str | None = None  # e.g. "Boeing 737-800"
    kind: str = "narrow"              # silhouette shape, see aircraft.py
    altitude_ft: int | None = None
    speed_kt: int | None = None
    distance_mi: float | None = None
    bearing_deg: float | None = None
    registration: str | None = None  # tail number, e.g. "N589DT" (picks special paints)


SAMPLE = Flight(
    hex="a1b2c3",
    callsign="UAL1234",
    airline="United Airlines",
    origin="DEN",
    origin_city="Denver",
    destination="TPA",
    destination_city="Tampa",
    aircraft_type="B738",
    aircraft_name="Boeing 737-800",
    altitude_ft=8400,
    speed_kt=262,
    distance_mi=2.3,
    bearing_deg=315,
)
