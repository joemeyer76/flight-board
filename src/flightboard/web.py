"""Paired Flight Board settings and local photo uploads."""

from __future__ import annotations

import argparse
import html
import json
import logging
import os
import re
import secrets
import socket
import ssl
import threading
import time
import tomllib
import urllib.parse
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import cloud, dashboard, pair, photos, settings, wifi
from .config import Filter

log = logging.getLogger(__name__)
ALTITUDE_LIMITS = range(5_000, 50_001, 5_000)

CONFIG = Path("config.toml")
BOARD_SERVICE = "flightboard"

STYLE = """
body{font:17px/1.4 -apple-system,system-ui,sans-serif;margin:0;background:#f4f4f0;color:#111}
header{background:#1f4fa8;color:#fff;padding:18px 20px;font-size:24px;font-weight:700}
main{max-width:560px;margin:0 auto;padding:12px 16px 40px}
label.check{display:flex;gap:8px;align-items:center;margin-top:14px}label.check input{width:auto}
input[type=color]{height:44px;padding:2px}
section{background:#fff;border-radius:12px;padding:16px 18px;margin:14px 0;
        box-shadow:0 1px 3px #0002}
h2{margin:0 0 10px;font-size:19px}
label{display:block;margin:10px 0 4px;font-weight:600;font-size:15px}
input,select{width:100%;box-sizing:border-box;font-size:17px;padding:10px;border:1px solid #bbb;
             border-radius:8px}
.row{display:flex;gap:10px}.row>div{flex:1}
button{margin-top:14px;width:100%;font-size:18px;padding:12px;border:0;border-radius:8px;
       background:#1f4fa8;color:#fff;font-weight:700}
.note{color:#555;font-size:14px;margin:6px 0 0}
.msg{background:#fff6c8;border-left:5px solid #e0b000;padding:12px 14px;border-radius:8px}
.err{background:#ffe1e1;border-color:#c22}
.seg{display:flex;gap:6px;margin-top:14px}
.seg button{margin:0;padding:8px 6px;font-size:15px;background:#e6ebf4;color:#1f4fa8}
.seg button.on{background:#1f4fa8;color:#fff}
.appearance-top{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px}
.text-size{border:0;margin:14px 0 8px;padding:0}
.text-size legend{font-size:15px;font-weight:600}
.text-size label{display:inline-flex;align-items:center;gap:5px;border:1px solid #bbb;
                 border-radius:8px;padding:6px 9px;margin:5px 4px 0 0}
.text-size label:has(:checked){background:#68442f;color:#fff;border-color:#68442f}
.text-size input{width:auto;margin:0;accent-color:#68442f}
#pv{display:block;width:100%;aspect-ratio:1024/600;margin-top:10px;border-radius:10px;
    border:1px solid #ccd;background:#e9ecf1}
"""


def _cfg() -> dict:
    try:
        return tomllib.loads(CONFIG.read_text())
    except (OSError, ValueError):
        return {}


