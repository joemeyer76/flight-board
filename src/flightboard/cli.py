"""Command line entry point.

    flightboard                 run the live loop
    flightboard --once          draw the plane overhead right now (if any) and exit
    flightboard --once --sample draw the built-in sample flight
    flightboard --list          print what's overhead now, no drawing
    flightboard --once --screen summary|offline|weather [--sample]   draw the other screens
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from . import config as config_mod
from . import display, panels
from .app import Board
from .enrich import Cache, Enricher
from .model import SAMPLE
from .picker import overhead
from . import wifi
from .render import render_flight, render_offline, render_setup, render_summary
from .sources import ApiSource, ReadsbSource
from .stats import SAMPLE_SUMMARY, Stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="flightboard")
    ap.add_argument("--config", type=Path, default=Path("config.toml"),
                    help="config file (falls back to config.example.toml)")
    ap.add_argument("--once", action="store_true", help="draw one card and exit")
    ap.add_argument("--sample", action="store_true", help="with --once: use the sample flight")
    ap.add_argument("--screen", choices=["flight", "summary", "offline", "setup", "weather", "sun", "clock", "skymap"], default="flight",
                    help="with --once: which screen to draw")
    ap.add_argument("--photo",type=Path,help="render a local photo on the LCD layout with --once")
    ap.add_argument("--list", action="store_true", help="print planes overhead and exit")
    ap.add_argument("--panel", choices=sorted(panels.PANELS), help="override display.panel")
    ap.add_argument("--out", type=Path, help="override display.png_path")
    ap.add_argument("--radius", type=float, help="override filter.radius_mi")
    ap.add_argument("--style", choices=["card", "led"], help="override display.style (LCD)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    cfg_path = args.config if args.config.exists() else Path("config.example.toml")
    cfg = config_mod.load(cfg_path)
    if args.panel:
        cfg = replace(cfg, display=replace(cfg.display, panel=args.panel))
    if args.out:
        cfg = replace(cfg, display=replace(cfg.display, png_path=args.out))
    if args.style:
        cfg = replace(cfg, display=replace(cfg.display, style=args.style))
    if args.radius:
        cfg = replace(cfg, filter=replace(cfg.filter, radius_mi=args.radius))

    panel = panels.get(cfg.display.panel)
    out = display.make(cfg.display, panel)

    if args.once and args.photo:
        from . import photos
        if not panel.full_color:
            ap.error("use --panel lcd_hdmi for photos")
        out.show(photos.frame(args.photo,(panel.width,panel.height),cfg.photos,datetime.now()))
        return 0
    # Isolate the cache and history when testing a newer schema alongside an older installation.
    if os.environ.get("FLIGHTBOARD_CACHE_DIR"):
        cfg=replace(cfg,source=replace(cfg.source,cache_path=Path(os.environ["FLIGHTBOARD_CACHE_DIR"])/"cache.sqlite"))
    stats_path = cfg.source.cache_path.parent / "stats.sqlite"
    if args.once and args.screen == "offline":
        out.show(render_offline(panel, datetime.now() - timedelta(minutes=42)))
        print(f"rendered offline card on {panel.name} -> {cfg.display.png_path}")
        return 0
    if args.once and args.screen == "setup":
        out.show(render_setup(panel, wifi.HOTSPOT_SSID, f"https://{wifi.HOTSPOT_IP}",
                              bluetooth=wifi.BERRYLAN_NAME))
        print(f"rendered Wi-Fi setup card on {panel.name} -> {cfg.display.png_path}")
        return 0
    if args.once and args.screen == "weather":
        from . import weather
        from .render import render_weather

        w = weather.SAMPLE if args.sample else \
            weather.Forecast(cfg.location.lat, cfg.location.lon).get()
        if w is None:
            print("couldn't get the forecast from weather.gov", file=sys.stderr)
            return 1
        out.show(render_weather(panel, w))
        print(f"rendered weather ({w.temp}° {w.text}) on {panel.name} -> {cfg.display.png_path}")
        return 0
    if args.once and args.screen in ("sun", "clock", "skymap"):
        from . import render as r

        loc = cfg.location
        if args.screen == "sun":
            img = r.render_sun_moon(panel, loc.lat, loc.lon)
        elif args.screen == "clock":
            img = r.render_clock(panel)
        else:
            try:
                src = (ReadsbSource(cfg.source.readsb_path) if cfg.source.kind == "readsb"
                       else ApiSource(cfg.location, 25))
                aircraft = src.fetch() or []
            except Exception as e:
                print(f"couldn't read aircraft: {e}", file=sys.stderr)
                aircraft = []
            img = r.render_skymap(panel, aircraft, loc.lat, loc.lon)
        out.show(img)
        print(f"rendered {args.screen} on {panel.name} -> {cfg.display.png_path}")
        return 0
    if args.once and args.screen == "summary":
        s = SAMPLE_SUMMARY if args.sample else Stats(stats_path).today(datetime.now())
        out.show(render_summary(panel, s, setup_url=f"https://{socket.gethostname()}.local"))
        print(f"rendered summary ({s.count} today) on {panel.name} -> {cfg.display.png_path}")
        return 0
    if args.once and args.sample:
        out.show(render_flight(panel, SAMPLE))
        print(f"rendered sample on {panel.name} -> {cfg.display.png_path}")
        return 0

    source = (ReadsbSource(cfg.source.readsb_path) if cfg.source.kind == "readsb"
              else ApiSource(cfg.location, cfg.filter.radius_mi))
    enricher = Enricher(Cache(cfg.source.cache_path))

    if args.list or args.once:
        cands = overhead(source.fetch(), cfg.location, cfg.filter)
        if args.list:
            if not cands:
                print(f"nothing within {cfg.filter.radius_mi} mi "
                      f"between {cfg.filter.min_altitude_ft}-{cfg.filter.max_altitude_ft} ft")
            for c in cands:
                f = enricher.flight(c)
                print(f"{c.distance_mi:5.1f} mi  {f.callsign or f.hex:<8}  "
                      f"{f.origin or '?':>4}→{f.destination or '?':<4}  "
                      f"{f.aircraft_type or '?':<5} {f.altitude_ft:>6} ft  {f.airline or ''}")
            return 0
        if not cands:
            print("nothing overhead right now (try --radius 25, or --sample)", file=sys.stderr)
            return 1
        f = enricher.flight(cands[0])
        out.show(render_flight(panel, f))
        print(f"rendered {f.callsign or f.hex} on {panel.name} -> {cfg.display.png_path}")
        return 0

    board = Board(cfg, source, enricher, out, Stats(stats_path))
    board.config_path = cfg_path
    board.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
