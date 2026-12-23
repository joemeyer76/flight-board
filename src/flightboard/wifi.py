"""Wi-Fi fallback: if the board can't get online, it opens its own setup network.

Run as root by flightboard-wifi.service. Every 30 s it checks NetworkManager; after
OFFLINE_S without a connection it scans (the radio can't scan well once it's an access
point), saves the list for the setup page, and starts an protected hotspot. The board shows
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
HOTSPOT_IP = "10.42.0.1"  # NetworkManager's default for shared connections
STATE_DIR = Path("/run/flightboard")
FLAG = STATE_DIR / "hotspot"  # exists while the hotspot is up
NETWORKS = STATE_DIR / "networks.json"
OFFLINE_S = 120
RETRY_S = 15 * 60  # while in hotspot mode, try known networks again this often
REBOOT_STAMP = Path("/var/lib/flightboard/wifi-reboot")
REBOOT_GAP_S = 6 * 3600  # at most one Wi-Fi rescue reboot this often
TIME_GRACE_S = 120  # online this long with an unsynced clock → kick time sync
TIME_KICK_GAP_S = 300  # at most one time-sync restart this often
CRASH_SIGNS = ("firmware trap",)
BERRYLAN_NAME = "Flights"  # AdvertiseName in nymea-networkmanager.conf (max 8 chars)


def berrylan_name() -> str | None:
    """The Bluetooth name to show on the setup card, if BerryLan's daemon is installed."""
    return BERRYLAN_NAME if shutil.which("nymea-networkmanager") else None


def _nmcli(*args: str, check: bool = True, timeout: float = 60) -> str:
    try:
        r = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError("NetworkManager timed out") from None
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
    out = _nmcli("-t", "-e", "yes", "-f", "ACTIVE,SSID", "dev", "wifi", "list",
                 "ifname", "wlan0", "--rescan", "no", check=False, timeout=8)
    for line in out.splitlines():
        if line.startswith("yes:"):
            return _unescape(line[4:]) or None
    return None


def scan(rescan=True) -> list[dict]:
    if rescan:
        _nmcli("dev", "wifi", "rescan", check=False)
        time.sleep(4)
    out = _nmcli("-t", "-e", "yes", "-f", "SSID,SIGNAL,SECURITY", "dev", "wifi", "list", check=False)
    best: dict[str, dict] = {}
    for line in out.splitlines():
        parts = [_unescape(p) for p in _split(line)]
        if len(parts) < 3 or not parts[0] or parts[0] == HOTSPOT_SSID:
            continue
        ssid, sig, sec = parts[0], int(parts[1] or 0), parts[2]
        if ssid not in best or sig > best[ssid]["signal"]:
            best[ssid] = {
                "ssid": ssid, "signal": sig, "secure": bool(sec and sec != "--"), "security": sec,
            }
    return sorted(best.values(), key=lambda n: -n["signal"])


def _unescape(value: str) -> str:
    return value.replace(r"\:", ":").replace(chr(92) * 2, chr(92))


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


def hotspot_key():
    try:
        return (STATE_DIR / "key").read_text().strip()
    except OSError:
        return ""


def start_hotspot() -> None:
    nets = scan()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    import grp
    import os
    import secrets

    key = secrets.token_hex(6)
    secret = STATE_DIR / "key"
    secret.unlink(missing_ok=True)
    with open(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640), "w") as out:
        out.write(key)
        os.fchown(out.fileno(), -1, grp.getgrnam("video").gr_gid)
    NETWORKS.write_text(json.dumps(nets))
    _nmcli("con", "delete", HOTSPOT_CON, check=False)
    _nmcli(
        "con",
        "add",
        "type",
        "wifi",
        "ifname",
        "wlan0",
        "con-name",
        HOTSPOT_CON,
        "autoconnect",
        "no",
        "ssid",
        HOTSPOT_SSID,
        "mode",
        "ap",
        "802-11-wireless.band",
        "bg",
        "ipv4.method",
        "shared",
        "wifi-sec.key-mgmt",
        "wpa-psk",
        "wifi-sec.psk",
        key,
    )
    _nmcli("con", "up", HOTSPOT_CON)
    FLAG.touch()
    log.info("hotspot %s up (%d networks seen)", HOTSPOT_SSID, len(nets))


def stop_hotspot() -> None:
    _nmcli("con", "down", HOTSPOT_CON, check=False)
    FLAG.unlink(missing_ok=True)
    (STATE_DIR / "key").unlink(missing_ok=True)


def hotspot_active() -> bool:
    return FLAG.exists()