def _appearance_section(ap: dict, e) -> str:
    from . import theme

    def opts(items, current, default=None):
        out = f'<option value="">{default}</option>' if default else ""
        return out + "".join(
            f'<option value="{k}"{" selected" if k == current else ""}>{e(v)}</option>'
            for k, v in items
        )

    themes = opts(((k, v[0]) for k, v in theme.THEMES.items()), ap.get("theme", "classic"))
    modes = opts(
        (("light", "Light"), ("dark", "Dark"), ("auto", "Auto: dark from sunset to sunrise")),
        ap.get("mode", "light"),
    )
    fonts = opts(theme.FONTS.items(), ap.get("font", ""), "Theme's font")
    planes = opts(theme.PLANES.items(), ap.get("planes", ""), "Theme's choice")
    size = ap.get("text_size", "standard")
    if size not in theme.TEXT_SIZES:
        size = "standard"
    sizes = "".join(f'<label><input type="radio" name="text_size" value="{key}"'
                    f'{" checked" if key == size else ""}>{key.capitalize()}</label>'
                    for key in theme.TEXT_SIZES)
    route = e(theme.ufo_route(ap.get("ufo_route")))
    look = theme.resolve({k: v for k, v in ap.items() if k in ("theme", "mode")})
    custom = any(theme.hex_rgb(ap.get(k)) for k in ("bg", "fg", "accent"))
    seg = "".join(
        f'<button type="button" data-scr="{k}"{" class=on" if k == "flight" else ""}>{v}</button>'
        for k, v in PREVIEW_SCREENS
    )
    # Each theme's own colors, so the color pickers can start from the theme being previewed.
    import json

    swatches = json.dumps(
        {
            k: {
                m: [theme.rgb_hex(lk.bg), theme.rgb_hex(lk.fg), theme.rgb_hex(lk.accent_top)]
                for m, lk in (("light", v[1]), ("dark", v[2]))
            }
            for k, v in theme.THEMES.items()
        }
    )

    def color(key, label, default):
        val = ap.get(key) if theme.hex_rgb(ap.get(key)) else theme.rgb_hex(default)
        return f'<div><label>{label}</label><input type="color" name="{key}" value="{e(val)}"></div>'

    return f"""<section><h2>appearance</h2>
<form method="post" action="/appearance">
<div class="appearance-top">
<div><label for="appearance-theme">theme</label><select id="appearance-theme" name="theme">{themes}</select></div>
<div><label for="appearance-font">font</label><select id="appearance-font" name="font">{fonts}</select></div>
<div><label for="appearance-mode">mode</label><select id="appearance-mode" name="mode">{modes}</select></div>
</div>
<fieldset class="text-size"><legend>text size</legend>{sizes}</fieldset>
<label for="ufo-route">UFO route label</label>
<input id="ufo-route" name="ufo_route" maxlength="{theme.UFO_ROUTE_LIMIT}" value="{route}">
<label>Plane pictures</label><select name="planes">{planes}</select>
<label class="check"><input type="checkbox" name="custom"{" checked" if custom else ""}>
Use my own colors</label>
<div class="row">{color("bg", "Background", look.bg)}{color("fg", "Text", look.fg)}
{color("accent", "Accent panel", look.accent_top)}</div>

<div class="seg">{seg}</div>
<img id="pv" alt="Preview of the board in this look">
<p class="note">Preview with sample data. It changes as you pick; nothing is saved
until you tap Save. Weather, Sun &amp; Moon and In the Air keep their own sky colors.</p>
<button>Save appearance</button></form>
<script>
(function () {{
  var f = document.querySelector('form[action="/appearance"]');
  var img = document.getElementById('pv'), scr = 'flight', t;
  var SW = {swatches};
  function swatch() {{   // pickers follow the theme until "Use my own colors" is ticked
    if (f.custom.checked) return;
    var m = f.mode.value === 'dark' ? 'dark' : 'light', c = (SW[f.theme.value] || {{}})[m];
    if (!c) return;
    f.bg.value = c[0]; f.fg.value = c[1]; f.accent.value = c[2];
  }}
  f.theme.addEventListener('change', swatch); f.mode.addEventListener('change', swatch);
  function go() {{
    clearTimeout(t);
    t = setTimeout(function () {{
      var p = new URLSearchParams(new FormData(f));
      p.set('screen', scr); p.set('t', Date.now());
      img.src = '/preview.jpg?' + p.toString();
    }}, 200);
  }}
  f.addEventListener('input', go); f.addEventListener('change', go);
  document.querySelectorAll('[data-scr]').forEach(function (b) {{
    b.addEventListener('click', function () {{
      scr = b.dataset.scr;
      document.querySelectorAll('[data-scr]').forEach(function (x) {{
        x.classList.toggle('on', x === b); }});
      go();
    }});
  }});
  go();
}})();
</script></section>"""


def appearance_from(form: dict) -> dict:
    """The [appearance] settings a submitted form asks for (bad values fall back)."""
    from . import theme

    ap = {"theme": form.get("theme") if form.get("theme") in theme.THEMES else "classic",
          "mode": form.get("mode") if form.get("mode") in theme.MODES else "light",
          "font": form.get("font") if form.get("font") in theme.FONTS else "",
          "planes": form.get("planes") if form.get("planes") in theme.PLANES else "",
          "text_size": form.get("text_size") if form.get("text_size") in theme.TEXT_SIZES else "standard",
          "ufo_route": theme.ufo_route(form.get("ufo_route"))}
    custom = form.get("custom") == "on"
    for key in ("bg", "fg", "accent"):
        ap[key] = (form.get(key) or "") if custom and theme.hex_rgb(form.get(key)) else ""
    return ap


