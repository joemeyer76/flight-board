# Notices

## License

Except for the fonts listed below, everything in this repository (code, documentation, the user manual and the illustrated aircraft pack in `src/flightboard/data/aircraft`) is released under the MIT License; see [LICENSE](LICENSE).

## Fonts

Bundled fonts are distributed under the SIL Open Font License. See [font sources](src/flightboard/data/fonts/README.txt) and the OFL.txt file in each font directory.

## The aircraft illustrations

The pictures in `src/flightboard/data/aircraft` were created by the project's author with an AI image tool (ChatGPT) in December 2026. They're shared under the same MIT terms as everything else. In some places, including the US, purely AI-generated images may not be protected by copyright, so they may be free to use regardless; the MIT License makes that explicit either way.

## Trademarks

Airline names, logos and liveries that appear in the aircraft illustrations, the airline color bands and the manual belong to their respective owners. They're used only to identify which airline a plane belongs to. This project isn't affiliated with, sponsored by or endorsed by any airline or aircraft manufacturer, and the MIT License doesn't grant any rights to those trademarks. If you redistribute or sell anything built from this project, check that your use of them is appropriate where you live.

The illustrations are artistic impressions, not exact reproductions of any real aircraft or paint scheme.

## Data and services

The board doesn't bundle any third-party data except the base map. At run time it uses:

- **Its own ADS-B receiver** via [readsb](https://github.com/wiedehopf/readsb) (installed separately), or the free [adsb.lol](https://adsb.lol) API for testing without hardware.
- **[adsbdb](https://www.adsbdb.com)** for routes and aircraft details.
- **The US National Weather Service** ([api.weather.gov](https://www.weather.gov/documentation/services-web-api)) for the weather screen. It's US-only.
- **OpenStreetMap Nominatim** to turn an address or ZIP code into coordinates on the setup page. © OpenStreetMap contributors.
- **Yahoo Finance** chart data for the optional Markets screen. It's an unofficial feed: use it for personal display only, and expect it to change or stop working.
- **[BerryLan / nymea-networkmanager](https://github.com/nymea/nymea-networkmanager)** for optional Bluetooth Wi-Fi setup (installed separately; GPL).

Please respect each service's terms and rate limits.

## Base map

`src/flightboard/data/usmap.bin.gz` is built by `tools/build_map.py` from public-domain data: US Census Bureau cartographic boundary files and [Natural Earth](https://www.naturalearthdata.com).