def _join_command(args: list[str], password: str | None) -> None:
    """Keep the join secret out of argv, environment, output and exception text."""
    options = ["--ask"] if password else []
    # nmcli's --ask secret agent reads its password from stdin. Do not use the
    # command's positional password option or preserve even captured output.
    kwargs = {"input": password + "\n"} if password else {"stdin": subprocess.DEVNULL}
    try:
        result = subprocess.run(
            ["nmcli", *options, *args], **kwargs, text=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("NetworkManager join failed") from None
    if result.returncode != 0:
        raise RuntimeError("NetworkManager join failed")


def _joined(ssid: str) -> bool:
    """An Ethernet connection alone is not evidence of a successful Wi-Fi join."""
    state = _nmcli("-g", "GENERAL.STATE", "dev", "show", "wlan0", check=False, timeout=8)
    return state.strip().split(maxsplit=1)[:1] == ["100"] and current_ssid() == ssid


def connect(ssid: str, password: str | None, *, hidden: bool = False) -> tuple[bool, str]:
    """Join and verify wlan0; restore the setup hotspot if an attempted join fails."""
    was_hotspot = hotspot_active()
    try:
        _join_fields([ssid, password, hidden])
        stop_hotspot()
        args = ["dev", "wifi", "connect", ssid, "ifname", "wlan0"]
        if hidden:
            args += ["hidden", "yes"]
        _join_command(args, password)
        if _joined(ssid):
            return True, f"Connected to {ssid}"
    except (OSError, RuntimeError, ValueError):
        pass
    log.warning("Wi-Fi join failed")
    if was_hotspot:
        try:
            start_hotspot()
        except (OSError, RuntimeError, ValueError):
            log.warning("Could not restore the Wi-Fi setup hotspot")
    return False, "Wi-Fi join failed"


def chip_crashes() -> int:
    """How many times this boot the Wi-Fi chip's firmware has crashed (Pi 4 brcmfmac)."""
    r = subprocess.run(["dmesg"], capture_output=True, text=True)
    return sum(
        1
        for line in r.stdout.splitlines()
        if "brcmf" in line and any(sign in line for sign in CRASH_SIGNS)
    )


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
    r = subprocess.run(
        ["timedatectl", "show", "-p", "NTPSynchronized", "--value"], capture_output=True, text=True
    )
    return r.stdout.strip() == "yes"


def needs_time_kick(online_for: float | None, synced: bool, since_kick: float) -> bool:
    """The Pi has no clock battery: it boots with last shutdown's time and relies on
    systemd-timesyncd, which can get stuck if it started before Wi-Fi was up. Restart
    it once the board has been online a while without a synced clock."""
    return (
        not synced
        and online_for is not None
        and online_for >= TIME_GRACE_S
        and since_kick >= TIME_KICK_GAP_S
    )


def request_join(ssid, password, *, hidden: bool = False):
    """Only the root Wi-Fi watcher can change NetworkManager connections."""
    import socket

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(85)
        sock.connect(str(STATE_DIR / "join.sock"))
        payload = [ssid, password, True] if hidden else [ssid, password]
        sock.sendall(json.dumps(payload).encode() + b"\n")
        ok = sock.recv(1) == b"1"
        return ok, "Connected to " + ssid if ok else "Wi-Fi join failed"


def _join_fields(payload) -> tuple[str, str | None, bool]:
    """Validate both the original dashboard payload and hidden-SSID requests."""
    if not isinstance(payload, list) or len(payload) not in (2, 3):
        raise ValueError("Invalid Wi-Fi request")
    ssid, password = payload[:2]
    hidden = payload[2] if len(payload) == 3 else False
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32 or chr(0) in ssid:
        raise ValueError("Invalid network name")
    if password is not None and (
        not isinstance(password, str) or len(password) > 128
        or any(ord(c) < 32 or ord(c) == 127 for c in password)
    ):
        raise ValueError("Invalid Wi-Fi password")
    if not isinstance(hidden, bool):
        raise ValueError("Invalid hidden-network flag")
    return ssid, password, hidden


def serve_join():
    import grp
    import os
    import socketserver

    class Join(socketserver.StreamRequestHandler):
        timeout = 5

        def handle(self):
            try:
                payload = json.loads(self.rfile.readline(2048))
                ssid, password, hidden = _join_fields(payload)
                ok, _ = connect(ssid, password, hidden=hidden)
                self.wfile.write(b"1" if ok else b"0")
            except (ValueError, OSError, TypeError, subprocess.SubprocessError):
                log.warning("Unable to join requested Wi-Fi network")

    path = STATE_DIR / "join.sock"
    path.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(path), Join) as server:
        os.chown(path, -1, grp.getgrnam("video").gr_gid)
        path.chmod(0o660)
        server.serve_forever()


def watch() -> None:
    """The fallback loop (flightboard-wifi)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    _nmcli("radio", "wifi", "on", check=False)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    FLAG.unlink(missing_ok=True)
    import threading

    threading.Thread(target=serve_join, daemon=True).start()
    down_since: float | None = None
    hotspot_since: float | None = None
    online_since: float | None = None  # for the clock check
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
            if now - hotspot_since >= RETRY_S:  # maybe the old network came back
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
                    log.warning(
                        "clock still not synced after %ds online; restarting time sync",
                        now - online_since,
                    )
                    subprocess.run(["systemctl", "restart", "systemd-timesyncd"], capture_output=True)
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
