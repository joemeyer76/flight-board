# Photo Frame and paired setup

This update changes the setup service. Update both services together before using the phone dashboard. The earlier printed guide's HTTP address and open Wi-Fi instructions are obsolete. Existing settings keep normal flight rotation until the owner opts in. No account is needed for phone uploads.

## On the board

Choose the LCD panel and backend in the existing display section of config.toml. Set panel to `lcd_hdmi`, backend to `lcd` and style to `card`. Use an appropriate local polling interval for your receiver. The board uses the existing empty_after_s delay before returning to photos. The example sets 180 seconds. To return sooner, set this to 15. Leave the slow e-ink refresh settings in place on e-ink hardware. Photos require the LCD.

Open the setup URL on a trusted home network. Choose **Show code on board** and enter the six digits within two minutes. Alternatively tap the settings QR area on the summary. A paired browser has full settings and album access for eight hours. Use **System → Unpair this phone** on a shared device. Restarting the setup service invalidates all browser sessions.

1. Choose **Photos → Add photos**. Select one or more photos from the phone's library or Files. iCloud-backed pictures can be selected through the phone. This creates independent local copies.
2. Choose **Photos + flights** to interrupt the album for an overhead aircraft, **Photos only** for a dedicated frame, or **Flight board** for the normal screen rotation. Tap **Save photo settings**. Quiet hours take precedence over automatic display. An empty album falls back to the summary.
3. Fill crops the center. Fit preserves the entire image with a blurred surround. Choose a 5–3600 second interval, shuffle, fades, clock or forecast. Ordered playback uses import time.
4. Tap the photo to show controls. Hide lasts until the album is reset or the process restarts. Remove in the phone dashboard deletes the local copy. A photo still present in a synchronized OneDrive folder can return on the next sync. Erasing the entire album also disconnects OneDrive. Let active imports finish first.
5. Tap a live aircraft for identifiers and heading, swipe up for history and down to return. Swipe sideways between screens. Hold a screen for about a second to pin it for five minutes. Tap Home to end manual browsing. Tap the clock face to switch between digital and analog.

Use **Home** for quiet hours, metric flight readings, time format and LCD brightness. Brightness adjusts the rendered image. It does not control backlight power. **Screens** lets you move screens up in the rotation. **Cloud** provides OneDrive folder and interval controls, Google Photos selection, iCloud device import and Flickr public feed import. On the tracker, tap the gear and choose **Display mode** to switch modes. **System** shows Wi-Fi, receiver file freshness and free space. Most changes take effect on the next display tick. Restart the display after changing hardware or source type manually.

## Installation and upgrade

Keep a copy of the old code, units, config and SQLite files before upgrading an existing Pi. Install the required packages into the project venv. Optional HEIC support uses `pip install -e '.[photos]'`. Without the plugin use JPEG, PNG or WebP. Local derivatives are metadata-stripped JPEGs up to 1920 pixels on a side. Inputs are limited to 24 MiB and 50 megapixels. The album holds up to 500 files or 512 MiB.

Run the display and dashboard as the same unprivileged user. In the examples that user is admin. Both must use the same home directory and have access to the video group. Keep their writable state outside the checkout at ~/.local/share/flightboard or set FLIGHTBOARD_STATE to the same absolute private directory for both. Use a mode 0700 directory. The setup process refuses to run as root. The separate Wi-Fi service uses a group-restricted Unix socket for join requests. Install the privileged service and its Python code in a root-owned environment so a dashboard user cannot modify it.

For LAN access provision a trusted TLS certificate and key with the board hostname and fallback IP as subject alternative names. For a household installation, use a private CA trusted by the intended phones. Keep the CA private key off the Pi. Do not bypass browser certificate warnings. Use a certificate chain readable by the service and restrict key access to its user. The default QR destinations are https://flighttracker.local and https://10.42.0.1. Adjust the hostname in Raspberry Pi Imager to match. Never forward the service port to the internet.

Example /etc/systemd/system/flightboard-setup.service

