# Build guide

A Raspberry Pi flight board that shows the plane currently overhead. It decodes ADS-B signals from its own antenna, so there's no subscription and no account.

## Parts

Prices are rough US prices from December 2026; any equivalent parts work.

| Part | Example | About | Notes |
|---|---|---|---|
| Computer | Raspberry Pi 4 (2 GB is plenty) with a 3 A USB-C supply and a 16 GB+ microSD card | $100–150 as a kit | A Pi 5 should work but hasn't been tested |
| ADS-B receiver | AirNav Radar FlightStick, or any RTL-SDR stick for 1090 MHz | $25–50 | A stick with a built-in 1090 MHz filter and amplifier helps a lot |
| Antenna | A 1090 MHz ADS-B antenna (e.g. NooElec ADS-B Discovery) | $20 | Use the **1090** antenna; 978 MHz UAT isn't needed |
| Cable | USB extension, about 2 m | $8 | Lets the stick and antenna sit at a window; plug it into a **USB 2.0** (black) port |
| Screen | Waveshare 7" HDMI LCD (C), 1024×600, USB touch | $50–60 | What the current design is built for. Any 1024×600 HDMI screen works; touch adds swiping and the settings menu |

The code also supports Waveshare's 7.3" Spectra 6 and 10.85" e-ink HATs (backend `waveshare`), but those screens only show the flight card, summary, offline and setup cards, refresh slowly and aren't actively tested any more.

## Physical notes

- Antenna placement matters more than anything else. A window, high up, gives roughly 50–100+ mi range versus 20–30 mi on a desk.
- The Pi can sit behind the screen; route the power cable and the USB extension out of the back.

## Pi setup

These steps build the board from a blank card. The examples use the hostname `flighttracker` and the user `admin`; change them if you like, but keep them consistent.

### 1. Flash the card

Use Raspberry Pi Imager (`brew install --cask raspberry-pi-imager`).

1. Choose these options:
   - Device: Raspberry Pi 4
   - OS: Raspberry Pi OS Lite (64-bit); this build is Debian 13 "trixie"
   - Storage: your microSD card
2. Under Edit Settings, set:
   - Hostname: `flighttracker`
   - User: `admin`
   - Wi-Fi, locale and your time zone
   - On the Services tab: SSH with public-key only, using `~/.ssh/id_ed25519.pub`

Once the Pi boots, give `admin` password-free sudo so setup can run over SSH:

```bash
echo 'admin ALL=(ALL) NOPASSWD: ALL' | sudo tee /etc/sudoers.d/010-admin-nopasswd
sudo chmod 440 /etc/sudoers.d/010-admin-nopasswd
```

### 2. Update the Pi, add Python packages and enable SPI

```bash
sudo apt-get update && sudo apt-get -y full-upgrade
sudo apt-get -y install git python3-venv python3-pil python3-spidev python3-gpiozero python3-lgpio
sudo raspi-config nonint do_spi 0   # reboot afterward; /dev/spidev0.0 should appear
```

### 3. Set up readsb, the ADS-B decoder

Debian has a `readsb` package, but it is built **without RTL-SDR support** ("SDR type not recognized"). Install the package to get its service and `/etc/default/readsb`, then replace the program with one built from wiedehopf's source.

```bash
sudo apt-get -y install readsb rtl-sdr build-essential librtlsdr-dev libusb-1.0-0-dev \
    pkg-config zlib1g-dev libzstd-dev libncurses-dev
git clone --depth 1 https://github.com/wiedehopf/readsb.git ~/readsb-src
cd ~/readsb-src && make -j4 RTLSDR=yes
sudo systemctl stop readsb
sudo install -m 755 readsb /usr/bin/readsb
sudo apt-mark hold readsb            # keep apt from putting the old build back
```

Give readsb access to the USB stick. Linux otherwise claims the dongle as a TV tuner ("Permission denied").

```bash
printf "blacklist dvb_usb_rtl28xxu\nblacklist rtl2832\nblacklist rtl2830\n" | \
    sudo tee /etc/modprobe.d/blacklist-rtlsdr.conf
sudo usermod -aG plugdev readsb
sudo reboot
```

