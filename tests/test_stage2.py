from datetime import datetime

import pytest
from PIL import Image

from flightboard import cli, panels
from flightboard.model import SAMPLE, Flight
from flightboard.render import airline_color, render_flight, render_offline, render_summary
from flightboard.stats import SAMPLE_SUMMARY, Stats, Summary

from test_stage0 import ROOT
from test_stage1 import ac, make_board

KEYS = sorted(panels.PANELS)


def colors(img):
    return {c for _, c in img.getcolors(maxcolors=1 << 16)}


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("screen", ["flight", "summary", "offline"])
def test_every_screen_uses_only_panel_colors(tmp_path, key, screen):
    out = tmp_path / "x.png"
    assert cli.main(["--once", "--sample", "--screen", screen, "--panel", key,
                     "--config", str(ROOT / "config.example.toml"), "--out", str(out)]) == 0
    img = Image.open(out).convert("RGB")
    assert colors(img) <= set(panels.get(key).palette)


@pytest.mark.parametrize("key", KEYS)
def test_renders_cope_with_sparse_data(key):
    p = panels.get(key)
    for img in (render_flight(p, Flight(hex="abc123", aircraft_type="C172")),
                render_summary(p, Summary(count=0)),
                render_offline(p, None)):
        assert img.size == (p.width, p.height)


def test_airline_colors_map_to_panel():
    six, four = panels.get("waveshare_7in3e"), panels.get("waveshare_10in85g")
    assert airline_color(six, "FFT123") == panels.GREEN
    assert airline_color(four, "FFT123") in four.palette
    assert airline_color(six, "N512JX") == panels.BLACK  # tail number: private


def test_stats_dedupe_and_today(tmp_path):
    s = Stats(tmp_path / "s.sqlite")
    t = datetime(2026, 12, 1, 14, 0).timestamp()
    assert s.record(SAMPLE, t)
    assert not s.record(SAMPLE, t + 60)                 # same plane, same pass
    assert s.record(SAMPLE, t + 3600)                   # back an hour later
    s.record(Flight(hex="ffffff", callsign="N1"), t - 20 * 3600)  # yesterday
    day = s.today(datetime(2026, 12, 1, 15, 0))
    assert day.count == 2 and day.top_airline == "United Airlines"
    assert day.recent[0].t == t + 3600


def test_board_shows_summary_after_empty_sky(tmp_path):
    b, src, disp, now = make_board(tmp_path)
    src.planes = [ac("a", 0.01)]
    assert isinstance(b.step(), Flight)
    src.planes = []
    now[0] += 60
    assert b.step() is None                             # just left: keep the plane up
    now[0] += 200
    s = b.step()
    assert isinstance(s, Summary) and s.count == 1 and disp.shown == 2
    now[0] += 60
    assert b.step() is None                             # same summary: no redraw


def test_board_offline_card_after_sustained_failure(tmp_path):
    b, src, disp, now = make_board(tmp_path)

    def boom():
        raise OSError("down")
    src.fetch = boom
    assert b.step() is None                             # one blip: ignore
    now[0] += 400
    assert b.step() == "offline" and disp.shown == 1
    now[0] += 60
    assert b.step() is None and disp.shown == 1         # don't redraw the same card


def test_describe_known_unknown_and_category():
    from flightboard.aircraft import describe
    assert describe("B738") == ("Boeing 737-800", "narrow")
    assert describe("ZZZZ", "A7") == ("ZZZZ", "heli")
    assert describe("A321X", None, {"manufacturer": "Airbus", "type": "A321 231SL"})[0] \
        == "Airbus A321"
    assert describe(None, None) == (None, "narrow")


@pytest.mark.parametrize("key", KEYS)
def test_every_silhouette_renders_in_palette(key):
    from flightboard import silhouette
    from flightboard.display import quantize
    p = panels.get(key)
    for kind in silhouette.SHAPES:
        for f in (Flight(hex="a", kind=kind, aircraft_type="B738", aircraft_name="X"),
                  Flight(hex="a", kind=kind, aircraft_type="B738", origin="TPA", destination="ATL")):
            img = quantize(render_flight(p, f), p)
            assert colors(img) <= set(p.palette)


def test_idle_screens_rotate_and_swipe(tmp_path, monkeypatch):
    from dataclasses import replace

    b, src, disp, now = make_board(tmp_path)
    b.cfg = replace(b.cfg, display=replace(b.cfg.display, screens=("summary", "sun", "clock"),
                                           rotate_s=30, min_refresh_s=10))
    src.planes = []
    assert isinstance(b.step(), Summary)   # drawn at power-on
    now[0] += 181                           # sky empty long enough: rotation starts
    assert b.step() == "sun"
    now[0] += 31
    assert b.step() == "clock"
    b.swipe("right")                      # back to sun, held for a while
    assert b.step() == "sun"
    now[0] += 40
    assert b.step() is None               # still held on sun


def test_touch_classify():
    from flightboard.touch import classify

    assert classify(3000, 2000, 500, 2100, 4096) == "left"
    assert classify(500, 2000, 3000, 1900, 4096) == "right"
    assert classify(2000, 2000, 2010, 2005, 4096) == "tap"
    assert classify(2000, 500, 2100, 3500, 4096) == "down"   # vertical swipe
    assert classify(2000, 3500, 2100, 500, 4096) == "up"
    assert classify(2000, 2000, 2400, 2500, 4096) is None    # short diagonal


def test_home_returns_to_first_screen(tmp_path):
    from dataclasses import replace

    b, src, disp, now = make_board(tmp_path)
    b.cfg = replace(b.cfg, display=replace(b.cfg.display, screens=("summary", "sun", "clock")))
    src.planes = []
    b.step()
    b.swipe("left")
    assert b.step() == "sun"
    b.home()
    assert isinstance(b.step(), Summary)   # straight back, no waiting
