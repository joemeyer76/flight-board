import json
from dataclasses import replace

from PIL import Image, ImageChops, ImageDraw

from flightboard import panels, planeart, render, ufo
from flightboard.model import Flight, SAMPLE
from flightboard.render import render_flight, render_summary
from flightboard.stats import Seen, Summary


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
    for p in sorted(planeart.PACK.rglob("*.png")):
        with Image.open(p) as source:
            raw = source.convert("RGBA")
        path = p.relative_to(planeart.PACK).as_posix()
        labeled = planeart.image(path, 2000, 2000, hide_label=False)
        assert labeled is not None and labeled.tobytes() == raw.tobytes(), p.name
        pic = planeart.image(path, 2000, 2000, hide_label=True)
        assert pic is not None, p.name
        assert raw.height - pic.height >= 15, p.name     # at least the bar's height is gone
        assert pic.width >= raw.width * 0.8, p.name      # the plane itself is intact


def test_cards_hide_the_art_label_only_when_they_name_the_model(monkeypatch):
    flags = []
    load_image = planeart.image

    def capture(path, max_w, max_h, *, hide_label, max_scale=1.0):
        flags.append((hide_label, max_scale > 1.0))
        return load_image(path, max_w, max_h, hide_label=hide_label, max_scale=max_scale)

    monkeypatch.setattr(planeart, "image", capture)
    panel = panels.get("lcd_hdmi")
    jetblue = replace(SAMPLE, callsign="JBU123", aircraft_type="A21N", aircraft_name="Airbus A321neo")
    render_flight(panel, jetblue)
    render_flight(panel, replace(jetblue, aircraft_name=None))
    render_summary(panel, Summary(1, [Seen(0, "JBU123", None, "BOS", "TPA", "A21N", None)]))
    render_summary(panel, Summary(1, [Seen(0, "SWR123", None, "ZRH", "JFK", "A343", None)]))

    # Full-size cards can recover a missing model name from the pack. The summary
    # still needs its embedded label if all it has is the code.
    assert flags == [(True, True), (True, True), (True, False), (False, False)]


def test_model_title_follows_the_fin_and_reappears_on_the_other_side(monkeypatch):
    from flightboard import theme

    monkeypatch.setattr(render, "LOOK", theme.resolve(
        {"theme": "copperworks", "font": "poppins", "text_size": "compact", "mode": "dark"}))
    for fin in (425, 445):
        canvas = Image.new("RGB", (1024, 600))
        plane = Image.new("RGBA", (574, 246))
        ImageDraw.Draw(plane).rectangle((fin, 0, fin + 34, 90), fill="red")
        render._model_art(ImageDraw.Draw(canvas), plane, (17, 141, 591, 387),
                          (30, 591), "Boeing 737 MAX 8")
        left = 17 + fin
        # Only the aircraft has zero green. The label should touch the near
        # edge, disappear behind the fin and resume with the 8 just beyond it.
        ink = canvas.getchannel("G")
        assert ink.crop((left - 4, 141, left, 190)).getbbox()
        assert not ink.crop((left, 141, left + 35, 190)).getbbox()
        assert ink.crop((left + 35, 141, left + 80, 190)).getbbox()
        assert ink.getbbox()[2] <= 591


def test_rotor_overlaps_lower_part_of_title_without_modifying_cached_art(monkeypatch):
    from flightboard import theme

    monkeypatch.setattr(render, "LOOK", theme.resolve({"theme": "copperworks"}))
    canvas = Image.new("RGB", (1024, 600))
    plane = Image.new("RGBA", (570, 300))
    ImageDraw.Draw(plane).rectangle((0, 0, 569, 45), fill="red")
    render._model_art(ImageDraw.Draw(canvas), plane, (17, 114, 591, 415),
                      (30, 591), "Robinson R44")
    # The red rotor crosses the text baseline but leaves most lettering visible.
    title = canvas.getchannel("G").getbbox()
    rotor = canvas.crop((300, 0, 301, 415)).getbbox()
    assert 106 < title[1] < rotor[1] < title[3] <= 170
    assert rotor[1] - title[1] > (title[3] - title[1]) / 2
    assert plane.size == (570, 300)


def test_flight_card_renders_with_pack_art():
    panel = panels.get("lcd_hdmi")
    for f in (replace(SAMPLE, callsign="DAL55", aircraft_type="A21N"),
              replace(SAMPLE, callsign="DAL55", aircraft_type="A21N", registration="N589DT"),
              replace(SAMPLE, callsign="N172SP", aircraft_type="C172", origin=None,
                      destination=None)):
        assert render_flight(panel, f).size == (panel.width, panel.height)