PREVIEW_SCREENS = (("flight", "Flight"), ("ufo", "UFO"), ("markets", "Markets"), ("clock", "Clock"))
_preview_lock = threading.Lock()


def preview_jpeg(form: dict) -> bytes:
    """A real board screen drawn in the look the form describes (not saved), as JPEG."""
    from dataclasses import replace
    from datetime import datetime
    from io import BytesIO

    from . import markets, panels, render, theme
    from .model import Flight, SAMPLE

    c = _cfg()
    loc = c.get("location", {})
    key = c.get("display", {}).get("panel", "lcd_hdmi")
    panel = panels.get(key) if key in panels.PANELS else panels.get("lcd_hdmi")
    if not panel.full_color:  # themes only apply to the LCD
        panel = panels.get("lcd_hdmi")
    ap = appearance_from(form)
    if not ap["planes"]:
        ap["planes"] = None  # the theme's own plane style
    now = datetime.now()
    look = theme.resolve(ap, now, loc.get("lat"), loc.get("lon"))
    screen = form.get("screen") if form.get("screen") in dict(PREVIEW_SCREENS) else "flight"
    flight = replace(
        SAMPLE,
        callsign="SWA2211",
        airline="Southwest Airlines",
        origin="BWI",
        origin_city="Baltimore",
        aircraft_type="B38M",
        aircraft_name="Boeing 737 MAX 8",
    )
    with _preview_lock:  # LOOK is module-wide: one preview at a time
        saved = render.LOOK, render.HOME_BUTTON
        render.LOOK, render.HOME_BUTTON = look, True
        try:
            if screen == "markets":
                img = render.render_markets(panel, markets.SAMPLE, now=now)
            elif screen == "clock":
                img = render.render_clock(panel, now, "78° Partly Sunny")
            elif screen == "ufo":
                img = render.render_flight(panel, Flight(hex=SAMPLE.hex, altitude_ft=SAMPLE.altitude_ft,
                                           speed_kt=SAMPLE.speed_kt, distance_mi=SAMPLE.distance_mi,
                                           bearing_deg=SAMPLE.bearing_deg), now)
            else:
                img = render.render_flight(panel, flight, now)
        finally:
            render.LOOK, render.HOME_BUTTON = saved
    img = img.convert("RGB")
    img.thumbnail((720, 720))
    buf = BytesIO()
    img.save(buf, "JPEG", quality=86)
    return buf.getvalue()


SCREEN_NAMES = (
    ("summary", "In the Air"),
    ("weather", "Weather"),
    ("skymap", "Sky map"),
    ("sun", "Sun & Moon"),
    ("markets", "Markets"),
    ("clock", "Clock"),
)


def _screens_section(disp: dict, mk: dict, e) -> str:
    on = set(disp.get("screens", ["summary"]))
    order = list(dict.fromkeys(list(disp.get("screens", [])) + list(dict(SCREEN_NAMES))))
    boxes = "".join(
        f'<div class="sort"><label class="check"><input type="checkbox" name="screen_{k}"{" checked" if k in on else ""}>'
        f'{e(t)}</label><button type="button" aria-label="Move {e(t)} up">↑</button></div>'
        for k in order
        if k in dict(SCREEN_NAMES)
        for t in [dict(SCREEN_NAMES)[k]]
    )
    rot = disp.get("rotate", True)
    syms = " ".join(mk.get("symbols", []))
    return f"""<section><h2>Screens</h2>
<form method="post" action="/screens">
<p class="note">Shown when no plane is overhead. Swipe left or right on the screen to
move between them any time.</p>
{boxes}
<label for="radar-layout">Sky map layout (LCD)</label>
<select id="radar-layout" name="radar_layout">
<option value="full"{" selected" if disp.get("radar_layout") != "split" else ""}>Full-screen map</option>
<option value="split"{" selected" if disp.get("radar_layout") == "split" else ""}>Split view</option>
</select>
<p class="note">Enable Sky map above. In full-screen mode, tap a plane or its name to highlight it.
Tap it again for details. Tap the map to dismiss.</p>
<label class="check"><input type="checkbox" name="rotate"{" checked" if rot else ""}>
Rotate through them automatically</label>
<label>Seconds per screen</label>
<input name="rotate_s" inputmode="numeric" value="{e(str(disp.get("rotate_s", 30)))}">
<p class="note">With rotation off, the board stays on the screen you swiped to.</p>
<button>Save screens</button></form></section>

<section><h2>Markets</h2>
<form method="post" action="/markets">
<label>Stocks, funds and crypto</label>
<input name="symbols" value="{e(syms)}" placeholder="AAPL VOO TSLA BTC ETH" autocapitalize="characters">
<p class="note">Up to 8 symbols, separated by spaces or commas. Crypto by its ticker
(BTC, ETH, SOL). Prices from Yahoo Finance, for display only. Turn on the Markets screen
above to see them.</p>
<button>Save symbols</button></form></section>"""