```ini
[Unit]
Description=Paired Flight Board setup
Wants=network-online.target
After=network-online.target
[Service]
User=admin
SupplementaryGroups=video
WorkingDirectory=/home/admin/flightboard
UMask=0077
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
PrivateTmp=true
EnvironmentFile=-/etc/flightboard/photos.env
ExecStart=/home/admin/flightboard/.venv/bin/flightboard-setup --config /home/admin/flightboard/config.toml --bind 0.0.0.0 --port 443 --cert /etc/flightboard/chain.pem --key /etc/flightboard/key.pem
Restart=on-failure
[Install]
WantedBy=multi-user.target
```

Use the root-owned Wi-Fi service only on the Pi. As an administrator, install the built wheel into /opt/flightboard-wifi with a separate root-owned venv. Use a trusted wheel built from the same version.

```sh
sudo python3 -m venv /opt/flightboard-wifi
sudo /opt/flightboard-wifi/bin/pip install /path/to/flightboard-version-py3-none-any.whl
```

Example /etc/systemd/system/flightboard-wifi.service

```ini
[Unit]
Description=Flight Board Wi-Fi watcher
After=NetworkManager.service
[Service]
User=root
WorkingDirectory=/opt/flightboard-wifi
ExecStart=/opt/flightboard-wifi/bin/flightboard-wifi
Restart=on-failure
[Install]
WantedBy=multi-user.target
```

After installing units, run systemctl daemon-reload, enable and restart flightboard, flightboard-setup and flightboard-wifi. If the Pi loses its network, join FlightBoard-Setup with the QR code or temporary password shown on its screen. Open the HTTPS address manually, request the board code and choose a home network. The phone will disconnect when the hotspot stops. Reopen the normal board URL after reconnecting to home Wi-Fi.

For local development only, use `flightboard-setup --config config.toml` on the display computer. It binds to http://127.0.0.1:8443 by default. Use a running board loop to show the code. Local development is separate from LAN setup.

## Optional sources

Set these environment variables for the setup service in /etc/flightboard/photos.env and restart that service. Omit any unused provider.

| Variable | Setup |
| --- | --- |
| FLIGHTBOARD_IMPORT | Absolute path to a trusted mounted USB or NAS directory. Top-level photos are copied once per file revision. Removing the mount leaves copies. The board never writes to the mount. |
| FLIGHTBOARD_MICROSOFT_ID | Public client application ID for personal Microsoft accounts. Enable device flow and delegated Files.ReadWrite.AppFolder plus offline access. Choose Connect OneDrive and enter the code on Microsoft's site. Add pictures directly to the application's folder under Apps. |
| FLIGHTBOARD_GOOGLE_ID | Google web OAuth client ID with the Picker API enabled. Register the exact supported, trusted HTTPS JavaScript origin or a supported localhost development origin. A .local hostname may not qualify. Choose Google Photos, sign in, open the picker and confirm a selection. |