To check it, run `systemctl is-active readsb`. The receiver writes `/run/readsb/aircraft.json`.

**Set a fixed gain.** Out of the box the receiver uses automatic gain (`--gain -10` in `/etc/default/readsb`). With the FlightStick's built-in amplifier, that overloaded it: about 45% of messages arrived at near-full strength, which drowns out distant planes. A fixed gain works better:

```bash
sudo sed -i 's/--gain -10/--gain 43.9/' /etc/default/readsb
sudo systemctl restart readsb
```

The rule of thumb is the highest gain that keeps "strong signals" under 5% of accepted messages. Check this in `/run/readsb/stats.json` under `last1min` → `local`. The R820T tuner accepts these steps: 25.4, 29.7, 33.8, 38.6, 43.9, 49.6.

**If it hears only a few planes at any gain**, the antenna is the likely problem:
- Use the **1090 MHz** antenna (bundles often include a 978 MHz one too).
- Check the SMA connectors are fully screwed in.
- Put the antenna upright at a window, as high as possible and away from metal.

A working setup near a city hears dozens of aircraft and reaches 50 miles or more.

### 4. Set up the 7" touch LCD

Edit `/boot/firmware/cmdline.txt` (it's a single line) and add to the end of it:

```
video=HDMI-A-1:1024x600@60 vt.global_cursor_default=0 consoleblank=0 logo.nologo
```

That fixes the resolution, hides the text cursor and stops the screen blanking. Then free the screen from the login console, install the fonts the cards use, and give the app access to the screen and touch panel:

```bash
sudo systemctl disable getty@tty1
sudo apt-get -y install fonts-inter fonts-roboto-unhinted fonts-jetbrains-mono python3-qrcode
sudo usermod -aG video,input admin
sudo reboot
```

### 4b. (Only for an e-ink panel) Install the Waveshare driver

Copy three files from Waveshare's official repo (`waveshareteam/e-Paper`, `RaspberryPi_JetsonNano/python/lib/waveshare_epd/`) into `~/waveshare/waveshare_epd/`:

- `__init__.py`
- `epdconfig.py`
- `epd7in3e.py`

The HAT's interface switch stays on **0** (4-line SPI). The first color refresh or two on a new panel may come out as black-and-white stripes. That's expected, and the following refreshes show full color.

### 5. Install the flight board app

From your computer, copy the project over (leave out `.git`, `out`, `.venv` and `config.toml`):

```bash
rsync -a --exclude .git --exclude out --exclude .venv --exclude __pycache__ \
    --exclude '*.egg-info' --exclude config.toml ./ admin@flighttracker.local:flightboard/
```

On the Pi:

```bash
cd ~/flightboard
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e .
cp config.example.toml config.toml
```

Edit `config.toml`:

- `[source]`: `kind = "readsb"`
- `[display]`: `backend = "lcd"` and `panel = "lcd_hdmi"` for the touch LCD (or `backend = "waveshare"`, a Waveshare `panel` and `driver_dir = "~/waveshare"` for e-ink)
- `[location]`: `lat` and `lon` of the home the board measures "overhead" from. You can also set this later from the setup page by address or ZIP code

To test it, run `.venv/bin/flightboard --once --sample`. The sample card should appear on the screen (e-ink takes about 30 s).

### 6. Run it at boot

Save this as `/etc/systemd/system/flightboard.service`:

```ini
[Unit]
Description=Flight board
After=network-online.target readsb.service
Wants=network-online.target

[Service]
User=admin
WorkingDirectory=/home/admin/flightboard
ExecStart=/home/admin/flightboard/.venv/bin/flightboard
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Then enable it:

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now flightboard
```

To read its log, run `journalctl -u flightboard -f`. To update the app later, rsync again and run `sudo systemctl restart flightboard`.

### 7. Setup page and Wi-Fi fallback

Two more services run as root:

- **`flightboard-setup`** serves the setup page on port 80, at `http://flighttracker.local`. There's no login. It changes only the location (by address, ZIP code or coordinates), the radius, quiet hours and Wi-Fi. Saving rewrites `config.toml` in place and restarts the board.
  - Addresses are looked up with OpenStreetMap's free Nominatim service.
- **`flightboard-wifi`** checks the connection every 30 s. If the Pi has been offline for 2 minutes, it scans for networks and opens an open hotspot called `FlightBoard-Setup`. The board then shows a "Wi-Fi setup" card with steps and a QR code for joining.
  - On the hotspot, the setup page is at `http://10.42.0.1`. Picking a network there ends the hotspot. If joining fails, the hotspot comes back.
  - Every 15 min it drops the hotspot to retry known networks, in case the router was only down.
- The "Clear skies" card has a small **Settings** QR code that links to the setup page.

Both services use the same unit layout as `flightboard.service`, without `User=`:

- `flightboard-setup` runs `.venv/bin/flightboard-setup --config /home/admin/flightboard/config.toml`.
- `flightboard-wifi` runs `.venv/bin/flightboard-wifi` and needs `After=NetworkManager.service`.

They also need `sudo apt-get install python3-qrcode`.

Imager's Wi-Fi setting didn't stick on this build; the radio was soft-blocked. `flightboard-wifi` runs `nmcli radio wifi on` at start, so Wi-Fi works either way.

### 8. Bluetooth Wi-Fi setup (BerryLan)

This is a second way to set up Wi-Fi, next to the `FlightBoard-Setup` hotspot. The Pi 4's built-in Bluetooth is enough, so no extra hardware is needed. The owner installs the free **BerryLan** app (iOS or Android), picks **Flights**, then picks their network and types its password. The daemon, `nymea-networkmanager`, drives NetworkManager directly.

```bash
sudo install -d -m 755 /etc/apt/keyrings
sudo curl -fsSL https://repository.nymea.io/repository.gpg -o /etc/apt/keyrings/nymea.gpg
echo "deb [signed-by=/etc/apt/keyrings/nymea.gpg] http://repository.nymea.io $(lsb_release -s -c) main" | \
    sudo tee /etc/apt/sources.list.d/nymea.list
sudo apt-get update && sudo apt-get install nymea-networkmanager
sudo systemctl add-wants multi-user.target nymea-networkmanager.service
sudo rfkill unblock bluetooth
```

- Use `repository.gpg`, not the `nymea.gpg` that BerryLan's README names. Both hold the same key (fingerprint `B1C8 9C2A E70D 2FC8 27DF 0BFF 457A 6EE4 A1A1 9ED6`), but only `repository.gpg` carries the SHA-256 self-signature that Debian 13 "trixie" requires. With the old file, `apt-get update` fails with "Signing key … is not bound … SHA1 is not considered secure".
- The package only hooks itself into `graphical.target`, which Pi OS Lite never reaches; `add-wants multi-user.target` makes it start at boot.
- BerryLan's README says to disable `dhcpcd`. Current Pi OS doesn't use it, so skip that step.

**Config:** copy the packaged defaults to `/var/lib/nymea/nymea-networkmanager.conf` (`sudo mkdir -p /var/lib/nymea && sudo cp /usr/share/nymea/defaults/nymea-networkmanager.conf /var/lib/nymea/`). Then set:

- `Mode=offline`: Bluetooth setup turns on only while the Pi has no network, so nobody nearby can change the Wi-Fi while the board is online.
- `AdvertiseName=Flights`: the name the app lists. It can be at most 8 characters; `ForceFullName` would make it longer but stops the app from finding the board. This must match `BERRYLAN_NAME` in `wifi.py`.

To apply it, run `sudo systemctl restart nymea-networkmanager`.

**How the two ways fit together:** the Wi-Fi setup card mentions BerryLan only when `nymea-networkmanager` is installed. If BerryLan joins a network while the hotspot is up, `flightboard-wifi` sees the connection within 30 s, drops the hotspot and the board goes back to flights.

**Status:** installed and running on Debian 13 (nymea-networkmanager 1.16.2), with Bluetooth on. A phone test of joining Wi-Fi through the app is still to do.

**Check on the Pi:**
- Does BerryLan still see the board while the hotspot is up? `Mode=offline` treats "not connected to any LAN" as offline, and an access point might count as connected.
- If it doesn't, the hotspot is still there, so that's acceptable. `Mode=always` would fix it, but it lets anyone in Bluetooth range change the Wi-Fi at any time, so avoid it.