def test_lcd_fallback_lights_keep_the_underlying_card_fixed(monkeypatch):
    panel = panels.get("lcd_hdmi")
    assert ufo.LIGHTS not in render_flight(panel, SAMPLE).info
    monkeypatch.setattr(planeart, "pick", lambda *args: "missing.png" if args[0] else None)
    unknown = Flight(hex="abc123")
    summary = Summary(1, [Seen(1, "SAMPLE", None, None, None, None, 8400)])
    for frame in (render_flight(panel, unknown), render_flight(panel, SAMPLE), render_summary(panel, summary)):
        lights = frame.info[ufo.LIGHTS]
        animation = ufo.Animation(frame, lights, ufo.FRAME_S)
        first = frame.copy()
        animation.advance(ufo.FRAME_S)
        change = ImageChops.difference(first, frame).getbbox()
        assert change is not None
        assert lights.box[0] <= change[0] < change[2] <= lights.box[2]
        assert lights.box[1] <= change[1] < change[3] <= lights.box[3]
        outer_lamps = frame.crop(lights.box).tobytes()
        animation.advance(animation.due)
        assert frame.crop(lights.box).tobytes() != outer_lamps
        for _ in range(len(lights.frames) - 2):
            animation.advance(animation.due)
        assert frame.tobytes() == first.tobytes()


def test_ufo_exhaust_moves_above_the_right_pipe():
    with Image.open(ufo.ART) as art:
        base = art.convert("RGBA")
    frames = ufo.phases(base)
    lift = ufo.EXHAUST_HEADROOM
    exhaust = (338, 12 + lift, 381, 46 + lift)
    cockpit = (160, 13, 252, 46)
    shifted_cockpit = (160, 13 + lift, 252, 46 + lift)
    alpha = [frame.crop(exhaust).getchannel("A").tobytes() for frame in frames]
    assert len(set(alpha)) > 10
    edge = (base.width - 1, 0, base.width, 52 + lift)
    assert all(frame.crop(edge).getchannel("A").getextrema()[1] > 50 for frame in frames)
    for index in range(0, len(frames), 5):
        smoke = ufo._exhaust(base.size, index).getchannel("A").point(lambda alpha: 255 if alpha > 45 else 0)
        near = smoke.crop((349, 0, 350, smoke.height)).getbbox()
        far = smoke.crop((425, 0, 426, smoke.height)).getbbox()
        assert near and far and (far[3] - far[1]) >= 1.6 * (near[3] - near[1])
        plume = frames[index].getchannel("A")
        assert all(plume.crop((x, 0, x + 1, 50 + lift)).getextrema()[1] > 45
                   for x in range(350, base.width))
    background = Image.new("RGBA", base.size, (0, 0, 0, 255))
    expected = Image.alpha_composite(background, base).crop(cockpit).tobytes()
    cockpit_bg = background.crop(cockpit)
    assert all(Image.alpha_composite(cockpit_bg, frame.crop(shifted_cockpit)).tobytes() == expected
               for frame in frames)


def test_ufo_scanner_flares_at_each_lamp():
    with Image.open(ufo.ART) as art:
        frames = ufo.phases(art.convert("RGBA"))
    assert len(frames) == ufo.FRAME_COUNT
    quarter = ufo.SCAN_FRAMES // 4
    between = frames[quarter // 2].getpixel((96, ufo._rim_y(96) + ufo.EXHAUST_HEADROOM))[0]
    for index, (left, _, right, _) in zip((quarter, 0, 3 * quarter), ufo.LAMPS):
        x = (left + right) // 2
        y = ufo._rim_y(x) + ufo.EXHAUST_HEADROOM
        red, green, blue, _ = frames[index].getpixel((x, y + 2))
        assert red > max(green, blue) * 2
        peak = frames[index].getpixel((x, y))[0]
        assert peak > between + 50
        assert peak > frames[(index + quarter // 2) % len(frames)].getpixel((x, y))[0] + 60


def test_unreadable_illustration_uses_ufo_in_all_lcd_styles(tmp_path, monkeypatch):
    (tmp_path / "bad.png").write_text("not a PNG")
    monkeypatch.setattr(planeart, "PACK", tmp_path)
    monkeypatch.setattr(planeart, "pick", lambda *args: "bad.png")
    monkeypatch.setattr(render, "LOOK", None)
    for style in ("color", "line", "blueprint"):
        monkeypatch.setattr(render, "PLANE_STYLE", style)
        frame = render_flight(panels.get("lcd_hdmi"), SAMPLE)
        assert ufo.LIGHTS in frame.info, style
    planeart.image.cache_clear()


def test_live_hint_stays_below_the_art(monkeypatch):
    from flightboard import theme

    panel = panels.get("lcd_hdmi")
    monkeypatch.setattr(render, "LOOK", theme.resolve({"theme": "copperworks", "font": "poppins",
                                                     "mode": "dark", "text_size": "large"}))
    for flight in (SAMPLE, Flight(hex="abc123")):
        live = render_flight(panel, flight, live_hint="live · swipe up for history")
        expanded = render_flight(panel, flight, live_hint="N123AB · ABC123")
        changed = ImageChops.difference(live, expanded).getbbox()
        assert changed is not None
        assert 418 <= changed[1] < changed[3] <= 451
        if ufo.LIGHTS in live.info:
            assert live.info[ufo.LIGHTS].box[3] <= changed[1]
