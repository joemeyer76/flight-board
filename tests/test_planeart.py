import json
from dataclasses import replace

from flightboard import panels, planeart
from flightboard.model import SAMPLE
from flightboard.render import render_flight


def test_pick_matches_pack_fixtures():
    # The pack ships its own expected answers; callsign prefix stands in for the airline.
    cases = json.loads((planeart.PACK / "lookup-fixtures.json").read_text())
    for c in cases:
        callsign = f"{c['painted_airline']}123" if c["painted_airline"] else None
        assert planeart.pick(c["type"], callsign, c["registration"]) == c["expected_path"], c


def test_every_mapped_file_exists():
    m = planeart._manifest()
    paths = (set(m["airline_by_type_and_brand"].values()) | set(m["type_default"].values())
             | {v["path"] for v in m["registration_overrides"].values()})
    assert paths and all((planeart.PACK / p).exists() for p in paths)


def test_regional_and_numeric_callsigns_get_plain_paint():
    assert planeart.pick("E75L", "SKW5123") == "neutral/E75L.png"   # SkyWest flies for several brands
    assert planeart.pick("C172", "N12345") == "civilian/C172.png"
    assert planeart.pick(None, "DAL1") is None


def test_image_only_scales_down():
    big = planeart.image("airlines/A21N-DAL.png", 2000, 2000)
    small = planeart.image("airlines/A21N-DAL.png", 200, 200)
    assert big.width <= 439 and small.width == 200


def test_label_bar_is_removed_from_every_picture():
    from PIL import Image

    for p in sorted(planeart.PACK.rglob("*.png")):
        raw = Image.open(p).convert("RGBA")
        pic = planeart.strip_label(raw)
        assert pic is not raw, p.name                     # a bar was found and erased
        assert raw.height - pic.height >= 15, p.name     # at least the bar's height is gone
        assert pic.width >= raw.width * 0.8, p.name      # the plane itself is intact


def test_flight_card_renders_with_pack_art():
    panel = panels.get("lcd_hdmi")
    for f in (replace(SAMPLE, callsign="DAL55", aircraft_type="A21N"),
              replace(SAMPLE, callsign="DAL55", aircraft_type="A21N", registration="N589DT"),
              replace(SAMPLE, callsign="N172SP", aircraft_type="C172", origin=None,
                      destination=None)):
        assert render_flight(panel, f).size == (panel.width, panel.height)