def page(msg: str | None = None, error: bool = False) -> str:
    c = _cfg()
    loc, flt, qh = c.get("location", {}), c.get("filter", {}), c.get("quiet_hours", {})
    limit = int(flt.get("max_altitude_ft", Filter().max_altitude_ft))
    altitude_options = "".join(
        f'<option value="{feet}"{" selected" if feet == limit else ""}>{feet:,} ft</option>'
        for feet in ALTITUDE_LIMITS
    )
    # Preserve a manually configured ceiling when saving unrelated settings.
    if limit not in ALTITUDE_LIMITS:
        altitude_options += f'<option selected disabled>{limit:,} ft (custom)</option>'
    e = html.escape
    appearance = _appearance_section(c.get("appearance", {}), e)
    lcd = c.get("display", {}).get("panel", "lcd_hdmi") == "lcd_hdmi"
    disp = c.get("display", {})
    album = dashboard.album(c.get("photos", {})) if lcd else ""
    if not lcd:
        appearance = ""
    screens = _screens_section(c.get("display", {}), c.get("markets", {}), e)
    place = loc.get("label") or f"{loc.get('lat', '?')}, {loc.get('lon', '?')}"
    try:
        ssid = wifi.current_ssid()
    except (OSError, RuntimeError):
        ssid = None
    in_hotspot = wifi.hotspot_active()
    nets = wifi.saved_networks() if in_hotspot else []
    if not in_hotspot:
        try:
            nets = wifi.scan(rescan=False)
        except Exception:
            nets = []
    options = "".join(
        f'<option value="{e(n["ssid"])}">{e(n["ssid"])}{" 🔒" if n["secure"] else ""}</option>'
        for n in nets
    )
    wifi_now = (
        "Not connected (setup network is on)"
        if in_hotspot
        else f"Connected to <b>{e(ssid)}</b>"
        if ssid
        else "Connected by cable"
    )
    banner = f'<p class="msg{" err" if error else ""}">{e(msg)}</p>' if msg else ""
    offline_note = (
        '<p class="note"><b>Connect Wi-Fi first:</b> looking up an address '
        "needs the internet. Coordinates work without it.</p>"
        if in_hotspot
        else ""
    )
    location = f"""<section><h2>Where is the board?</h2>
<p class="note">Now: {e(str(place))}</p>{offline_note}
<form method="post" action="/location">
<label>Address or ZIP code</label>
<input name="address" placeholder="123 Main St, Tampa FL" autocomplete="street-address">
<p class="note">Or enter exact coordinates instead:</p>
<div class="row"><div><label>Latitude</label><input name="lat" inputmode="decimal"></div>
<div><label>Longitude</label><input name="lon" inputmode="decimal"></div></div>
<button>Save location</button></form></section>"""
    wifi_section = f"""<section><h2>Wi-Fi</h2><p class="note">{wifi_now}</p>
<form method="post" action="/wifi">
<label>Network</label><select name="ssid">{options}</select>
<label>Password</label><input name="password" type="password" autocomplete="off">
<button>Connect</button>
<p class="note">If the board can't connect, it turns its setup network
"{wifi.HOTSPOT_SSID}" back on in a minute or two.</p></form></section>"""
    wifi_first = (
        f"""<section><h2>Step 1: connect to your Wi-Fi</h2><p class="note">The board needs your home Wi-Fi first. Once it's connected, come back to this page at https://flighttracker.local for everything else.</p><p class="note">{wifi_now}</p>
<form method="post" action="/wifi">
<label>Network</label><select name="ssid">{options}</select>
<label>Password</label><input name="password" type="password" autocomplete="off">
<button>Connect</button>
<p class="note">If the board can't connect, it turns its setup network
"{wifi.HOTSPOT_SSID}" back on in a minute or two.</p></form></section>"""
        if in_hotspot
        else ""
    )
    wifi_last = "" if in_hotspot else wifi_section
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>flight board setup</title><style>{STYLE}{dashboard.STYLE}</style></head><body>
<header><small>BOARD SETTINGS</small><span>✈</span> Flight Board</header><nav aria-label="Settings"></nav><main>{banner}
{wifi_first}{location}

