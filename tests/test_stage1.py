"""Stage 1 logic, fully offline (no network)."""

from dataclasses import replace
from datetime import time as dtime
from pathlib import Path

import pytest

from flightboard import config, geo, panels
from flightboard.app import Board
from flightboard.stats import Stats, Summary
from flightboard.enrich import Cache, Enricher
from flightboard.picker import Candidate, Picker, overhead
from flightboard.sources import Aircraft, parse

ROOT = Path(__file__).resolve().parents[1]
HOME = config.Location(27.4989, -82.5748)
TPA = (27.9755, -82.5332)
DEN = (39.8617, -104.6731)
LGA = (40.7772, -73.8726)
ATL = (33.6367, -84.4281)


def ac(hex_, dlat=0.0, alt=5000, cs="TST1"):
    return Aircraft(hex=hex_, lat=HOME.lat + dlat, lon=HOME.lon, callsign=cs, altitude_ft=alt)


# --- parsing -----------------------------------------------------------------

def test_parse_readsb_records():
    out = parse({"ac": [
        {"hex": "A1B2C3", "flight": "DAL1  ", "lat": 1, "lon": 2, "alt_baro": 3000, "t": "A319"},
        {"hex": "~abc", "lat": 1, "lon": 2, "alt_baro": "ground"},
        {"hex": "nopos", "alt_baro": 1000},
    ]})
    assert [a.hex for a in out] == ["a1b2c3", "abc"]
    assert out[0].callsign == "DAL1" and out[0].type_code == "A319"
    assert out[1].on_ground and out[1].altitude_ft is None


# --- geo ---------------------------------------------------------------------

def test_distance_and_bearing():
    assert geo.distance_mi(*HOME.__dict__.values(), *TPA) == pytest.approx(33, abs=2)
    assert geo.bearing_deg(0, 0, 1, 0) == pytest.approx(0)
    assert geo.bearing_deg(0, 0, 0, 1) == pytest.approx(90)


def test_route_plausibility_rejects_stale_route():
    plane = (27.6, -82.8)  # over Tampa Bay
    assert geo.route_plausible(*plane, DEN, (27.39, -82.55))   # DEN→SRQ: plausible
    assert not geo.route_plausible(*plane, LGA, ATL)           # LGA→ATL: nowhere near


# --- filtering + picking -----------------------------------------------------

def test_overhead_filters_and_sorts():
    f = config.Filter(radius_mi=5, max_altitude_ft=15000, min_altitude_ft=100)
    planes = [ac("far", 0.2), ac("near", 0.01), ac("mid", 0.03),
              ac("high", 0.01, alt=35000), replace(ac("gnd", 0.0), on_ground=True)]
    assert [c.ac.hex for c in overhead(planes, HOME, f)] == ["near", "mid"]


def cand(hex_, d):
    return Candidate(ac(hex_), d, 0)


def test_picker_hysteresis():
    p = Picker(hold_s=30)
    assert p.pick([cand("a", 1), cand("b", 2)], 0).ac.hex == "a"
    assert p.pick([cand("b", 1), cand("a", 2)], 10).ac.hex == "a"   # b just became nearest
    assert p.pick([cand("b", 1), cand("a", 2)], 35).ac.hex == "a"   # 25 s < hold
    assert p.pick([cand("b", 1), cand("a", 2)], 41).ac.hex == "b"   # held 31 s → switch
    assert p.pick([cand("c", 3)], 42).ac.hex == "c"                 # b left → immediate
    assert p.pick([], 43) is None


# --- enrichment --------------------------------------------------------------

def airport(iata, city, ll):
    return {"iata_code": iata, "municipality": city, "latitude": ll[0], "longitude": ll[1]}


def fake_adsbdb(routes):
    calls = []

    def fetch(url):
        calls.append(url)
        if "/callsign/" in url:
            cs = url.rsplit("/", 1)[1]
            if cs not in routes:
                return None
            o, d = routes[cs]
            return {"response": {"flightroute": {
                "airline": {"name": "Test Air"}, "origin": o, "destination": d}}}
        return {"response": {"aircraft": {"icao_type": "B738", "registered_owner": "Owner"}}}
    return fetch, calls


def test_enrich_route_and_cache(tmp_path):
    fetch, calls = fake_adsbdb({"TST1": (airport("DEN", "Denver", DEN),
                                         airport("TPA", "Tampa", TPA))})
    e = Enricher(Cache(tmp_path / "c.sqlite"), fetch)
    f = e.flight(Candidate(ac("abc", 0.01), 0.7, 0))
    assert (f.origin, f.destination, f.airline, f.aircraft_type) == ("DEN", "TPA", "Test Air", "B738")
    e.flight(Candidate(ac("abc", 0.01), 0.7, 0))
    assert len(calls) == 2  # second lookup served from cache


def test_enrich_drops_implausible_route(tmp_path):
    fetch, _ = fake_adsbdb({"TST1": (airport("LGA", "New York", LGA),
                                     airport("ATL", "Atlanta", ATL))})
    f = Enricher(Cache(tmp_path / "c.sqlite"), fetch).flight(Candidate(ac("abc"), 0.1, 0))
    assert f.origin is None and f.destination is None and f.airline == "Test Air"


def test_enrich_survives_network_error(tmp_path):
    def boom(url):
        raise OSError("offline")
    f = Enricher(Cache(tmp_path / "c.sqlite"), boom).flight(Candidate(ac("abc"), 0.1, 0))
    assert f.callsign == "TST1" and f.origin is None


# --- main loop ---------------------------------------------------------------

class FakeSource:
    def __init__(self):
        self.planes = []

    def fetch(self):
        return self.planes


class FakeDisplay:
    def __init__(self):
        self.panel = panels.get("waveshare_7in3e")
        self.shown = 0

    def show(self, img):
        self.shown += 1


def make_board(tmp_path, quiet=("00:00", "00:00")):
    cfg = config.load(ROOT / "config.example.toml")
    cfg = replace(cfg, location=HOME,
                  display=replace(cfg.display, min_refresh_s=60),
                  quiet_hours=config.QuietHours(config._parse_time(quiet[0]),
                                                config._parse_time(quiet[1])))
    now = [1_000_000.0]
    src, disp = FakeSource(), FakeDisplay()
    fetch, _ = fake_adsbdb({})
    b = Board(cfg, src, Enricher(Cache(tmp_path / "c.sqlite"), fetch), disp,
              Stats(tmp_path / "s.sqlite"), clock=lambda: now[0])
    return b, src, disp, now


def test_board_redraws_only_on_change_and_throttles(tmp_path):
    b, src, disp, now = make_board(tmp_path)
    src.planes = [ac("a", 0.01)]
    assert b.step() and disp.shown == 1
    now[0] += 15
    assert b.step() is None and disp.shown == 1          # same plane: no redraw
    src.planes = [ac("b", 0.01)]
    now[0] += 15
    assert b.step() is None and disp.shown == 1          # new plane but < 60 s: throttled
    now[0] += 40
    assert b.step() and disp.shown == 2                  # 70 s since last refresh


def test_board_respects_quiet_hours(tmp_path):
    b, src, disp, _ = make_board(tmp_path, quiet=("00:00", "23:59"))
    src.planes = [ac("a", 0.01)]
    assert isinstance(b.step(), Summary) and disp.shown == 1  # summary, not the plane
    assert b.step() is None and disp.shown == 1               # then stays still


def test_board_survives_source_error(tmp_path):
    b, src, disp, _ = make_board(tmp_path)

    def boom():
        raise OSError("down")
    src.fetch = boom
    assert b.step() is None
