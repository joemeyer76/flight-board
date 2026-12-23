# Flight Board

**Photo frame and paired setup** · [Installation, migration and gestures](docs/FRAME.md)

An LCD can show a private slideshow between flights or stay in photo mode. Upload from a paired phone, import from a mounted folder or configure optional OneDrive sync and Google Photos selection. The setup service now requires a non-root account and HTTPS for LAN access. See the [December 22 user manual](docs/Flight-Board-User-Manual.pdf) for touchscreen Wi-Fi setup, pairing and photos.


**A Raspberry Pi screen that shows which plane is flying over your home right now:** flight number, airline, route, a picture of the aircraft in its airline's colors, and its height, speed and distance. When the sky is empty it shows today's planes, the weather, a live sky map, the sun and moon, a clock or the markets.

It decodes ADS-B radio signals with its own antenna, so there's **no subscription, no account and no app**. Build it for yourself, or as a gift: there's a printable [user manual](docs/Flight-Board-User-Manual.pdf) to give with it.

<p align="center"><img src="docs/manual/img/flight.png" width="640" alt="The flight card: UAL1234, Denver to Tampa, Boeing 737-800"></p>

| | | |
|---|---|---|
| ![In the Air](docs/manual/img/summary.png) | ![Weather](docs/manual/img/weather.png) | ![Sky map](docs/manual/img/skymap.png) |
| ![Sun and moon](docs/manual/img/sun.png) | ![Markets](docs/manual/img/markets.png) | ![Midnight theme, dark](docs/manual/img/dark.png) |

## Features

- **The plane overhead**, picked from everything your receiver hears within a few miles, with a short hold so it doesn't flicker between planes.
- **An illustrated aircraft pack of 267 pictures:** airliners in their airlines' paint, plus business jets, light aircraft, helicopters and military types. Special paints are matched by tail number. Known types without a picture use a generated side view. Unidentified aircraft can appear as an animated UFO.
- **Idle screens:** In the Air (the last plane overhead, big, with today's count), a 5-day weather forecast (US National Weather Service), a smooth 20 fps radar-style sky map over an offline US map, sun and moon, a big clock, and stock and crypto prices.
- **Touch:** swipe between screens; tap ⌂ to go back to the plane; tap ⚙ for Wi-Fi, display mode and appearance.
- **Nine themes** (Classic, Airport board, Midnight, Drafting table, Sunset, High contrast, Ground control, Flight deck, Copperworks), each with light, dark or auto (dark after sunset), plus font and plane-style choices.
- **Gift-friendly setup:** a phone-friendly settings page at `https://flighttracker.local`. Choose Wi-Fi on the touchscreen or use the temporary password and QR code on the setup card, and it can also take Wi-Fi details over Bluetooth with the free BerryLan app.
- **Quiet hours** with a night clock, and an offline card if the receiver stops.
- **Cloud accounts are optional.** Data comes from your own receiver; routes come from the free adsbdb database.

## What you need

About $200–250 in parts: a **Raspberry Pi 4**, an **RTL-SDR ADS-B stick** (e.g. a FlightStick) with a **1090 MHz antenna**, and a **7" 1024×600 HDMI touch screen** (e.g. Waveshare 7" (C)). The full list, and step-by-step setup from a blank SD card, are in **[HARDWARE.md](HARDWARE.md)**.

Waveshare's 7.3" and 10.85" e-ink HATs are also supported (backend `waveshare`), with fewer screens.

## Try it on your computer first

You don't need any hardware to see it working: it can pull live planes near any location from the free [adsb.lol](https://adsb.lol) API and draw the cards to PNG files.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp config.example.toml config.toml        # then set [location] lat/lon to your home
.venv/bin/flightboard --list --radius 25  # what's overhead right now
.venv/bin/flightboard --once              # draw the nearest plane to out/frame.png
.venv/bin/flightboard --once --sample     # draw the built-in sample flight
.venv/bin/flightboard --once --screen weather   # also: summary, skymap, sun, clock, setup, offline
.venv/bin/pytest -q
```

Cards look best with the fonts the Pi uses: Inter, Roboto Condensed and JetBrains Mono. Without them it falls back to Pillow's built-in font.

## On the Pi

Follow [HARDWARE.md](HARDWARE.md): flash Pi OS Lite, build `readsb` for the stick, set up the screen, install the app and its three services:

- `flightboard`: the display
- `flightboard-setup`: the settings page
- `flightboard-wifi`: the setup-network fallback

Everything is configured in `config.toml` (see [config.example.toml](config.example.toml)), and most of it can be changed from the settings page.

## Code layout

```
src/flightboard/
  app.py       main loop: poll → pick the plane or idle screen → draw; touch handling
  sources.py   aircraft feeds: local readsb JSON or the adsb.lol API (same format)
  picker.py    "overhead" filter and sticky nearest-plane picker
  enrich.py    adsbdb route and aircraft lookups, cached in SQLite
  render.py    every card, drawn with Pillow
  planeart.py  chooses an illustration from the aircraft pack (data/aircraft)
  art.py, profiles.py, silhouette.py   generated aircraft drawings and other artwork
  radar.py, usmap.py   animated sky map and offline base map
  weather.py, astro.py, markets.py     idle-screen data
  theme.py     themes; display.py, panels.py: LCD framebuffer, e-ink and PNG output
  web.py, settings.py, wifi.py         settings page, config writer, Wi-Fi fallback
```

## Credits and license

Free and open source under the **[MIT License](LICENSE)**: code, docs, manual and artwork. Bundled fonts use the SIL Open Font License. Use it, change it, give it away.

Airline names and liveries in the artwork belong to their owners, and this project isn't affiliated with any airline. Third-party services used at run time, and their terms, are listed in **[NOTICE.md](NOTICE.md)**.


## Full-screen sky map

On a touchscreen LCD, swipe to **Sky map**. The map fills the display by default. Tap an aircraft, its callsign or a row in the translucent list to highlight it. Tap the same aircraft again for details. Tap anywhere to close the window.

On the paired dashboard, open **Screens**, enable **Sky map** and choose **Full-screen map** or **Split view** under **Sky map layout**. Tap **Save screens**. In Photos + flights mode, swipe to the map while the slideshow is running.

[View the aircraft details example](docs/manual/img/radar-details.png)
