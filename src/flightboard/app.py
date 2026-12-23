"""The main loop: poll → log what's overhead → pick a screen → (maybe) redraw.

Screens, in priority order:
  offline  the data source has failed for `offline_after_s`
  flight   a plane is overhead (nearest, with hysteresis)
  idle     the sky has been empty for `empty_after_s`: the screens in display.screens
           (summary, weather, skymap, sun, clock), rotating every `rotate_s`

On a touch LCD a swipe moves through the screens (plus the plane, if there is one)
and holds that choice for MANUAL_S before the board goes back to choosing itself.

E-ink refreshes are slow and flash, so a redraw happens only when the screen's content
changes, never more than once per `min_refresh_s`, and the summary at most once per
`summary_refresh_s`. In quiet hours the board makes one last redraw to the summary
(if something else is up) and then stays still until morning.
"""

from __future__ import annotations

import logging
import os
import socket
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from queue import Empty
from typing import Callable

from . import pair, photos, ufo, wifi, wifi_menu, workers
from .config import Config
from .display import Display
from .enrich import Enricher
from .model import Flight
from .picker import Picker, overhead
from .render import render_flight, render_offline, render_setup, render_summary
from .sources import Source
from .stats import Stats, Summary

log = logging.getLogger(__name__)

MANUAL_S = 90  # after a swipe, keep the chosen screen this long
FRAME_S = 0.05  # sky map animation: about 20 frames a second

Shown = Flight | Summary | str  # str: "offline" or "setup"


MENU_TIMEOUT_S = 60  # the Quick settings menu closes itself after a minute idle


