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
import socket
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Callable

from .config import Config
from .display import Display
from .enrich import Enricher
from .model import Flight
from .picker import Picker, overhead
from . import wifi
from .render import render_flight, render_offline, render_setup, render_summary
from .sources import Source
from .stats import Stats, Summary

log = logging.getLogger(__name__)

MANUAL_S = 90   # after a swipe, keep the chosen screen this long
FRAME_S = 0.05  # sky map animation: about 20 frames a second

Shown = Flight | Summary | str  # str: "offline" or "setup"


MENU_TIMEOUT_S = 60   # the Appearance menu closes itself after a minute idle


class Board:
    def __init__(self, cfg: Config, source: Source, enricher: Enricher, display: Display,
                 stats: Stats, clock: Callable[[], float] = time.time):
        self.cfg = cfg
        self.source = source
        self.enricher = enricher
        self.display = display
        self.stats = stats
        self.clock = clock
        self.picker = Picker(cfg.filter.hold_s)
        self.screen: tuple | None = None   # identity of what's on the panel now
        self.last_refresh = float("-inf")
        self.started = clock()
        self.fail_since: float | None = None
        self.last_ok: float | None = None
        self.empty_since: float | None = None
        self.flights: dict[str, tuple[Flight, float]] = {}  # hex → (enriched, last seen)
        self.hotspot_flag: Path = wifi.FLAG
        self.setup_url = f"http://{socket.gethostname()}.local"
        self.aircraft: list = []
        self.cand = None
        self.idle_idx = 0
        self.rotated_at = self.started
        self.manual: tuple[str, float] | None = None   # (screen, until)
        self.radar = None          # animated sky map (LCD only), made on first use
        self.animated = cfg.display.backend == "lcd"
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
            f = self.enricher.flight(c)
            self.stats.record(f, now)
        else:
            f = hit[0]
        f = replace(f, altitude_ft=c.ac.altitude_ft, distance_mi=c.distance_mi,
                    bearing_deg=c.bearing_deg)
        self.flights[c.ac.hex] = (f, now)
        return f

    def _prune(self, now: float) -> None:
        for h in [h for h, (_, t) in self.flights.items() if now - t > 600]:
            del self.flights[h]

    def _draw(self, key: tuple, img, now: float) -> None:
        self.display.show(img)
        self.screen, self.last_refresh = key, now

    def swipe(self, direction: str) -> None:
        """Move to the next/previous screen and hold it for MANUAL_S."""
        names = self._swipe_list()
        cur = self.manual[0] if self.manual else (self.screen[0] if self.screen else names[0])
        i = names.index(cur) if cur in names else -1
        i = (i + (1 if direction == "left" else -1)) % len(names)
        self.manual = (names[i], self.clock() + MANUAL_S)
        screens = list(self.cfg.display.screens)
        if not self.cfg.display.rotate and names[i] in screens:
            self.idle_idx = screens.index(names[i])   # rotation off: the swipe sticks
        log.info("swipe %s → %s", direction, names[i])

    def home(self) -> None:
        """Back to the flight tracker: the plane overhead, or the first screen, and redraw now."""
        self.manual = None
        self.idle_idx = 0
        self.rotated_at = self.clock()
        self.screen = None
        self.last_refresh = float("-inf")
        log.info("home")

    def _swipe_list(self) -> list[str]:
        names = list(self.cfg.display.screens)
        if self.fail_since is not None:
            names = [("offline" if n == "summary" else n) for n in names if n != "skymap"]
        if self.cand is not None:
            names.insert(0, "flight")
        return names

    def _idle(self, name: str, when: datetime, now: float):
        """(key, image) for an empty-sky screen, or None if it can't be drawn now."""
        from . import render as r

        panel, loc, disp = self.display.panel, self.cfg.location, self.cfg.display
        if name == "offline":
            last = datetime.fromtimestamp(self.last_ok) if self.last_ok else None
            return ("offline",), lambda: render_offline(panel, last, when)
        if name == "summary":
            s = self.stats.today(when)
            minute = when.strftime("%H:%M") if panel.full_color else ""   # LCD header clock
            same = self.screen and self.screen[0] == "summary" and self.screen[-1] == minute
            if same and now - self.last_refresh < disp.summary_refresh_s:
                return self.screen, None          # keep it: counts change slowly
            return ("summary", s.count, minute), lambda: r.render_summary(panel, s, when, self.setup_url)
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
            return (("skymap", int(now // step_s)),
                    lambda: r.render_skymap(panel, self.aircraft, loc.lat, loc.lon,
                                            highlight=self.cand.ac.hex if self.cand else None,
                                            now=when))
        if name == "sun":
            tick = when.strftime("%H:%M") if panel.full_color else when.strftime("%H") + str(when.minute // 10)
            return ("sun", tick), \
                lambda: r.render_sun_moon(panel, loc.lat, loc.lon, when.astimezone())
        if name == "markets":
            got = self.markets.get() if self.markets else None
            if got is None:
                return None
            quotes, stale = got
            tick = when.strftime("%H:%M") if panel.full_color else when.hour
            return (("markets", self.markets.updated, tick),
                    lambda: r.render_markets(panel, quotes, stale, when))
        if name == "clock":
            line = None
            w = self.forecast.get() if self.forecast else None
            if w is not None:
                line = f"{w.temp}° {w.text}"
            return ("clock", when.strftime("%H:%M")), lambda: r.render_clock(panel, when, line)
        log.warning("unknown screen %r", name)
        return None

    def _radar_update(self, when: datetime) -> None:
        if self.radar is None:
            from .radar import RadarView
            loc = self.cfg.location
            self.radar = RadarView(self.display.panel, loc.lat, loc.lon)
        self.radar.update(self.aircraft, time.monotonic(),
                          self.cand.ac.hex if self.cand else None, when)

    def _show_idle(self, names: list[str], when: datetime, now: float, force: bool) -> Shown | None:
        for name in names:                       # first one that can be drawn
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
        self.display.show(_render.render_menu(self.display.panel, dict(self.cfg.appearance)),
                          save_png=False)

    def _close_menu(self) -> None:
        self.menu_open = False
        self.screen = None      # redraw whatever belongs on screen now
        self.step()

    def _menu_tap(self, fx: float, fy: float) -> str:
        from . import render as _render

        for key, (x0, y0, x1, y1) in _render.menu_zones(self.display.panel):
            if x0 <= fx <= x1 and y0 <= fy <= y1:
                if key == "done":
                    self._close_menu()
                    return "closed"
                ap = _render.next_choice(dict(self.cfg.appearance), key)
                self.cfg = replace(self.cfg, appearance=ap)
                if self.config_path is not None:
                    from . import settings
                    try:
                        settings.update(self.config_path, {"appearance": ap})
                    except Exception:
                        log.exception("couldn't save appearance")
                self._apply_look(datetime.now())
                self._show_menu()
                return "changed"
        self.menu_at = time.monotonic()
        return "none"

    def _apply_look(self, when: datetime) -> None:
        """Pick the theme for now (auto mode flips at sunrise/sunset); redraw if it changed."""
        if not self.display.panel.full_color:
            return
        from . import render as _render, theme

        ap = dict(self.cfg.appearance)
        if not ap.get("planes"):
            ap["planes"] = None
        look = theme.resolve(ap, when, self.cfg.location.lat, self.cfg.location.lon)
        if look != _render.LOOK:
            _render.LOOK = look
            self.screen = None          # force a redraw in the new look

    # -- main step --
    def step(self) -> Shown | None:
        """One poll. Returns what was drawn this step, or None if the panel was left alone."""
        now = self.clock()
        when = datetime.fromtimestamp(now)
        quiet = self.cfg.quiet_hours.contains(when.time())
        disp = self.cfg.display
        self._apply_look(when)

        # No Wi-Fi: the fallback hotspot is up, so show how to join it (once).
        if self.hotspot_flag.exists():
            if self.screen != ("setup",):
                url = f"http://{wifi.HOTSPOT_IP}"
                self._draw(("setup",), render_setup(self.display.panel, wifi.HOTSPOT_SSID,
                                                    url, when, wifi.berrylan_name()), now)
                log.info("showing Wi-Fi setup card")
                return "setup"
            return None

        try:
            aircraft = self.source.fetch()
        except Exception as e:
            log.warning("source fetch failed: %s", e)
            self.fail_since = self.fail_since if self.fail_since is not None else now
            down = now - self.fail_since >= disp.offline_after_s
            if down and len(disp.screens) > 1 and not quiet:
                # Other screens don't need flight data: keep rotating them, with the
                # offline card standing in for the summary and sky map.
                self.aircraft, self.cand = [], None
                names = [("offline" if n == "summary" else n) for n in disp.screens
                         if n != "skymap"]
                if now - self.last_refresh < disp.min_refresh_s and not self.manual:
                    return None
                if self.manual:
                    names = [self.manual[0] if self.manual[0] in names else names[0]]
                elif disp.rotate and now - self.rotated_at >= disp.rotate_s:
                    self.idle_idx += 1
                    self.rotated_at = now
                i = self.idle_idx % len(names)
                return self._show_idle(names[i:] + names[:i], when, now, False)
            if (down and not quiet
                    and self.screen != ("offline",)
                    and now - self.last_refresh >= disp.min_refresh_s):
                last = datetime.fromtimestamp(self.last_ok) if self.last_ok else None
                self._draw(("offline",), render_offline(self.display.panel, last, when), now)
                log.info("showing offline card")
                return "offline"
            return None
        self.fail_since, self.last_ok = None, now
        self.aircraft = aircraft

        cands = overhead(aircraft, self.cfg.location, self.cfg.filter)
        self._prune(now)
        for c in cands:
            self._flight(c, now)
        cand = self.picker.pick(cands, now)
        self.cand = cand
        if self.radar is not None and self.screen == ("skymap",):
            self._radar_update(when)     # new positions, list and count: redraw it all once
            self.display.show(self.radar.frame(time.monotonic()), save_png=False)

        throttled = now - self.last_refresh < disp.min_refresh_s

        # A swipe picked a screen: show it (straight away) until MANUAL_S runs out.
        if self.manual and now >= self.manual[1]:
            self.manual = None
            self.rotated_at = now
        if self.manual:
            name = self.manual[0]
            if name == "flight" and cand is not None:
                f = self.flights[cand.ac.hex][0]
                if self.screen != ("flight", cand.ac.hex):
                    self._draw(("flight", cand.ac.hex), render_flight(self.display.panel, f, when), now)
                    return f
                return None
            return self._show_idle([name, "summary"], when, now, force=False)

        if cand is not None and not quiet:
            self.empty_since = None
            if self.screen == ("flight", cand.ac.hex) or throttled:
                return None
            f = self.flights[cand.ac.hex][0]
            self._draw(("flight", cand.ac.hex), render_flight(self.display.panel, f, when), now)
            log.info("showing %s %s→%s %s ft %.1f mi", f.callsign or f.hex, f.origin or "?",
                     f.destination or "?", f.altitude_ft, f.distance_mi or 0)
            return f

        # Quiet hours with a clock: keep it ticking (an LCD redraws without flashing).
        if quiet and disp.quiet_screen:
            return None if throttled else self._show_idle([disp.quiet_screen], when, now, False)

        # Nothing overhead (or quiet hours): the idle screens, once the sky has been empty a while.
        if cand is None:
            self.empty_since = self.empty_since if self.empty_since is not None else now
            # Right after power-on, draw at once: the panel may hold a half-finished
            # picture from a refresh the power cut interrupted.
            if (self.screen is not None and not quiet
                    and now - max(self.empty_since, self.started) < disp.empty_after_s):
                return None
        if throttled:
            return None
        names = list(disp.screens)
        if quiet:                                  # one last summary, then stay still
            if self.screen and self.screen[0] == "summary":
                return None
            return self._show_idle(["summary"], when, now, False)
        if disp.rotate and len(names) > 1 and now - self.rotated_at >= disp.rotate_s:
            self.idle_idx = (self.idle_idx + 1) % len(names)
            self.rotated_at = now
        self.idle_idx %= len(names)
        order = names[self.idle_idx:] + names[:self.idle_idx]
        return self._show_idle(order, when, now, False)

    def run(self) -> None:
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
                self.step()
            elif time.monotonic() - self.menu_at > MENU_TIMEOUT_S:
                self._close_menu()
            if touch is None:
                time.sleep(self.cfg.source.poll_s)
                continue
            # Wake early for a swipe; otherwise poll on the usual schedule. While the
            # sky map is up, keep drawing frames so the sweep turns and planes move.
            deadline = time.monotonic() + self.cfg.source.poll_s
            next_frame = time.monotonic()
            while (left := deadline - time.monotonic()) > 0:
                anim = (self.radar is not None and self.screen == ("skymap",)
                        and not self.menu_open)
                # Frames on a fixed 50 ms beat: wait only for what's left of this slot.
                wait = max(0.0, min(left, next_frame - time.monotonic())) if anim else left
                try:
                    g = touch.events.get(timeout=wait)
                except Exception:
                    if anim:
                        now_m = time.monotonic()
                        next_frame += FRAME_S
                        if next_frame < now_m:     # running late: skip, don't spin
                            next_frame = now_m + FRAME_S
                        frame = self.radar.frame(now_m)
                        if hasattr(self.display, "show_region"):
                            self.display.show_region(frame, self.radar.map_box)
                        else:
                            self.display.show(frame)
                        continue
                    break
                if g in ("left", "right"):
                    if self.menu_open:
                        continue
                    self.swipe(g)
                    break
                if isinstance(g, tuple) and g[0] == "tap":
                    from .render import GEAR_ZONE, HOME_ZONE
                    inside = lambda z: z[0] <= g[1] <= z[2] and z[1] <= g[2] <= z[3]  # noqa: E731
                    if self.menu_open:
                        if self._menu_tap(g[1], g[2]) == "closed":
                            break
                        continue
                    if inside(HOME_ZONE):
                        self.home()
                        break
                    if inside(GEAR_ZONE) and self.display.panel.full_color:
                        self.menu_open = True
                        self._show_menu()
                        continue
