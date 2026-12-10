from flightboard import panels
from flightboard.render import render_summary
from flightboard.stats import SAMPLE_SUMMARY, Seen, Summary

LCD = panels.get("lcd_hdmi")


def _ok(img, panel=LCD):
    assert img.size == (panel.width, panel.height)
    assert len(img.getcolors(1 << 20) or []) > 50   # actually drew something


def test_last_visitor_with_sample_day():
    _ok(render_summary(LCD, SAMPLE_SUMMARY, setup_url="http://flighttracker.local"))


def test_no_planes_yet():
    _ok(render_summary(LCD, Summary(count=0), setup_url="http://flighttracker.local"))


def test_unknown_type_local_flight_single_plane_no_qr():
    s = Summary(count=1, recent=[Seen(1733080000, "N999ZZ", None, None, None, "ZZZZ", 1200)])
    _ok(render_summary(LCD, s))


def test_long_names_fit():
    s = Summary(count=128, recent=[
        Seen(1733080000, "AAL123456", "An Airline With A Very Long Registered Company Name LLC",
             "KXYZ", "KABC", "B38M", 9000)] * 3, top_airline="Another Extremely Long Airline Name",
        top_airline_count=88)
    _ok(render_summary(LCD, s, setup_url="http://flighttracker.local"))


def test_eink_panels_keep_the_simple_card():
    for key in ("waveshare_7in3e", "waveshare_10in85g"):
        p = panels.get(key)
        _ok(render_summary(p, SAMPLE_SUMMARY, setup_url="http://x.local"), p)