<section><h2>What counts as overhead</h2>
<form method="post" action="/options">
<label>Radius (miles)</label>
<input name="radius" inputmode="decimal" value="{e(str(flt.get("radius_mi", 5.0)))}">
<label for="max-altitude">Maximum altitude</label>
<select id="max-altitude" name="max_altitude_ft">{altitude_options}</select>
<p class="note">Lower the limit for nearby arrivals and departures. Raise it to include cruising flights.</p>
<div class="row"><div><label>Quiet from</label>
<input name="quiet_start" type="time" value="{e(str(qh.get("start", "23:00")))}"></div>
<div><label>Until</label>
<input name="quiet_end" type="time" value="{e(str(qh.get("end", "06:00")))}"></div></div>
<p class="note">Quiet hours pause flights and photos. The night clock runs if enabled.</p>
<label class="check"><input type="checkbox" name="night"{" checked" if disp.get("quiet_screen") == "clock" else ""}>Night clock</label>
<label class="check"><input type="checkbox" name="hour24"{" checked" if disp.get("hour24") else ""}>24-hour clock</label>
<label class="check"><input type="checkbox" name="metric"{" checked" if disp.get("metric") else ""}>Metric flight readings</label>
<label>LCD brightness (%)</label><input name="brightness" type="number" min="20" max="100" value="{int(disp.get("brightness", 100))}">
<button>Save</button></form></section>

{album}
{appearance}
{screens}

