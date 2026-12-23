from dataclasses import replace
from datetime import datetime

import pytest

from flightboard import config, model, panels, render, web
from flightboard.full_radar import FullRadar
from flightboard.radar import RadarView
from flightboard.sources import Aircraft
from test_stage1 import make_board

LCD = panels.get("lcd_hdmi")
PLANE = Aircraft("a1b2c3", 27.6, -82.54, "UAL1234", 8200, speed_kt=213, track_deg=90)


def tap_box(view, box):
    x1, y1, x2, y2 = box
    view.tap((x1+x2)/(2*LCD.width), (y1+y2)/(2*LCD.height))


def test_selection_tracks_identity_and_closes_on_departure(monkeypatch):
    monkeypatch.setattr(render, "HOME_BUTTON", True)
    view = FullRadar(LCD, 27.5, -82.57)
    view.update([PLANE], 0)
    frame = view.frame(0)
    assert view.map_box == (0, 0, *frame.size)
    assert frame != view.frame(2)
    x, y = view.targets[PLANE.hex]
    left, top, _, _ = view.rows[PLANE.hex]
    point = 27, int(top+4)
    assert 0 < view.overlay[1][1].getpixel(point)[3] < 255
    view.tap(x / LCD.width, y / LCD.height)
    view.frame(2)
    assert view.selected == PLANE.hex and not view.details
    assert view.overlay[1][1].getpixel(point)[3] == 255
    view.update([PLANE, replace(PLANE, hex="abc123", lat=27.51)], 3)
    view.frame(3)
    tap_box(view, view.rows[PLANE.hex])
    view.frame(3)
    assert view.details and view.popup
    previous = view.popup
    view.flights[PLANE.hex] = (model.SAMPLE, 3)
    view.frame(4)
    assert view.popup.height > previous.height
    view.tap(.1, .1)
    assert not view.details and not view.selected
    view.frame(5)
    tap_box(view, view.label_boxes[PLANE.hex])
    assert view.selected == PLANE.hex
    view.update([], 6)
    view.frame(6)
    assert not view.rows and not view.selected and not view.popup


def test_default_and_dashboard_switch(tmp_path, monkeypatch):
    p = tmp_path / "config.toml"
    p.write_text("[location]\nlat=27.5\nlon=-82.57\n")
    monkeypatch.setattr(web, "CONFIG", p)
    assert config.load(p).display.radar_layout == "full"
    assert 'value="full" selected' in web._screens_section({}, {}, str)
    b, _, display, _ = make_board(tmp_path)
    display.panel = LCD
    for layout, expected in (("split", RadarView), ("full", FullRadar)):
        web.Handler._handle(None, "/screens", {"screen_skymap":"on", "radar_layout":layout})
        b.cfg = config.load(p)
        b.radar = None
        b._radar_update(datetime.now())
        assert type(b.radar) is expected
        assert b.cfg.display.screens == ("skymap",)
    with pytest.raises(ValueError):
        web.Handler._handle(None, "/screens", {"radar_layout":"unknown"})
    b.aircraft = [PLANE]
    b._radar_update(datetime.now())
    b.radar.frame(b.radar.t0)
    b._radar_tap(.8, .21)
    assert b.radar.selected == PLANE.hex and b.manual[0] == "skymap"


def test_radar_lookup_does_not_log_an_overhead_visit(tmp_path):
    from concurrent.futures import Future
    from types import SimpleNamespace

    b, _, display, _ = make_board(tmp_path)
    display.panel = LCD
    b.aircraft = [PLANE]
    b._radar_update(datetime.now())
    job = Future()
    b.visits = SimpleNamespace(pool=SimpleNamespace(submit=lambda fn, c: job), resolve=None)
    b.radar.frame(b.radar.t0)
    b._radar_tap(.8, .21)
    b._radar_tap(.8, .21)
    b.radar.frame(b.radar.t0)
    assert b.radar.details and b.radar.last_info is None
    job.set_result(model.SAMPLE)
    b.radar.frame(b.radar.t0 + 1)
    assert b.radar.last_info == model.SAMPLE
    assert not b.flights and b.stats.today(datetime.now()).count == 0
