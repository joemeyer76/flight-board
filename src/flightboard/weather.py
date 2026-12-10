"""Local weather from the US National Weather Service (api.weather.gov): free, no key.

The board's own location picks the forecast grid, so it follows the owner if they
move. Results are kept for REFRESH_S; if NWS is unreachable the last good forecast is
used for up to STALE_S before giving up.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

log = logging.getLogger(__name__)

API = "https://api.weather.gov"
USER_AGENT = "flightboard/0.1 (home flight display)"
REFRESH_S = 30 * 60
STALE_S = 6 * 3600


@dataclass(frozen=True)
class Hour:
    time: datetime
    temp: int
    rain: int        # chance of precipitation, %
    sky: str         # sun | moon | partly | partly_night | cloud | rain | storm | fog | snow
    wind_mph: int | None = None
    wind_dir: str = ""


@dataclass(frozen=True)
class Day:
    name: str        # "Mon"
    high: int | None
    low: int | None
    rain: int
    sky: str
    text: str        # "Partly Sunny"


@dataclass(frozen=True)
class Weather:
    temp: int
    text: str
    sky: str
    high: int | None
    low: int | None
    rain: int
    wind: str        # "SE 10 mph"
    place: str       # "Tampa, FL"
    hours: list[Hour] = field(default_factory=list)
    days: list[Day] = field(default_factory=list)
    updated: datetime = field(default_factory=datetime.now)


def sky_kind(text: str, is_day: bool = True) -> str:
    """Map an NWS short forecast ("Chance Showers And Thunderstorms") to an icon."""
    t = text.lower()
    if "thunder" in t:
        return "storm"
    if "snow" in t or "sleet" in t or "flurr" in t:
        return "snow"
    if "rain" in t or "shower" in t or "drizzle" in t:
        return "rain"
    if "fog" in t or "haze" in t or "smoke" in t:
        return "fog"
    if "partly" in t or "mostly sunny" in t or "mostly clear" in t:
        return "partly" if is_day else "partly_night"
    if "cloud" in t or "overcast" in t:
        return "cloud"
    return "sun" if is_day else "moon"


def _get(url: str, timeout: float = 15) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _mph(p: dict) -> int | None:
    """NWS windSpeed: "10 mph" or "5 to 10 mph" → the higher number."""
    nums = [int(x) for x in str(p.get("windSpeed") or "").split() if x.isdigit()]
    return max(nums) if nums else None


def _pop(p: dict) -> int:
    return int((p.get("probabilityOfPrecipitation") or {}).get("value") or 0)


def parse(point: dict, daily: dict, hourly: dict) -> Weather:
    """Build a Weather from the three NWS responses (split out so tests need no network)."""
    rel = point["properties"].get("relativeLocation", {}).get("properties", {})
    place = ", ".join(x for x in (rel.get("city"), rel.get("state")) if x)
    hp = hourly["properties"]["periods"]
    now = hp[0]
    hours = [Hour(datetime.fromisoformat(p["startTime"]), int(p["temperature"]), _pop(p),
                  sky_kind(p["shortForecast"], p.get("isDaytime", True)), _mph(p),
                  p.get("windDirection") or "")
             for p in hp[:24]]

    days: list[Day] = []
    periods = daily["properties"]["periods"]
    i = 0
    while i < len(periods) and len(days) < 7:
        p = periods[i]
        start = datetime.fromisoformat(p["startTime"])
        if p.get("isDaytime", True):
            nxt = periods[i + 1] if i + 1 < len(periods) else None
            low = int(nxt["temperature"]) if nxt and not nxt.get("isDaytime", True) else None
            days.append(Day(start.strftime("%a"), int(p["temperature"]), low,
                            max(_pop(p), _pop(nxt) if nxt else 0),
                            sky_kind(p["shortForecast"]), p["shortForecast"]))
            i += 2
        else:  # forecast fetched in the evening starts with "Tonight"
            days.append(Day("Tonight", None, int(p["temperature"]), _pop(p),
                            sky_kind(p["shortForecast"], False), p["shortForecast"]))
            i += 1

    today = days[0] if days else None
    return Weather(
        temp=int(now["temperature"]), text=now["shortForecast"],
        sky=sky_kind(now["shortForecast"], now.get("isDaytime", True)),
        high=today.high if today else None, low=today.low if today else None,
        rain=max((h.rain for h in hours[:12]), default=0),
        wind=f'{now.get("windDirection", "")} {now.get("windSpeed", "")}'.strip(),
        place=place, hours=hours, days=days)


class Forecast:
    """Fetches and caches the forecast for one location."""

    def __init__(self, lat: float, lon: float):
        self.lat, self.lon = round(lat, 4), round(lon, 4)
        self._point: dict | None = None
        self._last: Weather | None = None
        self._fetched = 0.0
        self._tried = 0.0

    def get(self) -> Weather | None:
        now = time.monotonic()
        if self._last and now - self._fetched < REFRESH_S:
            return self._last
        if now - self._tried < 120:  # don't hammer NWS after a failure
            return self._last if self._last and now - self._fetched < STALE_S else None
        self._tried = now
        try:
            if self._point is None:
                self._point = _get(f"{API}/points/{self.lat},{self.lon}")
            pr = self._point["properties"]
            self._last = parse(self._point, _get(pr["forecast"]), _get(pr["forecastHourly"]))
            self._fetched = now
        except Exception as e:
            log.warning("weather fetch failed: %s", e)
            self._point = None if "404" in str(e) else self._point
        if self._last and now - self._fetched < STALE_S:
            return self._last
        return None


SAMPLE = Weather(
    temp=78, text="Partly Sunny", sky="partly", high=84, low=69, rain=30, wind="SE 10 mph",
    place="Tampa, FL",
    hours=[Hour(datetime(2026, 12, 5, h), t, r, s) for h, t, r, s in [
        (13, 78, 10, "partly"), (14, 80, 10, "partly"), (15, 82, 20, "partly"),
        (16, 83, 30, "rain"), (17, 81, 40, "storm"), (18, 79, 30, "rain"),
        (19, 76, 10, "cloud"), (20, 74, 0, "moon")]],
    days=[Day("Sat", 84, 69, 30, "partly", "Partly Sunny"),
          Day("Sun", 82, 67, 10, "sun", "Sunny"),
          Day("Mon", 79, 64, 60, "rain", "Showers Likely"),
          Day("Tue", 75, 60, 20, "partly", "Mostly Sunny"),
          Day("Wed", 77, 62, 0, "sun", "Sunny")],
    updated=datetime(2026, 12, 5, 13, 5))
