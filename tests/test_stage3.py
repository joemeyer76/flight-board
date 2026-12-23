"""Stage 3: settings writer, setup page and Wi-Fi setup card."""

import tomllib
from pathlib import Path

from flightboard import panels, settings, web
from flightboard.render import render_setup, render_summary
from flightboard.stats import SAMPLE_SUMMARY

EXAMPLE = Path(__file__).parent.parent / "config.example.toml"


def test_update_keeps_comments_and_changes_values(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text(EXAMPLE.read_text())
    settings.update(p, {"location": {"lat": 28.1, "lon": -82.2, "label": 'Tampa, "FL"'},
                        "filter": {"radius_mi": 3.5},
                        "quiet_hours": {"start": "22:30", "end": "07:00"}})
    data = tomllib.loads(p.read_text())
    assert data["location"] == {"lat": 28.1, "lon": -82.2, "label": 'Tampa, "FL"'}
    assert data["filter"]["radius_mi"] == 3.5
    assert data["filter"]["max_altitude_ft"] == 50000
    assert data["quiet_hours"] == {"start": "22:30", "end": "07:00"}
    assert "# only planes within this distance" in p.read_text()


def test_update_adds_missing_section(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[location]\nlat = 1.0\nlon = 2.0\n')
    settings.update(p, {"quiet_hours": {"start": "21:00"}})
    assert tomllib.loads(p.read_text())["quiet_hours"]["start"] == "21:00"


def test_location_form_with_coordinates(tmp_path, monkeypatch):
    p = tmp_path / "config.toml"
    p.write_text(EXAMPLE.read_text())
    monkeypatch.setattr(web, "CONFIG", p)
    msg = web.Handler._handle(None, "/location", {"lat": "27.9", "lon": "-82.5"})
    assert "27.9000" in msg
    assert tomllib.loads(p.read_text())["location"]["lat"] == 27.9


def test_setup_and_summary_cards_render():
    for key in panels.PANELS:
        panel = panels.get(key)
        assert render_setup(panel, "FlightBoard-Setup", "http://10.42.0.1").size == \
            (panel.width, panel.height)
        assert render_setup(panel, "FlightBoard-Setup", "http://10.42.0.1",
                            bluetooth="Flights").size == (panel.width, panel.height)
        assert render_summary(panel, SAMPLE_SUMMARY, setup_url="http://x.local").size == \
            (panel.width, panel.height)


def test_damaged_database_is_replaced(tmp_path):
    from flightboard.stats import Stats

    p = tmp_path / "stats.sqlite"
    p.write_bytes(b"this is not a database" * 100)
    s = Stats(p)
    assert s.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert (tmp_path / "stats.sqlite.bad").exists()


def test_lcd_framebuffer_scales_and_writes(tmp_path):
    from PIL import Image

    from flightboard.display import FramebufferDisplay

    panel = panels.get("lcd_hdmi")
    d = FramebufferDisplay(panel, tmp_path / "fb0")
    d.size, d.bpp, d.stride = (1024, 600), 32, 1024 * 4
    d.show(Image.new("RGB", (panel.width, panel.height), (255, 0, 0)))
    data = (tmp_path / "fb0").read_bytes()
    assert len(data) == 1024 * 600 * 4
    assert data[512 * 4 + 300 * 4096: 512 * 4 + 300 * 4096 + 3] == bytes((0, 0, 255))  # BGR red
    d.bpp, d.stride = 16, 1024 * 2
    assert len(d.frame_bytes(Image.new("RGB", (800, 480)))) == 1024 * 600 * 2


def test_weather_parse_and_render():
    from flightboard import weather
    from flightboard.render import render_weather

    def period(start, temp, day, text, pop=0):
        return {"startTime": start, "temperature": temp, "isDaytime": day,
                "shortForecast": text, "probabilityOfPrecipitation": {"value": pop},
                "windDirection": "SE", "windSpeed": "10 mph"}

    point = {"properties": {"relativeLocation": {"properties": {"city": "Tampa", "state": "FL"}}}}
    daily = {"properties": {"periods": [
        period("2026-12-05T18:00:00-05:00", 68, False, "Mostly Clear"),
        period("2026-12-06T06:00:00-05:00", 82, True, "Chance Showers", 40),
        period("2026-12-06T18:00:00-05:00", 66, False, "Clear")]}}
    hourly = {"properties": {"periods": [
        period("2026-12-05T18:00:00-05:00", 75, False, "Partly Cloudy", 10)]}}
    w = weather.parse(point, daily, hourly)
    assert (w.place, w.temp, w.sky, w.high, w.low) == ("Tampa, FL", 75, "partly_night", None, 68)
    assert [(d.name, d.high, d.low, d.sky) for d in w.days] == \
        [("Tonight", None, 68, "partly_night"), ("Sun", 82, 66, "rain")]
    assert weather.sky_kind("Slight Chance Showers And Thunderstorms") == "storm"
    for key in panels.PANELS:
        panel = panels.get(key)
        for wx in (w, weather.SAMPLE):
            assert render_weather(panel, wx).size == (panel.width, panel.height)


def test_astro_florida_december():
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from flightboard import astro

    s = astro.sun(date(2026, 12, 5), 27.5, -82.57, ZoneInfo("America/New_York"))
    assert (s.sunrise.hour, s.sunset.hour) == (7, 17)
    m = astro.moon(datetime(2026, 12, 5, 19, tzinfo=ZoneInfo("America/New_York")))
    assert m.name == "Waning Crescent" and m.next_new.date() == date(2026, 12, 9)


def test_new_cards_and_led_look():
    from datetime import datetime

    from flightboard.display import led_look
    from flightboard.render import render_clock, render_skymap, render_sun_moon
    from flightboard.sources import Aircraft

    ac = [Aircraft("a1", 27.55, -82.6, "UAL1", 8000, track_deg=90),
          Aircraft("a2", 27.9, -82.3, "DAL2", 30000, track_deg=200),
          Aircraft("a3", 27.5, -82.57, None, None, on_ground=True)]
    for key in panels.PANELS:
        p = panels.get(key)
        for img in (render_sun_moon(p, 27.5, -82.57, datetime(2026, 12, 5, 21).astimezone()),
                    render_clock(p, datetime(2026, 12, 5, 9, 5), "Sunset 5:35 PM"),
                    render_skymap(p, ac, 27.5, -82.57, highlight="a1"),
                    render_skymap(p, [], 27.5, -82.57)):
            assert img.size == (p.width, p.height)
    led = led_look(render_clock(panels.get("lcd_hdmi")), (1024, 600), 128)
    assert led.size == (1024, 600) and led.getpixel((2, 2))[0] < 30  # background stays dark


def test_usmap_and_radar_frames():
    from flightboard import usmap
    from flightboard.radar import RadarView
    from flightboard.sources import Aircraft

    disc = usmap.render_circle(27.5, -82.57, 25, 200)
    assert disc.size == (200, 200) and disc.getpixel((0, 0))[3] == 0   # outside the circle
    assert usmap.load() is not None and len(usmap.load().places) > 1000
    p = panels.get("lcd_hdmi")
    v = RadarView(p, 27.5, -82.57)
    v.update([Aircraft("a1", 27.6, -82.5, "UAL1", 9000, speed_kt=250, track_deg=45)], 0.0, "a1")
    assert v.frame(0.5).size == (p.width, p.height)
    assert v.frame(30).size == (p.width, p.height)


def test_radar_rings_compensate_for_rectangular_hdmi_pixels(tmp_path):
    from flightboard.display import _pixel_aspect
    from flightboard.radar import RadarView

    port = tmp_path / "card1-HDMI-A-1"
    port.mkdir()
    (port / "enabled").write_text("enabled\n")
    edid = bytearray(128)
    edid[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    edid[54:72] = bytes([1, 0, 0, 0, 0x40, 88, 0, 0x20, 0, 0, 0, 0, 154, 86, 0, 0, 0, 0])
    edid[-1] = (-sum(edid)) % 256
    (port / "edid").write_bytes(edid)
    p = panels.get("lcd_hdmi")
    pixel_aspect = _pixel_aspect((p.width, p.height), drm=tmp_path)
    assert pixel_aspect > 1
    assert _pixel_aspect((1920, 1080), drm=tmp_path) == 1.0

    radar = RadarView(p, 0.0, 0.0, pixel_aspect=pixel_aspect)
    width, height = radar.scope_size
    assert width < height and abs(width * pixel_aspect - height) <= 1
    east, _ = radar.proj(0.1, 0.0)
    _, south = radar.proj(0.0, -0.1)
    assert abs((east - radar.cx) * pixel_aspect - (south - radar.cy)) < 0.001
    assert radar.frame(0.5).size == (p.width, p.height)


def test_type_profiles_and_blueprint():
    from flightboard import art, profiles

    for code in ("B738", "B38M", "A21N", "B77W", "B788", "E75L", "CRJ9"):
        assert profiles.spec_for(code)
        for style in ("color", "blueprint"):
            img = art.plane("narrow", (10, 20, 30), 200, code, style)
            assert img.mode == "RGBA" and img.getbbox()
    assert profiles.spec_for("ZZZZ") is None
    assert art.plane("piston_high", (1, 2, 3), 120, "C172").getbbox()   # falls back by kind


def test_themes_resolve_and_render():
    from datetime import datetime, timezone

    from flightboard import panels, render, theme
    from flightboard.model import SAMPLE

    p = panels.get("lcd_hdmi")
    try:
        for name in theme.THEMES:
            for mode in ("light", "dark"):
                render.LOOK = theme.resolve({"theme": name, "mode": mode})
                assert render.LOOK.dark == (mode == "dark")
                img = render.render_flight(p, SAMPLE)
                assert img.getpixel((5, 0)) == render.LOOK.bg
        look = theme.resolve({"theme": "classic", "bg": "#102030", "font": "mono", "planes": "line"})
        assert look.bg == (16, 32, 48) and look.font == "mono" and look.planes == "line"
        noon = datetime(2026, 12, 9, 17, 0, tzinfo=timezone.utc)
        assert not theme.is_dark("auto", noon, 27.5, -82.6)
        assert theme.is_dark("auto", noon.replace(hour=3), 27.5, -82.6)
        render.LOOK = theme.resolve({})
        assert render.render_menu(p, {}).size == (1024, 600)
    finally:
        render.LOOK = None


def test_menu_cycles_choices():
    from flightboard import render

    ap = render.next_choice({}, "theme")
    assert ap["theme"] == "airport"
    ap = render.next_choice({"mode": "auto"}, "mode")
    assert ap["mode"] == "light"
    assert render.next_choice({}, "font")["font"] == "inter"


def test_settings_page_has_appearance(tmp_path, monkeypatch):
    from flightboard import web

    cfg = tmp_path / "config.toml"
    cfg.write_text('[location]\nlat = 27.5\nlon = -82.6\n[appearance]\ntheme = "airport"\n')
    monkeypatch.setattr(web, "CONFIG", cfg)
    monkeypatch.setattr(web.wifi, "current_ssid", lambda: "Home")
    monkeypatch.setattr(web.wifi, "hotspot_active", lambda: False)
    monkeypatch.setattr(web.wifi, "scan", lambda: [])
    html = web.page()
    assert "<h2>appearance</h2>" in html and 'value="airport" selected' in html


def test_markets_parse_and_render():
    from flightboard import markets, panels, render

    assert markets.clean("aapl, $btc  voo aapl") == ["AAPL", "BTC", "VOO"]
    assert markets.yahoo_symbol("BTC") == "BTC-USD" and markets.yahoo_symbol("VOO") == "VOO"
    data = {"chart": {"result": [{"meta": {"regularMarketPrice": 110.0, "chartPreviousClose": 100.0,
                                           "shortName": "Thing", "currency": "USD",
                                           "instrumentType": "EQUITY"},
                                  "indicators": {"quote": [{"close": [100, None, 105, 110]}]}}]}}
    q = markets.parse("THG", data)
    assert q.points == [100, 105, 110] and round(q.change_pct) == 10
    m = markets.Markets(["thg", "bad"], fetcher=lambda s: q if s == "THG" else 1 / 0)
    m.refresh()
    got = m.get()
    assert got and [x.symbol for x in got[0]] == ["THG"]
    assert render.render_markets(panels.get("lcd_hdmi"), markets.SAMPLE).size == (1024, 600)


def test_rotation_off_stays_put(tmp_path):
    from dataclasses import replace

    from test_stage1 import make_board

    b, src, disp, now = make_board(tmp_path)
    b.cfg = replace(b.cfg, display=replace(b.cfg.display, screens=("summary", "weather"),
                                           rotate=False))
    b.swipe("left")
    assert b.idle_idx == 1
    src.planes = []
    now[0] += 181 + 3600            # long after the hold: no rotation, stays on weather
    b.manual = None
    b.step()
    assert b.idle_idx == 1


def test_helicopter_profiles():
    from flightboard import art, profiles

    for code in ("R22", "R44", "H500", "EC35", "EC45", "B407", "S76", "A139", "H60", "EXPL"):
        sp = profiles.heli_spec(code)
        assert sp
        for role, shape, *args in profiles.heli_parts(sp):   # all inside the frame
            pts = args[0] if shape in ("poly", "line") else [args[0][:2], args[0][2:]]
            assert all(-0.5 <= x <= 100.5 and -2 <= y <= 42 for x, y in pts), (code, role)
        for style in ("color", "blueprint"):
            assert art.plane("heli", (1, 2, 3), 200, code, style).getbbox()


def test_bundled_fonts_load_regular_and_bold_faces():
    from flightboard import render, theme

    for family in (*render.STATIC_FONTS, *render.VARIABLE_FONTS):
        assert family in theme.FONTS
        regular = render._font_of(32, False, family)
        bold = render._font_of(32, True, family)
        assert not render._is_bold(regular)
        assert render._is_bold(bold)
        assert bytes(regular.getmask("SWA2211")) != bytes(bold.getmask("SWA2211"))
