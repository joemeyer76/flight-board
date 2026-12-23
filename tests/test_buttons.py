import tomllib
from dataclasses import replace
from datetime import datetime, timezone

from flightboard import panels, render
from flightboard.model import SAMPLE, Flight
from test_stage1 import make_board

LCD = panels.get("lcd_hdmi")


def _icon_columns(img, y0, y1, band):
    """x positions in the header strip whose pixels differ from the header color."""
    px = img.load()
    return [x for x in range(img.width)
            if any(abs(sum(px[x, y]) - sum(band)) > 120 for y in range(int(y0), int(y1)))]


def test_zones_cover_the_drawn_buttons_and_do_not_overlap():
    z = render.button_zones(LCD)
    W = LCD.width
    u = LCD.height / 480
    for pad in (24 * u, 16 * u):            # normal cards and the tighter sky-map header
        b = render.header_buttons(LCD, pad)
        for name in ("mode", "gear", "home"):
            x0, x1 = b[name]
            assert z[name][0] <= x0 / W and x1 / W <= z[name][2], (name, pad)
    assert z["gear"][2] <= z["home"][0]
    assert z["mode"][2] <= z["gear"][0]


def test_zones_match_a_rendered_flight_card():
    render.HOME_BUTTON = True
    try:
        img = render.render_flight(LCD, SAMPLE)
    finally:
        render.HOME_BUTTON = False
    band = img.getpixel((5, 5))
    u = LCD.height / 480
    cols = _icon_columns(img, 30 * u, 60 * u, band)
    z = render.button_zones(LCD)
    mode = [x for x in cols if z["mode"][0] * LCD.width <= x <= z["mode"][2] * LCD.width]
    gear = [x for x in cols if z["gear"][0] * LCD.width <= x <= z["gear"][2] * LCD.width]
    home = [x for x in cols if x >= z["home"][0] * LCD.width]
    for name, columns in (("mode", mode), ("gear", gear), ("home", home)):
        x0, x1 = render.header_buttons(LCD)[name]
        assert len(columns) > 12 * u, name
        assert x0 + 4 * u <= min(columns) <= max(columns) <= x1 - 4 * u, name
    # and the old bug: no part of the gear may fall inside the home zone
    gx0, gx1 = render.header_buttons(LCD)["gear"]
    assert gx1 / LCD.width < z["home"][0]


def test_mode_switch_overrides_auto_and_redraws_the_clock(tmp_path, monkeypatch):
    board, _, display, now = make_board(tmp_path)
    now[0] = datetime(2026, 12, 12, 17, tzinfo=timezone.utc).timestamp()
    display.panel = LCD
    frames = []
    display.show = frames.append
    board.cfg = replace(board.cfg, display=replace(board.cfg.display, screens=("clock",)),
                        appearance={"theme": "midnight", "mode": "auto"})
    board.config_path = tmp_path / "config.toml"
    board.config_path.write_text('[appearance]\ntheme = "midnight"\nmode = "auto"\n')
    monkeypatch.setattr(render, "LOOK", None)
    monkeypatch.setattr(render, "HOME_BUTTON", True)

    assert board.step() == "clock" and not render.LOOK.dark
    board._toggle_mode()
    assert board.step() == "clock" and render.LOOK.dark
    assert frames[-1].getpixel((0, 0)) == render.LOOK.bg
    assert render.LOOK.fg in {color for _, color in frames[-1].getcolors(65536)}
    assert tomllib.loads(board.config_path.read_text())["appearance"] == {"theme": "midnight", "mode": "dark"}

    board._toggle_mode()
    assert board.step() == "clock" and not render.LOOK.dark
    assert tomllib.loads(board.config_path.read_text())["appearance"]["mode"] == "light"
    x0, x1 = render.header_buttons(LCD)["mode"]
    icon = (round(x0), 20, round(x1), 80)
    assert frames[-2].crop(icon).tobytes() != frames[-1].crop(icon).tobytes()


def test_lcd_updates_ufo_lights_between_polls_without_touch(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import pytest
    from flightboard import app, ufo
    from test_stage1 import ac

    board, source, display, _ = make_board(tmp_path)
    board.cfg = replace(board.cfg, display=replace(board.cfg.display, backend="lcd", touch=False))
    board.animated = True
    display.panel = LCD
    source.planes = [ac("unknown", 0.01)]
    board.enricher.flight = lambda candidate: Flight(hex=candidate.ac.hex)
    monotonic = [1.0]
    patches = []

    class Finished(Exception):
        pass

    def show_region(frame, box):
        assert box == frame.info[ufo.LIGHTS].box
        patches.append(frame.crop(box).tobytes())
        if len(patches) == 2:
            raise Finished

    def sleep(seconds):
        monotonic[0] += seconds
        assert monotonic[0] <= 3, "lights did not update twice before the next poll"

    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: monotonic[0], sleep=sleep))
    monkeypatch.setattr(render, "LOOK", None)
    display.show_region = show_region
    with pytest.raises(Finished):
        board.run()
    assert display.shown == 1 and patches[0] != patches[1]


def test_radar_labels_never_overlap():
    from flightboard.radar import RadarView
    from flightboard.sources import Aircraft
    # five planes bunched near the center, the worst case for labels
    ac = [Aircraft(f"a{i}", 27.95 + 0.004 * i, -82.46 + 0.003 * i, f"TEST{i}{i}{i}", 3000,
                   speed_kt=200, track_deg=90) for i in range(5)]
    v = RadarView(LCD, 27.95, -82.46)
    v.update(ac, 0.0, None, datetime(2026, 12, 10, 14, 0))
    boxes = []
    from PIL import ImageDraw
    v.frame(0.0)                                  # builds the base layer
    rec = ImageDraw.Draw(v.base.copy())
    real_text = rec.text

    def spy(pos, text, **kw):
        boxes.append(rec.textbbox(pos, text, font=kw["font"], anchor=kw.get("anchor"),
                                  stroke_width=kw.get("stroke_width", 0)))
        return real_text(pos, text, **kw)
    rec.text = spy
    labels = [(True, i, *v.proj(a.lon, a.lat), a.callsign, False, (255, 255, 255))
              for i, a in enumerate(ac)]
    v._labels(rec, labels)
    assert boxes, "some labels were drawn"
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3]
