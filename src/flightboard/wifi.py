"""Wi-Fi fallback: if the board can't get online, it opens its own setup network.

Run as root by flightboard-wifi.service. Every 30 s it checks NetworkManager; after
OFFLINE_S without a connection it scans (the radio can't scan well once it's an access
point), saves the list for the setup page, and starts an open hotspot. The board shows
join instructions while the flag file exists. The setup page connects to the chosen
network, which ends the hotspot.

The second way in is Bluetooth: nymea-networkmanager (the BerryLan phone app) runs as
its own service and can join a network at any time, hotspot or not. The loop notices
the new connection and drops the hotspot.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import time
from pathlib import Path

log = logging.getLogger(__name__)

HOTSPOT_SSID = "FlightBoard-Setup"
HOTSPOT_CON = "fb-hotspot"
HOTSPOT_IP = "10.42.0.1"           # NetworkManager's default for shared connections
STATE_DIR = Path("/run/flightboard")
FLAG = STATE_DIR / "hotspot"       # exists while the hotspot is up
NETWORKS = STATE_DIR / "networks.json"
OFFLINE_S = 120
RETRY_S = 15 * 60                  # while in hotspot mode, try known networks again this often
REBOOT_STAMP = Path("/var/lib/flightboard/wifi-reboot")
REBOOT_GAP_S = 6 * 3600            # at most one Wi-Fi rescue reboot this often
TIME_GRACE_S = 120                 # online this long with an unsynced clock → kick time sync
TIME_KICK_GAP_S = 300              # at most one time-sync restart this often
CRASH_SIGNS = ("firmware trap",)
BERRYLAN_NAME = "Flights"          # AdvertiseName in nymea-networkmanager.conf (max 8 chars)


def berrylan_name() -> str | None:
    """The Bluetooth name to show on the setup card, if BerryLan's daemon is installed."""
    return BERRYLAN_NAME if shutil.which("nymea-networkmanager") else None


def _nmcli(*args: str, check: bool = True, timeout: float = 60) -> str:
    r = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip())
    return r.stdout


def online() -> bool:
    """True if any non-hotspot connection is up (Ethernet or Wi-Fi)."""
    out = _nmcli("-t", "-f", "NAME,DEVICE,STATE", "con", "show", "--active", check=False)
    for line in out.splitlines():
        name, dev, state = (line.split(":") + ["", "", ""])[:3]
        if name != HOTSPOT_CON and dev not in ("", "lo") and state == "activated":
            return True
    return False


def current_ssid() -> str | None:
    out = _nmcli("-t", "-f", "ACTIVE,SSID", "dev", "wifi", check=False)
    for line in out.splitlines():
        if line.startswith("yes:"):
            return line[4:] or None
    return None


def scan() -> list[dict]:
    _nmcli("dev", "wifi", "rescan", check=False)
    time.sleep(4)
    out = _nmcli("-t", "-e", "yes", "-f", "SSID,SIGNAL,SECURITY", "dev", "wifi", "list",
                 check=False)
    best: dict[str, dict] = {}
    for line in out.splitlines():
        parts = [p.replace("\\:", ":") for p in _split(line)]
        if len(parts) < 3 or not parts[0] or parts[0] == HOTSPOT_SSID:
            continue
        ssid, sig, sec = parts[0], int(parts[1] or 0), parts[2]
        if ssid not in best or sig > best[ssid]["signal"]:
            best[ssid] = {"ssid": ssid, "signal": sig, "secure": bool(sec and sec != "--")}
    return sorted(best.values(), key=lambda n: -n["signal"])


def _split(line: str) -> list[str]:
    """Split nmcli terse output on unescaped colons."""
    parts, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur += "\\" + ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def saved_networks() -> list[dict]:
    try:
        return json.loads(NETWORKS.read_text())
    except (OSError, ValueError):
        return []


def start_hotspot() -> None:
    nets = scan()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    NETWORKS.write_text(json.dumps(nets))
    _nmcli("con", "delete", HOTSPOT_CON, check=False)
    _nmcli("con", "add", "type", "wifi", "ifname", "wlan0", "con-name", HOTSPOT_CON,
           "autoconnect", "no", "ssid", HOTSPOT_SSID, "mode", "ap",
           "802-11-wireless.band", "bg", "ipv4.method", "shared")
    _nmcli("con", "up", HOTSPOT_CON)
    FLAG.touch()
    log.info("hotspot %s up (%d networks seen)", HOTSPOT_SSID, len(nets))


def stop_hotspot() -> None:
    _nmcli("con", "down", HOTSPOT_CON, check=False)
    FLAG.unlink(missing_ok=True)


def hotspot_active() -> bool:
    return FLAG.exists()


