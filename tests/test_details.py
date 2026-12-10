from dataclasses import replace
from datetime import datetime, timedelta

from flightboard import details, panels, weather
from flightboard.model import Flight
from flightboard.weather import Hour
from test_stage1 import make_board

LCD = panels.get("lcd_hdmi")
NOW = datetime(2026, 12, 9, 14, 30).astimezone()
WINDY = replace(weather.SAMPLE, hours=[
    Hour(datetime(2026, 12, 9, 14) + timedelta(hours=i), 70 + i % 5, (i * 7) % 80, "partly",
         5 + i % 9, ["N", "NE", "SE", "SW"][i % 4]) for i in range(24)])


def _ok(img):
    assert img is not None and img.size == (LCD.width, LCD.height)


def test_every_detail_view_renders():
    for name, views in details.VIEWS.items():
        for v in views:
            _ok(details.render(name, v, LCD, NOW, WINDY, 27.95, -82.46))


def test_wind_view_without_hourly_wind():
    _ok(details.render("weather", "wind", LCD, NOW, weather.SAMPLE))   # sample has no wind


def test_weather_views_need_a_forecast():
    assert details.render("weather", "rain", LCD, NOW, None) is None


def test_moon_phases_are_next_four_in_order():
    ph = details.moon_phases(NOW)
    assert len(ph) == 4 and all(p[1] > NOW for p in ph)
    assert [p[1] for p in ph] == sorted(p[1] for p in ph)
    assert len({p[0] for p in ph}) == 4


def test_nws_wind_speed_parsing():
    assert weather._mph({"windSpeed": "10 mph"}) == 10
    assert weather._mph({"windSpeed": "5 to 15 mph"}) == 15
    assert weather._mph({}) is None


def test_up_down_on_weather_steps_through_details(tmp_path):
    b, src, disp, now = make_board(tmp_path)
    b.manual = ("weather", now[0] + 60)
    b.browse("up")
    assert b.detail == ("weather", 1)
    for _ in range(5):
        b.browse("up")
    assert b.detail == ("weather", 3)            # rain, week, wind: stops at the last
    b.browse("down"), b.browse("down"), b.browse("down")
    assert b.detail is None and b.manual[0] == "weather"   # back to the main view
    b.browse("down")
    assert b.detail is None                      # nothing below the main view


def test_up_on_plane_screens_still_browses_history(tmp_path):
    b, src, disp, now = make_board(tmp_path)
    b.stats.record(Flight(hex="h1", callsign="P1"), now[0] - 60)
    b.manual = ("summary", now[0] + 60)
    b.browse("up")
    assert b.manual[0] == "history" and b.detail is None