OneDrive checks the folder every five minutes. The permission includes write access. The implementation downloads originals to memory, stores resized copies and never writes back to the folder. The refresh token is a private file, not encrypted at rest. Protect the SD card. Disconnect clears it and the cached OneDrive pictures. Revoke the application separately at the provider if needed. Automatic sync needs a registered Microsoft app and live testing with a personal account. [Device sign-in](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code) · [App folders](https://learn.microsoft.com/en-us/graph/onedrive-sharepoint-appfolder)

Google uses short-lived access for the selected pictures. No Google refresh token is stored. Google account consent and a registered client origin are required. Test projects also require approved test users. Continuous Google library synchronization would require a separate Ambient API partnership. There is no direct iCloud account integration. [Picker sessions](https://developers.google.com/photos/picker/guides/sessions) · [Google partner program](https://developers.google.com/photos/partner-program/overview)

For family contributions without exposing the Pi, point FLIGHTBOARD_IMPORT at a locally mounted shared family folder. Grant relatives access through that folder's provider. It is a one-way import, so remove unwanted pictures from the board too.

## Verification before gifting

Test the actual certificate on each phone, restart with Wi-Fi off, verify the setup QR and PIN, then pair and reconnect. Try a portrait image, one HEIC, multiple files, a failed upload and removal. Check a passing aircraft, screen pin, night clock and receiver disconnection. Check the LCD and e-ink separately. Test each provider with a non-sensitive album before relying on it. Monitor temperature, available memory, touch response and storage over an overnight run.

For rollback, stop all three services, restore the matching checkout, configuration, databases and service definitions together, and restart. The updated history schema adds a registration column. An old build needs its original history database. Keep the new album private if retaining it. Disconnect cloud accounts before removing the new setup service.


### Cloud connections on a Mac

For local testing, keep the dashboard on the Pi loopback address and use an SSH tunnel from the Mac. Register the exact JavaScript origin `http://localhost:8443` for the Google web client. Use `ssh -N -L 127.0.0.1:8443:127.0.0.1:8443 admin@flighttracker.local` and open [Cloud connections](http://localhost:8443/#cloud) on that Mac. The dashboard requires pairing. Set FLIGHTBOARD_SETUP_URL to the same localhost address for the test display. The tunnel does not expose the dashboard to other devices.

OneDrive lists immediate subfolders of the app folder after sign-in. Choose one folder and select 5, 15, 30 or 60 minutes. A successful sync replaces the previous OneDrive cache. An unavailable folder keeps its cached photos.

Flickr imports up to 20 recent public images from a numeric user ID with an optional tag. Use your own images. This is a manual import, without access to private albums. [Flickr public feed](https://www.flickr.com/services/feeds/docs/photos_public/). Google and Flickr copies can be removed independently. iCloud uses the phone's native file picker on a paired HTTPS dashboard.

### Using Google Photos through a Mac

For a board serving HTTPS, add `--localhost-port 8443` to the setup command to share the same album and cloud workers with a loopback listener. On the Mac run `ssh -NT -L 127.0.0.1:8443:127.0.0.1:8443 admin@flighttracker.local`. Register `http://localhost:8443` as the Google client origin and open `http://localhost:8443/#cloud` on that Mac. Pair again after a service restart. Select pictures in the Google picker and finish the selection. Imported pictures remain on the board. OneDrive refreshes its app folder automatically after device sign-in.

### Using Google Photos from a phone

Join the tracker’s Wi-Fi network. Open https://flighttracker.local/#cloud on a phone that trusts the board certificate. If the browser shows a certificate warning, stop. The public site cannot pair your device or configure your local trust settings.

Pair using the touchscreen code, open Cloud → Google Photos, and select Choose from Google Photos. The optional connection window at https://flight.thedreamingtree.com/connect.html works only when launched from the paired tracker. After signing in, return to the tracker tab, open the picker, select photos and tap Done. A new selection is required for future imports. To remove the local copies use Cloud → Google Photos → Remove Google copies.

For a deployment with this exact hostname and a configured public client, enable FLIGHTBOARD_PHONE_PICKER=1 in the dashboard service. Keep both the dashboard and display on a version that supports encrypted imports. The album.key file belongs to its specific album. See [Google review and deployment notes](GOOGLE-REVIEW.md).

### Instagram

For personal profiles, open Cloud → Instagram and choose saved still photos or individual files from an unzipped Instagram export. Only selected files are transferred. Remove Instagram copies deletes this group on the tracker. It leaves the originals intact.

The optional professional login uses the Flight.board business portfolio and the Flight Board photo import configuration. The only configured permission is `instagram_basic`. The configuration requests one Instagram account with a 60-day token limit. Flight Board discards the token after retrieving recent media links. Sign in again to repeat the import. No webhooks or background Instagram sync are used.

The public service uses `deploy/flight/compose.yaml` with `instagram.py` next to the compose file. The directory `/etc/flightboard/instagram` on the host must be accessible to group 10001. Install the app secret as `secret` in that directory, owned by root with group 10001 and mode 0440. Never put it in the web root, the repository, or the device configuration. Preserve the deployed Google client ID when updating the static site.

Register the exact callback `https://flight.thedreamingtree.com/instagram.html`. The public app and configuration IDs in instagram.js must match the Meta configuration. Restrict development testing to app roles and eligible Instagram assets. Verify Meta login and permissions before enabling this for recipients. A business verification and app review are required for access outside the business.

Enable `FLIGHTBOARD_INSTAGRAM=1` in the setup service only after provisioning the callback and key. Pair at https://flighttracker.local/#cloud or the Mac tunnel at http://localhost:8443/#cloud. Choose one professional account. Check the local gallery and confirm the import count and removal on test photos. To disable direct login, unset the flag and restart the setup service. Local imports still work.