def connect(ssid: str, password: str | None) -> tuple[bool, str]:
    """Join a network (ending the hotspot). Brings the hotspot back if it fails."""
    was_hotspot = hotspot_active()
    stop_hotspot()
    args = ["dev", "wifi", "connect", ssid, "ifname", "wlan0"]
    if password:
        args += ["password", password]
    try:
        _nmcli(*args, timeout=60)
        return True, f"Connected to {ssid}"
    except Exception as e:  # wrong password, out of range…
        log.warning("connect to %s failed: %s", ssid, e)
        if was_hotspot:
            start_hotspot()
        return False, str(e)


def chip_crashes() -> int:
    """How many times this boot the Wi-Fi chip's firmware has crashed (Pi 4 brcmfmac)."""
    r = subprocess.run(["dmesg"], capture_output=True, text=True)
    return sum(1 for line in r.stdout.splitlines()
               if "brcmf" in line and any(sign in line for sign in CRASH_SIGNS))


def rescue_chip() -> None:
    """Reload the Wi-Fi driver; if Wi-Fi still doesn't come back, reboot (rate limited)."""
    log.warning("Wi-Fi chip crashed; reloading the driver")
    subprocess.run(["rmmod", "brcmfmac_wcc"], capture_output=True)
    subprocess.run(["rmmod", "brcmfmac"], capture_output=True)
    time.sleep(2)
    subprocess.run(["modprobe", "brcmfmac"], capture_output=True)
    for _ in range(12):
        time.sleep(5)
        if online():
            log.info("Wi-Fi back after driver reload")
            return
    try:
        last = REBOOT_STAMP.stat().st_mtime
    except OSError:
        last = 0
    if time.time() - last < REBOOT_GAP_S:
        log.error("Wi-Fi still down; rebooted recently, so not rebooting again")
        return
    REBOOT_STAMP.parent.mkdir(parents=True, exist_ok=True)
    REBOOT_STAMP.touch()
    log.error("Wi-Fi still down; rebooting to reset the chip")
    subprocess.run(["systemctl", "reboot"])


def clock_synced() -> bool:
    r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                       capture_output=True, text=True)
    return r.stdout.strip() == "yes"


def needs_time_kick(online_for: float | None, synced: bool, since_kick: float) -> bool:
    """The Pi has no clock battery: it boots with last shutdown's time and relies on
    systemd-timesyncd, which can get stuck if it started before Wi-Fi was up. Restart
    it once the board has been online a while without a synced clock."""
    return (not synced and online_for is not None and online_for >= TIME_GRACE_S
            and since_kick >= TIME_KICK_GAP_S)


def watch() -> None:
    """The fallback loop (flightboard-wifi)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    _nmcli("radio", "wifi", "on", check=False)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    FLAG.unlink(missing_ok=True)
    down_since: float | None = None
    hotspot_since: float | None = None
    online_since: float | None = None      # for the clock check
    last_kick = float("-inf")
    crashes = chip_crashes()
    while True:
        now = time.monotonic()
        # The chip's firmware can crash (seen on the Pi 4 after HDMI changes); a hotspot
        # can't run on a dead chip either, so fix the chip first.
        c = chip_crashes()
        if c > crashes:
            crashes = c
            rescue_chip()
            crashes = chip_crashes()
            down_since = None
            continue
        if hotspot_active() and online():
            # Joined a network some other way (BerryLan over Bluetooth, or Ethernet).
            log.info("online without the setup page; hotspot off")
            stop_hotspot()
            down_since = hotspot_since = None
        elif hotspot_active():
            # Started here or by hand: either way, give people RETRY_S to use it.
            hotspot_since = hotspot_since if hotspot_since is not None else now
            if now - hotspot_since >= RETRY_S:      # maybe the old network came back
                stop_hotspot()
                time.sleep(45)
                if online():
                    log.info("back online; hotspot off")
                    down_since = hotspot_since = None
                else:
                    start_hotspot()
                    hotspot_since = time.monotonic()
        elif online():
            down_since = hotspot_since = None
            online_since = online_since if online_since is not None else now
            try:
                if needs_time_kick(now - online_since, clock_synced(), now - last_kick):
                    log.warning("clock still not synced after %ds online; restarting time sync",
                                now - online_since)
                    subprocess.run(["systemctl", "restart", "systemd-timesyncd"],
                                   capture_output=True)
                    last_kick = now
            except OSError as e:
                log.warning("clock check failed: %s", e)
        else:
            online_since = None
            down_since = down_since if down_since is not None else now
            if now - down_since >= OFFLINE_S:
                try:
                    start_hotspot()
                    hotspot_since = time.monotonic()
                except Exception as e:
                    log.error("couldn't start hotspot: %s", e)
        time.sleep(30)


if __name__ == "__main__":
    watch()
