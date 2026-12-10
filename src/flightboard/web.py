"""The setup page: http://<hostname>.local (or http://10.42.0.1 on the setup hotspot).

No login: it's only reachable on the home network or the board's own hotspot, and it can
change nothing but the board's location, radius, quiet hours and Wi-Fi. Saving restarts
the board so it picks the changes up.
"""

from __future__ import annotations

import argparse
import html
import logging
import socket
import subprocess
import tomllib
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import settings, wifi

log = logging.getLogger(__name__)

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
"""


def _cfg() -> dict:
    try:
        return tomllib.loads(CONFIG.read_text())
    except (OSError, ValueError):
        return {}


def _restart_board() -> None:
    subprocess.run(["systemctl", "restart", BOARD_SERVICE], check=False, timeout=30)


def _appearance_section(ap: dict, e) -> str:
    from . import theme

    def opts(items, current, default=None):
        out = f'<option value="">{default}</option>' if default else ""
        return out + "".join(f'<option value="{k}"{" selected" if k == current else ""}>{e(v)}</option>'
                             for k, v in items)

    themes = opts(((k, v[0]) for k, v in theme.THEMES.items()), ap.get("theme", "classic"))
    modes = opts((("light", "Light"), ("dark", "Dark"), ("auto", "Auto: dark from sunset to sunrise")),
                 ap.get("mode", "light"))
    fonts = opts(theme.FONTS.items(), ap.get("font", ""), "Theme's font")
    planes = opts(theme.PLANES.items(), ap.get("planes", ""), "Theme's choice")
    look = theme.resolve({k: v for k, v in ap.items() if k in ("theme", "mode")})
    custom = any(theme.hex_rgb(ap.get(k)) for k in ("bg", "fg", "accent"))

    def color(key, label, default):
        val = ap.get(key) if theme.hex_rgb(ap.get(key)) else theme.rgb_hex(default)
        return f'<div><label>{label}</label><input type="color" name="{key}" value="{e(val)}"></div>'

    return f"""<section><h2>Appearance</h2>
<form method="post" action="/appearance">
<label>Theme</label><select name="theme">{themes}</select>
<p class="note">Each theme is a matched set of colors, font and plane pictures.
Classic, Midnight and Sunset show planes in airline colors; Airport board and Drafting
table use line drawings.</p>
<label>Light or dark</label><select name="mode">{modes}</select>
<label>Font</label><select name="font">{fonts}</select>
<label>Plane pictures</label><select name="planes">{planes}</select>
<label class="check"><input type="checkbox" name="custom"{" checked" if custom else ""}>
Use my own colors</label>
<div class="row">{color("bg", "Background", look.bg)}{color("fg", "Text", look.fg)}
{color("accent", "Accent panel", look.accent_top)}</div>
<button>Save appearance</button></form></section>"""


SCREEN_NAMES = (("summary", "Today's planes"), ("weather", "Weather"), ("skymap", "Sky map"),
                ("sun", "Sun & Moon"), ("markets", "Markets"), ("clock", "Clock"))


def _screens_section(disp: dict, mk: dict, e) -> str:
    on = set(disp.get("screens", ["summary"]))
    boxes = "".join(
        f'<label class="check"><input type="checkbox" name="screen_{k}"{" checked" if k in on else ""}>'
        f'{e(t)}</label>' for k, t in SCREEN_NAMES)
    rot = disp.get("rotate", True)
    syms = " ".join(mk.get("symbols", []))
    return f"""<section><h2>Screens</h2>
<form method="post" action="/screens">
<p class="note">Shown when no plane is overhead. Swipe left or right on the screen to
move between them any time.</p>
{boxes}
<label class="check"><input type="checkbox" name="rotate"{" checked" if rot else ""}>
Rotate through them automatically</label>
<label>Seconds per screen</label>
<input name="rotate_s" inputmode="numeric" value="{e(str(disp.get('rotate_s', 30)))}">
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
    e = html.escape
    appearance = _appearance_section(c.get("appearance", {}), e)
    screens = _screens_section(c.get("display", {}), c.get("markets", {}), e)
    place = loc.get("label") or f"{loc.get('lat', '?')}, {loc.get('lon', '?')}"
    ssid = wifi.current_ssid()
    in_hotspot = wifi.hotspot_active()
    nets = wifi.saved_networks() if in_hotspot else []
    if not in_hotspot:
        try:
            nets = wifi.scan()
        except Exception:
            nets = []
    options = "".join(
        f'<option value="{e(n["ssid"])}">{e(n["ssid"])}{" 🔒" if n["secure"] else ""}</option>'
        for n in nets)
    wifi_now = ("Not connected (setup network is on)" if in_hotspot
                else f"Connected to <b>{e(ssid)}</b>" if ssid else "Connected by cable")
    banner = (f'<p class="msg{" err" if error else ""}">{e(msg)}</p>' if msg else "")
    offline_note = ('<p class="note"><b>Connect Wi-Fi first:</b> looking up an address '
                    'needs the internet. Coordinates work without it.</p>' if in_hotspot else "")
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
    wifi_first = f"""<section><h2>Step 1: connect to your Wi-Fi</h2><p class="note">The board needs your home Wi-Fi first. Once it's connected, come back to this page at http://flighttracker.local for everything else.</p><p class="note">{wifi_now}</p>
<form method="post" action="/wifi">
<label>Network</label><select name="ssid">{options}</select>
<label>Password</label><input name="password" type="password" autocomplete="off">
<button>Connect</button>
<p class="note">If the board can't connect, it turns its setup network
"{wifi.HOTSPOT_SSID}" back on in a minute or two.</p></form></section>""" if in_hotspot else ""
    wifi_last = "" if in_hotspot else wifi_section
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Flight board setup</title><style>{STYLE}</style></head><body>
<header>✈ Flight board setup</header><main>{banner}
{wifi_first}{location}