{wifi_last}
{dashboard.system(c)}
</main><script>{dashboard.SCRIPT}</script></body></html>"""


SESSION_LOCK = threading.Lock()
sessions = {}
attempts = []
uploads = threading.BoundedSemaphore(1)


class Handler(BaseHTTPRequestHandler):
    timeout = 35

    def _send(self, body, code=200, mime="text/html; charset=utf-8", cookie=None):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        if cookie:
            self.send_header(
                "Set-Cookie",
                "board="
                + cookie
                + "; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800"
                + ("; Secure" if isinstance(self.connection, ssl.SSLSocket) else ""),
            )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _paired(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
            with SESSION_LOCK:
                return "board" in cookie and sessions.get(cookie["board"].value, 0) > time.monotonic()
        except CookieError:
            return False

    def _login(self, msg=""):
        return self._send(f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
        <title>Pair Flight Board</title><style>{STYLE}{dashboard.STYLE}</style>
        <header><span>✈</span> Flight Board</header><main><section id="pair"><h2>Pair this phone</h2>
        <p class="note">Connect to the same Wi-Fi as the tracker. Only pair a device you trust. It can view photos and change settings for eight hours.</p>
        <p>{msg or "Request a code on the board, then enter it here."}</p>
        <form method="post" action="/pair"><label for="pin">Board code</label>
        <input id="pin" name="pin" autocomplete="one-time-code" inputmode="numeric" pattern="[0-9]{{6}}" required maxlength="6">
        <button class="save">Pair phone</button></form>
        <form method="post" action="/request"><button>Show code on board</button></form></section></main>""")

    def setup(self):
        super().setup()
        self.connection.settimeout(self.timeout)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if not self._paired():
            if url.path in ("/preview.jpg", "/library", "/connections") or url.path.startswith(
                "/album/"
            ):
                return self._send("Pair first", 401)
            return self._login()
        if url.path=="/device.png" and cloud.state["code"]:
            import io
            import qrcode
            buf=io.BytesIO()
            qrcode.make(cloud.state["verification"]).save(buf,format="PNG")
            return self._send(buf.getvalue(),200,"image/png")
        if url.path == "/library":
            return self._send(
                json.dumps({"items": [p.name for p in photos.files()]}), 200, "application/json"
            )
        if url.path == "/connections":
            return self._send(
                json.dumps(
                    cloud.connections()
                ),
                200,
                "application/json",
            )
        if url.path.startswith("/album/"):
            name = url.path[7:]
            if re.fullmatch("[a-z0-9-]+[.]jpg", name):
                try:
                    return self._send(photos.read_photo(photos.library() / name), 200, "image/jpeg")
                except OSError:
                    pass
            return self._send("", 404)
        if url.path == "/preview.jpg":
            try:
                form = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                return self._send(preview_jpeg(form), 200, "image/jpeg")
            except Exception:
                return self._send("", 500)
        return self._send(page())

    def do_POST(self):
        scheme = "https" if isinstance(self.connection, ssl.SSLSocket) else "http"
        if self.headers.get("Origin") != scheme + "://" + self.headers.get("Host", ""):
            return self._send("Open the setup page on this board.", 403)
        is_login = self.path in ("/request", "/pair")
        if not is_login and (not self._paired() or self.headers.get("X-Board") != "1"):
            return self._send("Pair your phone.", 401)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if self.headers.get("Transfer-Encoding") or not 0 <= n <= (
                photos.MAX_FILE if self.path in ("/upload", "/instagram/upload") else (131072 if self.path == "/instagram/import" else 10000)
            ):
                return self._send("File too large.", 413)
            if self.path == "/instagram/import":
                from . import igmedia

                if os.getenv("FLIGHTBOARD_INSTAGRAM") != "1":
                    return self._send("Instagram unavailable.", 403)
                urls = json.loads(self.rfile.read(n))
                if not isinstance(urls, list) or not 1 <= len(urls) <= 20 or not all(
                    isinstance(url, str) and len(url) <= 6000 for url in urls
                ):
                    raise ValueError("Invalid photo selection.")
                with cloud.lock:
                    if cloud.state.get("instagramBusy"):
                        raise ValueError("Import in progress.")
                    cloud.state["instagramBusy"] = True
                try:
                    count, failed = igmedia.import_images(
                        {"data": [{"media_type": "IMAGE", "media_url": url} for url in urls]}
                    )
                    return self._send(f"{count} photos imported. {failed} failed.")
                finally:
                    with cloud.lock:
                        cloud.state["instagramBusy"] = False
            if self.path in ("/upload", "/instagram/upload"):
                if not uploads.acquire(False):
                    return self._send("Upload busy. Try again.", 429)
                try:
                    data = self.rfile.read(n)
                    if len(data) != n:
                        raise ValueError("Incomplete upload")
                    photos.store(data, "instagram" if self.path == "/instagram/upload" else "local")
                    return self._send("Added")
                finally:
                    uploads.release()
            form = {
                k: v[0] if k == "password" else v[0].strip()
                for k, v in urllib.parse.parse_qs(self.rfile.read(n).decode()).items()
            }
            if is_login:
                with SESSION_LOCK:
                    now = time.monotonic()
                    attempts[:] = [t for t in attempts if now - t < 120]
                    if len(attempts) >= 8:
                        return self._login("Wait two minutes before trying again.")
                    if self.path == "/request":
                        pair.challenge(True)
                        return self._login("Enter the six digits shown on the board.")
                    pin = pair.challenge()
                    if not pin or not secrets.compare_digest(pin, form.get("pin", "")):
                        attempts.append(now)
                        return self._login("Code missing, expired or incorrect.")
                    pair.clear()
                    key = secrets.token_urlsafe(32)
                    for sid in list(sessions):
                        if sessions[sid] <= now:
                            del sessions[sid]
                    sessions[key] = now + 28800
                return self._send(
                    '<meta http-equiv="refresh" content="0;url=/">Paired. <a href="/">Continue</a>',
                    cookie=key,
                )
            if self.path=="/logout":
                cookie=SimpleCookie(self.headers["Cookie"])
                with SESSION_LOCK:
                    sessions.pop(cookie["board"].value,None)
                return self._send("Unpaired")
            if self.path == "/erase":
                if form["name"] == "all":
                    if any(cloud.state.get(k + "Busy") for k in ("google", "flickr", "instagram")):
                        raise ValueError("Wait for photo imports to finish.")
                    cloud.disconnect()
                    cloud.clear_import("google")
                    cloud.clear_import("flickr")
                    cloud.clear_import("instagram")
                photos.erase(form["name"])
                return self._send("Removed")
            if self.path == "/drive-settings":
                cloud.update_drive(form)
                return self._send("Saved. Sync requested.")
            if self.path == "/flickr":
                cloud.flickr(form.get("user",""),form.get("tag",""))
                return self._send("Import started.")
            if self.path == "/clear-import":
                cloud.clear_import(form.get("provider"))
                return self._send("Removed local copies.")
            if self.path == "/connect":
                cloud.authorize()
                return self._send("Connecting")
            if self.path == "/disconnect":
                cloud.disconnect()
                return self._send("Disconnected")
            if self.path == "/google":
                if not cloud.GOOGLE_ID or not cloud.google_allowed(
                    self.headers.get("Origin"), self.client_address[0]
                ):
                    return self._send("Open the registered Flight Board address to use Google Photos.", 403)
                cloud.google(form["token"])
                return self._send("Starting selection")
            return self._send(self._handle(self.path, form), 200, "text/plain")
        except ValueError as e:
            return self._send(str(e), 400, "text/plain")
        except Exception as e:
            log.error("Setup failed (%s)", type(e).__name__)
            return self._send("Unable to complete this change.", 500, "text/plain")

    def _handle(self, path: str, form: dict[str, str]) -> str:
        if path == "/location":
            if form.get("lat") and form.get("lon"):
                lat, lon = float(form["lat"]), float(form["lon"])
                label = f"{lat:.4f}, {lon:.4f}"
            elif form.get("address"):
                try:
                    hit = settings.geocode(form["address"])
                except OSError:  # no internet (e.g. on the setup network) or lookup down
                    raise ValueError(
                        "Looking up an address needs the internet. Connect the "
                        "board to your Wi-Fi first, or enter coordinates."
                    ) from None
                if not hit:
                    raise ValueError(
                        "Couldn't find that address. Try adding the city and "
                        "state, or just the ZIP code."
                    )
                lat, lon, label = hit
            else:
                raise ValueError("Enter an address, a ZIP code, or coordinates.")
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("Those coordinates are out of range.")
            settings.update(
                CONFIG, {"location": {"lat": round(lat, 5), "lon": round(lon, 5), "label": label[:120]}}
            )
            return f"Saved. The board is now watching the sky over {label}."
        if path == "/photos":
            opts = {}
            for key, allowed in (
                ("mode", ("board", "flights", "only")),
                ("fit", ("fit", "fill")),
                ("overlay", ("clock", "weather", "none")),
            ):
                if form.get(key) not in allowed:
                    raise ValueError("Choose a valid photo setting.")
                opts[key] = form[key]
            seconds = int(form.get("seconds", "0"))
            if not 5 <= seconds <= 3600:
                raise ValueError("Pick 5 to 3600 seconds.")
            opts.update(seconds=seconds, fade="fade" in form, shuffle="shuffle" in form)
            settings.update(CONFIG, {"photos": opts})
            return "Saved. An empty album shows the flight summary."
        if path == "/options":
            radius = float(form.get("radius") or 5)
            if not 0.5 <= radius <= 50:
                raise ValueError("Pick a radius between 0.5 and 50 miles.")
            changes: dict[str, dict[str, object]] = {"filter": {"radius_mi": radius}}
            if "max_altitude_ft" in form:
                raw = form["max_altitude_ft"]
                if raw not in {str(feet) for feet in ALTITUDE_LIMITS}:
                    raise ValueError("Choose an altitude from 5,000 to 50,000 ft in 5,000 ft steps.")
                changes["filter"]["max_altitude_ft"] = int(raw)
            qs, qe = form.get("quiet_start"), form.get("quiet_end")
            if qs and qe:
                from .config import _parse_time

                _parse_time(qs)
                _parse_time(qe)
                changes["quiet_hours"] = {"start": qs[:5], "end": qe[:5]}
            brightness = int(form.get("brightness", 100))
            if not 20 <= brightness <= 100:
                raise ValueError("Brightness must be between 20 and 100.")
            changes["display"] = dict(
                quiet_screen="clock" if "night" in form else "",
                metric="metric" in form,
                hour24="hour24" in form,
                brightness=brightness,
            )
            settings.update(CONFIG, changes)
            return "Saved."
        if path == "/screens":
            names = [
                key[7:]
                for key, v in form.items()
                if key.startswith("screen_") and key[7:] in dict(SCREEN_NAMES) and v == "on"
            ] or ["summary"]
            try:
                secs = int(float(form.get("rotate_s") or 30))
            except ValueError:
                raise ValueError("Seconds per screen should be a number.")
            if not 5 <= secs <= 3600:
                raise ValueError("Pick between 5 and 3600 seconds per screen.")
            display = {"screens": names, "rotate": form.get("rotate") == "on", "rotate_s": secs}
            if "radar_layout" in form:
                if form["radar_layout"] not in ("split", "full"):
                    raise ValueError("Choose a sky map layout.")
                display["radar_layout"] = form["radar_layout"]
            settings.update(CONFIG, {"display": display})
            return "Saved."
        if path == "/markets":
            from . import markets

            syms = markets.clean(form.get("symbols") or "")
            bad, names = [], []
            for sym in syms:
                try:
                    names.append(f"{sym} ({markets.fetch(sym, timeout=8).name})")
                except Exception:
                    bad.append(sym)
            if bad:
                raise ValueError(
                    f"Couldn't find {', '.join(bad)}. Check the spelling; nothing was saved."
                )
            settings.update(CONFIG, {"markets": {"symbols": syms}})
            return "Saved: " + (", ".join(names) if names else "no symbols") + "."
        if path == "/appearance":
            ap = appearance_from(form)
            settings.update(CONFIG, {"appearance": ap})
            return "Saved. The board is redrawing in the new look."
        if path == "/wifi":
            ssid = form.get("ssid")
            if not ssid:
                raise ValueError("Pick a network.")
            ok, detail = wifi.request_join(ssid, form.get("password") or None)
            if not ok:
                raise ValueError(f"Couldn't join {ssid}. Check the password and try again.")
            return (
                f"{detail}. If you were on the setup network, rejoin your home Wi-Fi and "
                f"open https://{socket.gethostname()}.local"
            )
        raise ValueError("Unknown action.")

    def log_message(self, fmt, *args):
        log.info("%s %s", self.address_string(), fmt % args)


