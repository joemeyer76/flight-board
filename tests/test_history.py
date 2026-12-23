from dataclasses import replace

from flightboard import panels, render
from flightboard.model import SAMPLE, Flight
from flightboard.render import render_flight
from test_stage1 import ac, make_board


def _log(b, now, n=4):
    """Log n planes, one a minute apart, newest last: P1 .. Pn."""
    for i in range(1, n + 1):
        b.stats.record(Flight(hex=f"h{i}", callsign=f"P{i}", aircraft_type="B38M",
                              altitude_ft=1000 * i), now - (n - i) * 60)


def test_up_steps_back_and_down_returns_to_live(tmp_path):
    b, src, disp, now = make_board(tmp_path)
    _log(b, now[0])
    b.browse("up")
    assert b.step().callsign == "P4"            # newest first
    b.browse("up")
    assert b.step().callsign == "P3"
    for _ in range(6):                          # stops at the oldest kept
        b.browse("up")
    assert b.step().callsign == "P1"
    b.browse("down")
    assert b.step().callsign == "P2"
    b.browse("down"), b.browse("down")
    assert b.step().callsign == "P4"
    b.browse("down")                            # past the newest: live again
    assert b.manual is None and b.hist == []


def test_down_while_live_does_nothing(tmp_path):
    b, *_ = make_board(tmp_path)
    b.browse("down")
    assert b.manual is None


def test_no_history_yet(tmp_path):
    b, *_ = make_board(tmp_path)
    b.browse("up")
    assert b.manual is None


def test_history_limit_and_skips_plane_on_screen(tmp_path):
    b, src, disp, now = make_board(tmp_path)
    b.cfg = replace(b.cfg, display=replace(b.cfg.display, history=2))
    _log(b, now[0] - 600)
    src.planes = [ac("h4", 0.01, cs="P4")]      # P4 is overhead right now
    assert b.step().callsign == "P4"
    b.browse("up")
    assert [s.callsign for s in b.hist] == ["P3", "P2"]   # P4 skipped, capped at 2
    assert b.step().callsign == "P3"


def test_history_holds_then_returns_to_live(tmp_path):
    b, src, disp, now = make_board(tmp_path)
    _log(b, now[0])
    b.browse("up")
    assert b.step().callsign == "P4"
    now[0] += 200                               # past the 90 s hold
    b.step()
    assert b.manual is None


def test_history_card_renders():
    p = panels.get("lcd_hdmi")
    f = Flight(hex="h", callsign="SWA1", aircraft_type="B38M", altitude_ft=6200)
    from datetime import datetime, timedelta
    now = datetime(2026, 12, 9, 15, 0)
    for seen in (now - timedelta(minutes=20), now - timedelta(days=1)):
        img = render_flight(p, f, now, seen_at=seen, page=(2, 10))
        assert img.size == (p.width, p.height)


def test_lcd_departure_replaces_live_until_idle(tmp_path, monkeypatch):
    b, src, display, now = make_board(tmp_path)
    display.panel = panels.get("lcd_hdmi")
    b.cfg = replace(b.cfg, display=replace(b.cfg.display, min_refresh_s=0, empty_after_s=60,
                                           screens=("summary",)))
    calls = []

    def capture(*args, **kwargs):
        calls.append(kwargs)
        return render_flight(*args, **kwargs)

    monkeypatch.setattr("flightboard.app.render_flight", capture)
    src.planes = [ac("abc123", 0.01)]
    b.step()
    now[0] += 10
    src.planes = [ac("abc123", 0.01, alt=8100)]
    b.step()
    last_seen = now[0]
    src.planes = []
    now[0] += 5
    assert b.step().altitude_ft == 8100
    assert b.screen == ("last", "abc123")
    assert calls[-1]["planes_today"] == 1
    assert calls[-1]["seen_at"].timestamp() == last_seen
    now[0] += 59
    assert b.step() is None
    now[0] += 1
    b.step()
    assert b.screen[0] == "summary"


def test_lcd_past_cards_share_smaller_art_and_replace_live_stats(monkeypatch):
    from datetime import datetime

    panel = panels.get("lcd_hdmi")
    now = datetime(2026, 12, 9, 13, 5)
    seen = now.replace(minute=4)
    monkeypatch.setattr(render, "HOME_BUTTON", True)
    boxes, labels = [], []
    monkeypatch.setattr(render, "_plane", lambda d, p, f, box, *a, **kw: boxes.append(box))
    monkeypatch.setattr(render, "_text", lambda d, xy, value, *a, **kw: labels.append(value))
    render_flight(panel, SAMPLE, now)
    for extra, title, value in [({"planes_today": 37}, "just passed", "37"),
                                ({"page": (2, 10)}, "earlier flight", "2 of 10")]:
        labels.clear()
        render_flight(panel, SAMPLE, now, seen_at=seen, **extra)
        assert {title, value, "last altitude", "8,400 ft", "seen at"} <= set(labels)
        assert labels.count("1:04 PM") == 1
        assert not {"speed", "distance", "overhead now"}.intersection(labels)
    live, last, history = boxes
    assert last == history
    for axis in (0, 1):
        assert abs(last[axis] + last[axis+2] - live[axis] - live[axis+2]) < 0.01
        assert abs(last[axis+2] - last[axis] - 0.9 * (live[axis+2] - live[axis])) < 0.01