<section><h2>What counts as overhead</h2>
<form method="post" action="/options">
<label>Radius (miles)</label>
<input name="radius" inputmode="decimal" value="{e(str(flt.get('radius_mi', 5.0)))}">
<div class="row"><div><label>Quiet from</label>
<input name="quiet_start" type="time" value="{e(str(qh.get('start', '23:00')))}"></div>
<div><label>Until</label>
<input name="quiet_end" type="time" value="{e(str(qh.get('end', '06:00')))}"></div></div>
<p class="note">During quiet hours the screen stays still.</p>
<button>Save</button></form></section>

{screens}

{appearance}

{wifi_last}
</main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: str, code: int = 200) -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        # Any path → the page, so phones' captive-portal checks land here on the hotspot.
        self._send(page())

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        form = {k: v[0].strip() for k, v in
                urllib.parse.parse_qs(self.rfile.read(min(n, 10_000)).decode()).items()}
        try:
            msg = self._handle(self.path, form)
            self._send(page(msg))
        except ValueError as err:
            self._send(page(str(err), error=True))
        except Exception as err:  # keep the page up whatever happens
            log.exception("setup action failed")
            self._send(page(f"Something went wrong: {err}", error=True))

    def _handle(self, path: str, form: dict[str, str]) -> str:
        if path == "/location":
            if form.get("lat") and form.get("lon"):
                lat, lon = float(form["lat"]), float(form["lon"])
                label = f"{lat:.4f}, {lon:.4f}"
            elif form.get("address"):
                try:
                    hit = settings.geocode(form["address"])
                except OSError:   # no internet (e.g. on the setup network) or lookup down
                    raise ValueError("Looking up an address needs the internet. Connect the "
                                     "board to your Wi-Fi first, or enter coordinates.") from None
                if not hit:
                    raise ValueError("Couldn't find that address. Try adding the city and "
                                     "state, or just the ZIP code.")
                lat, lon, label = hit
            else:
                raise ValueError("Enter an address, a ZIP code, or coordinates.")
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("Those coordinates are out of range.")
            settings.update(CONFIG, {"location": {"lat": round(lat, 5), "lon": round(lon, 5),
                                                  "label": label[:120]}})
            _restart_board()
            return f"Saved. The board is now watching the sky over {label}."
        if path == "/options":
            radius = float(form.get("radius") or 5)
            if not 0.5 <= radius <= 50:
                raise ValueError("Pick a radius between 0.5 and 50 miles.")
            changes: dict[str, dict[str, object]] = {"filter": {"radius_mi": radius}}
            qs, qe = form.get("quiet_start"), form.get("quiet_end")
            if qs and qe:
                changes["quiet_hours"] = {"start": qs[:5], "end": qe[:5]}
            settings.update(CONFIG, changes)
            _restart_board()
            return "Saved."
        if path == "/screens":
            names = [k for k, _ in SCREEN_NAMES if form.get(f"screen_{k}") == "on"] or ["summary"]
            try:
                secs = int(float(form.get("rotate_s") or 30))
            except ValueError:
                raise ValueError("Seconds per screen should be a number.")
            if not 5 <= secs <= 3600:
                raise ValueError("Pick between 5 and 3600 seconds per screen.")
            settings.update(CONFIG, {"display": {"screens": names, "rotate": form.get("rotate") == "on",
                                                 "rotate_s": secs}})
            _restart_board()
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
                raise ValueError(f"Couldn't find {', '.join(bad)}. Check the spelling; "
                                 f"nothing was saved.")
            settings.update(CONFIG, {"markets": {"symbols": syms}})
            _restart_board()
            return "Saved: " + (", ".join(names) if names else "no symbols") + "."
        if path == "/appearance":
            from . import theme

            ap = {"theme": form.get("theme") if form.get("theme") in theme.THEMES else "classic",
                  "mode": form.get("mode") if form.get("mode") in theme.MODES else "light",
                  "font": form.get("font") if form.get("font") in theme.FONTS else "",
                  "planes": form.get("planes") if form.get("planes") in theme.PLANES else ""}
            custom = form.get("custom") == "on"
            for key in ("bg", "fg", "accent"):
                ap[key] = (form.get(key) or "") if custom and theme.hex_rgb(form.get(key)) else ""
            settings.update(CONFIG, {"appearance": ap})
            _restart_board()
            return "Saved. The board is redrawing in the new look."
        if path == "/wifi":
            ssid = form.get("ssid")
            if not ssid:
                raise ValueError("Pick a network.")
            ok, detail = wifi.connect(ssid, form.get("password") or None)
            if not ok:
                raise ValueError(f"Couldn't join {ssid}. Check the password and try again.")
            return (f"{detail}. If you were on the setup network, rejoin your home Wi-Fi and "
                    f"open http://{socket.gethostname()}.local")
        raise ValueError("Unknown action.")

    def log_message(self, fmt, *args):
        log.info("%s %s", self.address_string(), fmt % args)


def main(argv: list[str] | None = None) -> int:
    global CONFIG
    ap = argparse.ArgumentParser(prog="flightboard-setup")
    ap.add_argument("--config", type=Path, default=CONFIG)
    ap.add_argument("--port", type=int, default=80)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    CONFIG = args.config
    log.info("setup page on port %d, config %s", args.port, CONFIG)
    ThreadingHTTPServer(("", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