class Board:
    def __init__(
        self,
        cfg: Config,
        source: Source,
        enricher: Enricher,
        display: Display,
        stats: Stats,
        clock: Callable[[], float] = time.time,
    ):
        self.running = self.expanded = False
        self.poll = self.visits = self.stamp = self.last_card = self.previous_photo = None
        self.album = photos.Album()
        self.analog = False
        self.cfg = cfg
        self.source = source
        self.enricher = enricher
        self.display = display
        self.stats = stats
        self.clock = clock
        self.picker = Picker(cfg.filter.hold_s)
        self.wifi_menu: wifi_menu.WifiMenu | None = None
        self.screen: tuple | None = None  # identity of what's on the panel now
        self.last_refresh = float("-inf")
        self.started = clock()
        self.fail_since: float | None = None
        self.last_ok: float | None = None
        self.empty_since: float | None = None
        self.flights: dict[str, tuple[Flight, float]] = {}  # hex → (enriched, last seen)
        self.hotspot_flag: Path = wifi.FLAG
        self.setup_url = os.environ.get("FLIGHTBOARD_SETUP_URL", f"https://{socket.gethostname()}.local")
        self.aircraft: list = []
        self.cand = None
        self.idle_idx = 0
        self.rotated_at = self.started
        self.manual: tuple[str, float] | None = None  # (screen, until)
        self.hist: list = []  # swipe-up history: recent planes, newest first
        self.detail: tuple[str, int] | None = None  # (idle screen, detail view 1..n)
        self.hist_idx = 0
        self.radar = None  # animated sky map (LCD only), made on first use
        self.animated = cfg.display.backend == "lcd" and display.panel.full_color
        self.ufo_animation: ufo.Animation | None = None
        self.forecast = None
        self.markets = None
        if "markets" in cfg.display.screens:
            from .markets import Markets

            self.markets = Markets(cfg.markets)
        if any(n == "weather" for n in cfg.display.screens) or cfg.display.quiet_screen:
            from .weather import Forecast

            self.forecast = Forecast(cfg.location.lat, cfg.location.lon)

    # -- helpers --
    def _flight(self, c, now: float) -> Flight:
        """Enrich once per visit; log every plane overhead for the summary."""
        hit = self.flights.get(c.ac.hex)
        if hit is None:
            f = self.visits.start(c, now) if self.visits else self.enricher.flight(c)
            self.stats.record(f, now)
        else:
            f = hit[0]
        f = replace(
            f,
            speed_kt=round(c.ac.speed_kt) if c.ac.speed_kt is not None else None,
            altitude_ft=c.ac.altitude_ft,
            distance_mi=c.distance_mi,
            bearing_deg=c.bearing_deg,
        )
        self.flights[c.ac.hex] = (f, now)
        return f

    def _prune(self, now: float) -> None:
        for h in [h for h, (_, t) in self.flights.items() if now - t > 600]:
            del self.flights[h]

    def _draw(self, key: tuple, img, now: float) -> None:
        if (
            self.animated
            and self.manual
            and self.manual[1] - now > MANUAL_S
            and key[0] not in ("setup", "pair")
        ):
            from PIL import ImageDraw

            from . import render

            pen = ImageDraw.Draw(img)
            pen.rounded_rectangle((375, 538, 649, 585), 14, fill="#102642")
            pen.text(
                (512, 562),
                "Pinned  /  Home to exit",
                font=render._font(20, True),
                fill="white",
                anchor="mm",
            )
        if key[0] in ("pair", "setup") and hasattr(self.display, "epd"):
            self.display.show(img, save_png=False)
        elif key[0] in ("photos", "pair", "setup") and hasattr(self.display, "show_region"):
            if (
                key[0] == "photos"
                and self.previous_photo
                and self.cfg.photos.get("fade", True)
                and self.screen
                and self.screen[1] != key[1]
            ):
                from PIL import Image

                for i in range(1, 5):
                    self.display.show(Image.blend(self.previous_photo, img, i / 5), save_png=False)
                    time.sleep(0.025)
            self.display.show(img, save_png=False)
        else:
            self.display.show(img)
        self.previous_photo = img if key[0] == "photos" else None
        self.screen, self.last_refresh = key, now
        lights = img.info.get(ufo.LIGHTS) if self.animated else None
        self.ufo_animation = (
            ufo.Animation(img, lights, time.monotonic() + ufo.FRAME_S) if lights else None
        )

    def swipe(self, direction: str) -> None:
        """Move to the next/previous screen and hold it for MANUAL_S."""
        names = self._swipe_list()
        cur = self.manual[0] if self.manual else (self.screen[0] if self.screen else names[0])
        i = names.index(cur) if cur in names else -1
        i = (i + (1 if direction == "left" else -1)) % len(names)
        self.manual = (names[i], self.clock() + MANUAL_S)
        screens = list(self.cfg.display.screens)
        if not self.cfg.display.rotate and names[i] in screens:
            self.idle_idx = screens.index(names[i])  # rotation off: the swipe sticks
        log.info("swipe %s → %s", direction, names[i])

    def _current(self) -> str | None:
        if self.manual:
            return self.manual[0]
        return self.screen[0] if self.screen else None

    def browse(self, direction: str) -> None:
        """Swipe up/down. On a screen with detail views (weather, sun) it steps through
        them; anywhere else it steps through recent planes, and back to live."""
        from .details import VIEWS

        cur = self._current()
        if cur in VIEWS:
            idx = self.detail[1] if self.detail and self.detail[0] == cur else 0
            if direction == "up":
                idx = min(idx + 1, len(VIEWS[cur]))
            elif idx == 0:
                return
            else:
                idx -= 1
            self.detail = (cur, idx) if idx else None
            self.manual = (cur, self.clock() + MANUAL_S)
            log.info("swipe %s → %s view %d", direction, cur, idx)
            return
        in_hist = bool(self.manual and self.manual[0] == "history")
        if direction == "up":
            if in_hist:
                self.hist_idx = min(self.hist_idx + 1, len(self.hist) - 1)
            else:
                live = self.cand.ac.hex if self.cand is not None else None
                try:
                    rows = self.stats.recent(self.cfg.display.history + 1)
                except Exception:
                    log.exception("couldn't read history")
                    rows = []
                # Skip the plane already on screen; keep the configured number of planes.
                self.hist = [s for s in rows if not (live and s.hex == live)]
                self.hist = self.hist[: self.cfg.display.history]
                if not self.hist:
                    log.info("swipe up: no planes logged yet")
                    return
                self.hist_idx = 0
        else:
            if not in_hist:
                return
            if self.hist_idx == 0:  # past the newest: back to live
                self.home()
                log.info("swipe down → live")
                return
            self.hist_idx -= 1
        self.manual = ("history", self.clock() + MANUAL_S)
        log.info("swipe %s → history %d of %d", direction, self.hist_idx + 1, len(self.hist))

    def _history_card(self, when: datetime):
        from .aircraft import describe

        s = self.hist[self.hist_idx]
        name, kind = describe(s.aircraft_type)
        f = Flight(hex=s.hex or "", registration=s.registration, callsign=s.callsign, airline=s.airline, origin=s.origin,
                   destination=s.destination, aircraft_type=s.aircraft_type,
                   aircraft_name=name, kind=kind, altitude_ft=s.altitude_ft)
        # The log stores airport codes only. Reuse cities when this visit is still cached.
        cached = self.flights.get(f.hex)
        if cached:
            visit, _ = cached
            if (visit.callsign, visit.origin, visit.destination) == (f.callsign, f.origin, f.destination):
                f = replace(f, origin_city=visit.origin_city, destination_city=visit.destination_city)
        return f, render_flight(self.display.panel, f, when, seen_at=datetime.fromtimestamp(s.t),
                                page=(self.hist_idx + 1, len(self.hist)))

    def home(self) -> None:
        """Back to the flight tracker: the plane overhead, or the first screen, and redraw now."""
        self.manual = None
        self.expanded = False
        self.hist = []
        self.detail = None
        self.idle_idx = 0
        self.rotated_at = self.clock()
        self.screen = None
        self.last_refresh = float("-inf")
        log.info("home")

    def _mode(self):
        return self.cfg.photos.get("mode", "board") if self.animated else "board"

    def _screens(self):
        if self._mode() in ("only", "flights"):
            return ["photos"]
        return list(self.cfg.display.screens)

    def _photo(self, when, now):
        path = self.album.select(now, self.cfg.photos)
        if path is None:
            return None
        opts = self.cfg.photos
        w = self.forecast.get() if self.forecast and opts.get("overlay") == "weather" else None
        line = f"{w.temp}°  {w.text}" if w else ""
        controls = now < self.album.controls
        key = (
            "photos",
            path,
            when.strftime("%H:%M"),
            line,
            controls,
            self.album.paused,
            self.fail_since is not None,
        )

        def draw():
            try:
                return photos.frame(
                    path,
                    (self.display.panel.width, self.display.panel.height),
                    opts,
                    when,
                    line,
                    controls,
                    self.album.paused,
                    self.fail_since is not None,
                )
            except OSError:
                self.album.hidden.add(path)
                return render_summary(self.display.panel, self.stats.today(when), when, self.setup_url)

        return key, draw

    def _live(self, cand, when, now, manual=False):
        f = self.flights[cand.ac.hex][0]
        key = ("flight", f.hex)
        if self.animated:
            key += (
                f.callsign,
                f.airline,
                f.origin,
                f.destination,
                f.aircraft_type,
                f.registration,
                f.speed_kt,
                f.altitude_ft,
                round(f.distance_mi, 1),
                round(f.bearing_deg / 45),
                when.minute,
                self.expanded,
            )
        if key == self.screen or (
            not self.animated
            and not manual
            and now - self.last_refresh < self.cfg.display.min_refresh_s
        ):
            return None
        image = render_flight(self.display.panel, f, when)
        if self.animated:
            from PIL import ImageDraw

            from . import render as r

            d = ImageDraw.Draw(image)
            label = (
                "LIVE   /   Swipe up for history"
                if not self.expanded
                else "   /   ".join(
                    x
                    for x in (f.registration, f.hex.upper(), f.aircraft_type, f"{f.bearing_deg:.0f}°")
                    if x
                )
            )
            d.text(
                (30, 372),
                label,
                font=r._font(21, True),
                fill=r.LOOK.ink if r.LOOK else "black",
                anchor="ls",
            )
        self._draw(key, image, now)
        self.last_card = f
        return f

    def _reload(self):
        if not self.config_path:
            return
        try:
            stamp = self.config_path.stat().st_mtime_ns
            if self.stamp == stamp:
                return
            from .config import load

            cfg = load(self.config_path)
            self.stamp = stamp
            if cfg == self.cfg:
                return
            if cfg.location != self.cfg.location:
                from .sources import ApiSource

                if cfg.source.kind == "api":
                    self.source = ApiSource(cfg.location, cfg.filter.radius_mi)
                    self.poll = workers.Poll(self.source.fetch, cfg.source.poll_s)
                self.radar = None
                self.flights.clear()
                if self.visits:
                    self.visits.jobs.clear()
            elif cfg.source.kind == "api" and cfg.filter != self.cfg.filter:
                from .sources import ApiSource

                self.source = ApiSource(cfg.location, cfg.filter.radius_mi)
                self.poll = workers.Poll(self.source.fetch, cfg.source.poll_s)
            from .markets import Markets
            from .weather import Forecast

            if self.cfg.location != cfg.location:
                self.forecast = workers.Poll(Forecast(cfg.location.lat, cfg.location.lon).get, 60)
            if self.cfg.markets != cfg.markets or self.cfg.display.screens != cfg.display.screens:
                self.markets = Markets(cfg.markets) if "markets" in cfg.display.screens else None
            if cfg.display.radar_layout != self.cfg.display.radar_layout:
                self.radar = None
            self.cfg = cfg
            self.home()
            self.album = photos.Album()
            self.cand = None
        except Exception:
            log.exception("Keeping previous settings")

    def _swipe_list(self) -> list[str]:
        names = list(dict.fromkeys(self._screens() + list(self.cfg.display.screens)))
        if self.fail_since is not None:
            names = [("offline" if n == "summary" else n) for n in names if n != "skymap"]
        if self.cand is not None and self._mode() != "only":
            names.insert(0, "flight")
        return names or ["offline"]

    def _idle(self, name: str, when: datetime, now: float):
        """(key, image) for an empty-sky screen, or None if it can't be drawn now."""
        from . import render as r

        panel, loc, disp = self.display.panel, self.cfg.location, self.cfg.display
        if self.detail and self.detail[0] == name:  # a detail view (swipe up)
            from . import details

            view = details.VIEWS[name][self.detail[1] - 1]
            w = self.forecast.get() if name == "weather" and self.forecast else None
            if name == "weather" and w is None:
                return None
            tick = when.strftime("%H:%M")
            return (
                (name, "detail", view, tick),
                lambda: details.render(name, view, panel, when, w, loc.lat, loc.lon),
            )
        if name == "photos" and panel.full_color:
            return self._photo(when, now)
        if name == "offline":
            last = datetime.fromtimestamp(self.last_ok) if self.last_ok else None
            return ("offline",), lambda: render_offline(
                panel,
                last,
                when,
                "Receiver unavailable"
                if self.cfg.source.kind == "readsb"
                else "Internet or flight service offline",
            )
        if name == "summary":
            s = self.stats.today(when)
            minute = when.strftime("%H:%M") if panel.full_color else ""  # LCD header clock
            same = self.screen and self.screen[0] == "summary" and self.screen[-1] == minute
            if same and now - self.last_refresh < disp.summary_refresh_s:
                return self.screen, None  # keep it: counts change slowly
            return ("summary", s.count, minute), lambda: r.render_summary(
                panel, s, when, self.setup_url
            )
        if name == "weather":
            w = self.forecast.get() if self.forecast else None
            if w is None:
                return None
            tick = when.strftime("%H:%M") if panel.full_color else when.hour
            return ("weather", w.updated, tick), lambda: r.render_weather(panel, w, when)
        if name == "skymap" and self.animated:
            # Animated: run() keeps redrawing it; here it only needs to be put up once.
            self._radar_update(when)
            return ("skymap",), lambda: self.radar.frame(time.monotonic())
        if name == "skymap":
            step_s = max(disp.min_refresh_s, 10)
            return (
                ("skymap", int(now // step_s)),
                lambda: r.render_skymap(
                    panel,
                    self.aircraft,
                    loc.lat,
                    loc.lon,
                    highlight=self.cand.ac.hex if self.cand else None,
                    now=when,
                ),
            )
        if name == "sun":
            tick = (
                when.strftime("%H:%M")
                if panel.full_color
                else when.strftime("%H") + str(when.minute // 10)
            )
            return ("sun", tick), lambda: r.render_sun_moon(panel, loc.lat, loc.lon, when.astimezone())
        if name == "markets":
            got = self.markets.get() if self.markets else None
            if got is None:
                return None
            quotes, stale = got
            tick = when.strftime("%H:%M") if panel.full_color else when.hour
            return (
                ("markets", self.markets.updated, tick),
                lambda: r.render_markets(panel, quotes, stale, when),
            )
        if name == "clock":
            line = None
            w = self.forecast.get() if self.forecast else None
            if w is not None:
                line = f"{w.temp}° {w.text}"
            if self.analog and panel.full_color:
                return ("clock", "analog", when.minute), lambda: photos.analog(
                    (panel.width, panel.height), when, line
                )
            return ("clock", when.strftime("%H:%M")), lambda: r.render_clock(panel, when, line)
        log.warning("unknown screen %r", name)
        return None

    def _radar_tap(self, fx, fy):
        self.radar.tap(fx, fy)
        if self.radar.details and self.visits and self.radar.selected not in self.flights:
            # A map contact can be outside the overhead filter. Look it up without
            # recording a visit or blocking the display loop on a network request.
            from .picker import Candidate

            for dist, bearing, plane in self.radar.inside:
                if plane.hex == self.radar.selected:
                    self.radar.lookup = self.visits.pool.submit(
                        self.visits.resolve, Candidate(plane, dist, bearing)
                    )
                    break
        until = self.clock() + MANUAL_S
        if self.manual and self.manual[0] == "skymap":
            until = max(until, self.manual[1])
        self.manual = ("skymap", until)

    def _radar_update(self, when: datetime) -> None:
        if self.radar is None:
            from .radar import RadarView

            loc = self.cfg.location
            view = RadarView
            if self.cfg.display.radar_layout == "full":
                from .full_radar import FullRadar
                view = FullRadar
            self.radar = view(
                self.display.panel,
                loc.lat,
                loc.lon,
                pixel_aspect=getattr(self.display, "pixel_aspect", 1.0),
            )
        if self.cfg.display.radar_layout == "full":
            self.radar.flights = self.flights
            if self.screen != ("skymap",):
                self.radar.clear_selection()
        if (self.screen == ("skymap",) and self.radar.base is not None
                and getattr(self, "last_radar", None) is self.aircraft):
            return
        self.last_radar = self.aircraft
        self.radar.update(
            self.aircraft, time.monotonic(), self.cand.ac.hex if self.cand else None, when
        )

    def _show_idle(self, names: list[str], when: datetime, now: float, force: bool) -> Shown | None:
        for name in names:  # first one that can be drawn
            got = self._idle(name, when, now)
            if got is None:
                continue
            key, make = got
            if make is None or (key == self.screen and not force):
                return None
            self._draw(key, make(), now)
            log.info("showing %s", name)
            return self.stats.today(when) if name == "summary" else name
        return None

    # -- on-screen appearance menu --
    menu_open = False
    menu_at = 0.0
    config_path: Path | None = None

    def _show_menu(self) -> None:
        from . import render as _render

        self.menu_at = time.monotonic()
        panel = self.display.panel
        if self.wifi_menu is not None:
            frame = wifi_menu.draw(panel, self.wifi_menu)
        else:
            frame = _render.render_menu(panel, dict(self.cfg.appearance, frame=self._mode()))
        self.display.show(frame, save_png=False)

    def _close_menu(self) -> None:
        self.menu_open = False
        self.wifi_menu = None
        self.screen = None  # redraw whatever belongs on screen now
        self.step()

    def _set_appearance(self, key: str, value: str) -> None:
        self.cfg = replace(self.cfg, appearance={**self.cfg.appearance, key: value})
        if self.config_path is not None:
            from . import settings

            try:
                settings.update(self.config_path, {"appearance": {key: value}})
            except OSError:
                log.exception("couldn't save appearance")

    def _toggle_mode(self) -> None:
        from . import theme

        when = datetime.fromtimestamp(self.clock())
        loc = self.cfg.location
        dark = theme.is_dark(self.cfg.appearance.get("mode", "light"), when, loc.lat, loc.lon)
        self._set_appearance("mode", "light" if dark else "dark")
        self._apply_look(when)
        self.last_refresh = float("-inf")

    def _open_wifi(self) -> None:
        self.menu_open = True
        self.wifi_menu = wifi_menu.WifiMenu()
        self.wifi_menu.scan()
        self._show_menu()

    def _setup_wifi_tap(self, fx: float, fy: float) -> bool:
        from .render import setup_wifi_zone

        zone = setup_wifi_zone(self.display.panel)
        if zone is not None:
            x0, y0, x1, y1 = zone
            if x0 <= fx <= x1 and y0 <= fy <= y1:
                self._open_wifi()
                return True
        return False

    def _menu_tap(self, fx: float, fy: float) -> str:
        from . import render as _render

        if self.wifi_menu is not None:
            if self.wifi_menu.tap(fx, fy) == "back":
                self.wifi_menu = None
            self._show_menu()
            return "changed"

        for key, (x0, y0, x1, y1) in _render.menu_zones(self.display.panel):
            if x0 <= fx <= x1 and y0 <= fy <= y1:
                if key == "done":
                    self._close_menu()
                    return "closed"
                if key == "wifi":
                    self._open_wifi()
                    return "changed"
                if key=="frame":
                    from . import settings
                    modes=list(_render.FRAME_MODES)
                    current=self._mode()
                    choice=modes[(modes.index(current)+1)%len(modes)] if current in modes else "board"
                    if self.config_path:
                        settings.update(self.config_path,{"photos":{"mode":choice}})
                    self.cfg=replace(self.cfg,photos={**self.cfg.photos,"mode":choice})
                    self.home()
                    self._show_menu()
                    return "changed"
                ap = _render.next_choice(dict(self.cfg.appearance), key)
                self._set_appearance(key, ap[key])
                self._apply_look(datetime.now())
                self._show_menu()
                return "changed"
        self.menu_at = time.monotonic()
        return "none"

    def _apply_look(self, when: datetime) -> None:
        """Pick the theme for now (auto mode flips at sunrise/sunset); redraw if it changed."""
        if not self.display.panel.full_color:
            return
        from . import render as _render
        from . import theme

        _render.METRIC = self.cfg.display.metric
        _render.H24 = self.cfg.display.hour24
        if hasattr(self.display, "frame_bytes"):
            self.display.brightness = self.cfg.display.brightness

        ap = dict(self.cfg.appearance)
        if not ap.get("planes"):
            ap["planes"] = None
        look = theme.resolve(ap, when, self.cfg.location.lat, self.cfg.location.lon)
        if look != _render.LOOK:
            _render.LOOK = look
            self.screen = None  # force a redraw in the new look

    # -- main step --
    def step(self) -> Shown | None:
        """One poll. Returns what was drawn this step, or None if the panel was left alone."""
        now = self.clock()
        when = datetime.fromtimestamp(now)
        quiet = self.cfg.quiet_hours.contains(when.time())
        disp = self.cfg.display
        self._apply_look(when)

        if self.manual and (now >= self.manual[1] or (quiet and self.manual[0] == "photos")):
            self.manual = self.detail = None
            self.screen = None
            if self._mode() == "only":
                self.cand = None
            self.rotated_at = now
        pin = pair.challenge() if self.running else ""
        if pin:
            if self.screen != ("pair", pin):
                url = self.setup_url if not self.hotspot_flag.exists() else f"https://{wifi.HOTSPOT_IP}"
                self._draw(("pair", pin), pair.card(self.display.panel, url, pin), now)
            return None
        if self.screen and (
            self.screen[0] == "pair" or self.screen[0] == "setup" and not self.hotspot_flag.exists()
        ):
            self.home()
        if self.hotspot_flag.exists():
            if self.screen != ("setup",):
                self._draw(
                    ("setup",),
                    render_setup(
                        self.display.panel,
                        wifi.HOTSPOT_SSID,
                        f"https://{wifi.HOTSPOT_IP}",
                        when,
                        wifi.berrylan_name(),
                        wifi.hotspot_key(),
                    ),
                    now,
                )
                return "setup"
            return None
        if self.visits:
            self.visits.drain(self)
        if quiet and not self.manual and self._mode() == "only":
            return self._show_idle([disp.quiet_screen or "summary"], when, now, False)
        if self._mode() == "only" and not quiet and (not self.manual or self.manual[0] == "photos"):
            return self._show_idle(["photos", "summary"], when, now, False)
        try:
            aircraft = self.poll.read() if self.poll else self.source.fetch()
        except workers.Pending:
            return None
        except Exception as e:
            if self.fail_since is None:
                log.warning("source fetch failed: %s", e)
                self.fail_since = now
            self.aircraft, self.cand = [], None
            if quiet:
                return self._show_idle([disp.quiet_screen or "summary"], when, now, False)
            if self._mode() == "flights":
                return self._show_idle(["photos", "offline"], when, now, False)
            if self.animated and self.screen and self.screen[0] == "flight" and self.last_card:
                img = render_flight(
                    self.display.panel,
                    self.last_card,
                    when,
                    seen_at=datetime.fromtimestamp(self.last_refresh),
                )
                self._draw(("last", self.last_card.hex), img, now)
            if now - self.fail_since < disp.offline_after_s:
                return None
            if now - self.last_refresh < disp.min_refresh_s and not self.manual:
                return None
            names = self._swipe_list()
            if self.manual and self.manual[0] in names:
                names = [self.manual[0]]
            elif disp.rotate and now - self.rotated_at >= disp.rotate_s:
                self.idle_idx += 1
                self.rotated_at = now
            i = self.idle_idx % len(names)
            return self._show_idle(names[i:] + names[:i] + ["offline"], when, now, False)
        self.fail_since, self.last_ok = None, self.poll.last_ok if self.poll else now
        self.aircraft = aircraft

        cands = overhead(aircraft, self.cfg.location, self.cfg.filter)
        self._prune(now)
        for c in cands:
            self._flight(c, now)
        cand = self.picker.pick(cands, now)
        self.cand = cand
        if (
            self.radar is not None
            and self.screen == ("skymap",)
            and getattr(self, "last_radar", None) is not aircraft
        ):
            self._radar_update(when)  # new positions, list and count: redraw it all once
            self.display.show(self.radar.frame(time.monotonic()), save_png=False)

        throttled = not self.animated and now - self.last_refresh < disp.min_refresh_s

        # A swipe picked a screen: show it (straight away) until MANUAL_S runs out.
        if self.manual:
            name = self.manual[0]
            if name == "history" and self.hist:
                key = ("history", self.hist_idx, len(self.hist))
                if self.screen != key:
                    f, img = self._history_card(when)
                    self._draw(key, img, now)
                    return f
                return None
            if name == "flight" and cand is not None:
                return self._live(cand, when, now, True)
            return self._show_idle([name, "summary"], when, now, force=False)

        if cand is not None and not quiet and self._mode() != "only":
            self.empty_since = None
            return self._live(cand, when, now)

        if (
            self.animated
            and self.screen
            and self.screen[0] == "flight"
            and self.last_card
            and not quiet
            and disp.empty_after_s > 0
        ):
            self.empty_since = now
            img = render_flight(
                self.display.panel,
                self.last_card,
                when,
                seen_at=datetime.fromtimestamp(self.last_refresh),
            )
            self._draw(("last", self.last_card.hex), img, now)
            return self.last_card

        # Quiet hours with a clock: keep it ticking (an LCD redraws without flashing).
        if quiet and disp.quiet_screen and self.animated:
            return None if throttled else self._show_idle([disp.quiet_screen], when, now, False)

        # Nothing overhead (or quiet hours): the idle screens, once the sky has been empty a while.
        if cand is None:
            self.empty_since = self.empty_since if self.empty_since is not None else now
            # Replace stale live readings during the LCD's wait for idle rotation.
            if (self.display.panel.full_color and not quiet and disp.empty_after_s > 0
                    and self.screen and self.screen[0] == "flight"):
                visit = self.flights.get(self.screen[1])
                if visit:
                    last, seen = visit
                    img = render_flight(self.display.panel, last, when,
                                        seen_at=datetime.fromtimestamp(seen),
                                        planes_today=self.stats.today(when).count)
                    self._draw(("last", last.hex), img, now)
                    return last
            # Right after power-on, draw at once: the panel may hold a half-finished
            # picture from a refresh the power cut interrupted.
            if (
                self.screen is not None
                and self.screen[0] in ("flight", "last")
                and not quiet
                and now - max(self.empty_since, self.started) < disp.empty_after_s
            ):
                return None
        if throttled:
            return None
        names = self._screens()
        if quiet:  # one last summary, then stay still
            if self.screen and self.screen[0] == "summary":
                return None
            return self._show_idle(["summary"], when, now, False)
        if disp.rotate and len(names) > 1 and now - self.rotated_at >= disp.rotate_s:
            self.idle_idx = (self.idle_idx + 1) % len(names)
            self.rotated_at = now
        self.idle_idx %= len(names)
        order = names[self.idle_idx :] + names[: self.idle_idx]
        return self._show_idle(order + ["summary"], when, now, False)

    def run(self) -> None:
        self.running = True
        if self.animated:
            self.visits = workers.Visits(self.cfg.source.cache_path)
        self.poll = workers.Poll(self.source.fetch, self.cfg.source.poll_s)
        from .weather import Forecast

        self.forecast = workers.Poll(Forecast(self.cfg.location.lat, self.cfg.location.lon).get, 60)
        if self.config_path:
            self.stamp = self.config_path.stat().st_mtime_ns
        touch = None
        if self.cfg.display.touch and self.cfg.display.backend == "lcd":
            from . import render
            from .touch import Touch

            touch = Touch().start()
            render.HOME_BUTTON = True
        from . import render as _render

        _render.PLANE_STYLE = getattr(self.cfg.display, "plane_style", "color")
        while True:
            if not self.menu_open:
                self._reload()
                self.step()
            elif self.wifi_menu is not None and self.wifi_menu.poll():
                self._show_menu()
            elif (not self.wifi_menu or not self.wifi_menu.busy) and time.monotonic() - self.menu_at > MENU_TIMEOUT_S:
                self._close_menu()
            if touch is None and self.ufo_animation is None and self.screen != ("skymap",):
                time.sleep(1)
                continue
            # Wait for a touch, the next animation frame, or the next data poll.
            deadline = time.monotonic() + 1
            next_frame = time.monotonic()
            while (left := deadline - time.monotonic()) > 0:
                radar = self.radar is not None and self.screen == ("skymap",) and not self.menu_open
                blink = self.ufo_animation if self.screen is not None and not self.menu_open else None
                due = next_frame if radar else blink.due if blink else deadline
                wait = max(0.0, min(left, due - time.monotonic()))
                if touch is None:
                    time.sleep(wait)
                    g = None
                else:
                    try:
                        g = touch.events.get(timeout=wait)
                    except Empty:
                        g = None
                if g is None:
                    now_m = time.monotonic()
                    if radar:
                        next_frame += FRAME_S
                        if next_frame < now_m:  # running late: skip, don't spin
                            next_frame = now_m + FRAME_S
                        frame = self.radar.frame(now_m)
                        box = self.radar.map_box
                    elif blink and now_m >= blink.due:
                        blink.advance(now_m)
                        frame, box = blink.image, blink.lights.box
                    else:
                        break
                    if hasattr(self.display, "show_region"):
                        self.display.show_region(frame, box)
                    else:
                        self.display.show(frame)
                    continue
                if g in ("left", "right"):
                    if self.menu_open:
                        continue
                    self.hist = []
                    self.detail = None
                    self.swipe(g)
                    break
                if g in ("up", "down"):
                    if self.menu_open:
                        continue
                    self.browse(g)
                    break
                if isinstance(g, tuple) and g[0] == "hold" and not self.menu_open:
                    if self.screen and self.screen[0] in self._swipe_list():
                        self.manual = (self.screen[0], self.clock() + 300)
                        self.screen = None
                    break
                if isinstance(g, tuple) and g[0] == "tap":
                    if not self.menu_open and self.screen:
                        name = self.screen[0]
                        if name == "setup" and self._setup_wifi_tap(g[1], g[2]):
                            continue
                        if name == "photos" and g[2] > 0.18:
                            self.album.tap(g[1], g[2], self.clock())
                            break
                        if name == "clock" and g[2] > 0.18:
                            self.analog = not self.analog
                            self.screen = None
                            break
                        if name == "flight" and 0.18 < g[2] < 0.64:
                            self.expanded = not self.expanded
                            break
                        if name == "summary" and g[1] > 0.75 and g[2] > 0.72:
                            pair.challenge(True)
                            break
                    if self.wifi_menu is not None:
                        self._menu_tap(g[1], g[2])
                        continue
                    from .render import button_zones

                    zones = button_zones(self.display.panel)
                    inside = lambda z: z[0] <= g[1] <= z[2] and z[1] <= g[2] <= z[3]  # noqa: E731
                    # The first overlay row sits inside the normal header's touch margin.
                    if (not self.menu_open and self.screen == ("skymap",) and self.radar
                            and self.cfg.display.radar_layout == "full"
                            and (g[2] >= 0.14 or self.radar.details)):
                        self._radar_tap(g[1], g[2])
                        continue
                    if "mode" in zones and inside(zones["mode"]):
                        self._toggle_mode()
                        if self.menu_open:
                            self._show_menu()
                            continue
                        break
                    if self.menu_open:
                        if self._menu_tap(g[1], g[2]) == "closed":
                            break
                        continue
                    log.info("tap at %.2f, %.2f", g[1], g[2])
                    if inside(zones["home"]):
                        self.home()
                        break
                    if "gear" in zones and inside(zones["gear"]):
                        log.info("gear → Quick settings")
                        self.menu_open = True
                        self._show_menu()
                        continue
