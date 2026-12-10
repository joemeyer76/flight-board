from flightboard import panels, render
from flightboard.model import SAMPLE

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
        for name in ("gear", "home"):
            x0, x1 = b[name]
            assert z[name][0] <= x0 / W and x1 / W <= z[name][2], (name, pad)
    assert z["gear"][2] <= z["home"][0]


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
    gear = [x for x in cols if z["gear"][0] * LCD.width <= x <= z["gear"][2] * LCD.width]
    home = [x for x in cols if x >= z["home"][0] * LCD.width]
    assert len(gear) > 30 and len(home) > 30   # each zone really contains its icon
    # and the old bug: no part of the gear may fall inside the home zone
    gx0, gx1 = render.header_buttons(LCD)["gear"]
    assert gx1 / LCD.width < z["home"][0]