def main(argv: list[str] | None = None) -> int:
    global CONFIG
    ap = argparse.ArgumentParser(prog="flightboard-setup")
    ap.add_argument("--config", type=Path, default=CONFIG)
    ap.add_argument("--port", type=int, default=8443)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--cert")
    ap.add_argument("--key")
    ap.add_argument("--localhost-port", type=int, help="Extra loopback HTTP port for an SSH tunnel")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    CONFIG = args.config
    log.info("setup page on port %d, config %s", args.port, CONFIG)
    if os.geteuid() == 0:
        ap.error("Run as the display user, not root. See docs/FRAME.md")
    if args.bind != "127.0.0.1" and not (args.cert and args.key):
        ap.error("LAN setup requires --cert and --key")
    if args.localhost_port is not None and not (args.cert and args.key):
        ap.error("--localhost-port requires a TLS primary listener")
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    if args.cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(args.cert, args.key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
    if args.localhost_port is not None:
        local = ThreadingHTTPServer(("127.0.0.1", args.localhost_port), Handler)
        threading.Thread(target=local.serve_forever, daemon=True).start()
    if cloud.CLIENT:
        threading.Thread(target=cloud.background, daemon=True).start()
    if os.environ.get("FLIGHTBOARD_IMPORT"):
        threading.Thread(target=cloud.watch_folder, daemon=True).start()
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
