from dataclasses import replace

from flightboard import panels
from flightboard.model import Flight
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
