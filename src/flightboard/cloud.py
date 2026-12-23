"""Optional imports. Credentials stay out of config, the browser UI and frame cache."""

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib import error, parse, request

from . import photos

MS = "https://login.microsoftonline.com/consumers/oauth2/v2.0/"
GRAPH = "https://graph.microsoft.com/v1.0/me/drive/special/approot/children"
GOOGLE = "https://photospicker.googleapis.com/v1/"
CLIENT = os.getenv("FLIGHTBOARD_MICROSOFT_ID", "")
GOOGLE_ID = os.getenv("FLIGHTBOARD_GOOGLE_ID", "")
state = {"drive": "Disconnected", "google": "", "picker": "", "code": ""}
lock = threading.RLock()
generation = 0
wake = threading.Event()


def google_origin():
    """The optional LAN name must also be registered in Google Cloud."""
    origin = os.getenv("FLIGHTBOARD_GOOGLE_ORIGIN", "").rstrip("/").lower()
    if not re.fullmatch(
        r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", origin
    ) or origin.endswith((".local", ".localhost", ".internal", ".lan")):
        return ""
    return origin


def google_allowed(origin, peer):
    if origin == "http://localhost:8443":
        return peer == "127.0.0.1"
    if origin == "https://flighttracker.local":
        return bool(google_bridge())
    return bool(origin and origin == google_origin())


def google_bridge():
    return "https://flight.thedreamingtree.com" if os.getenv("FLIGHTBOARD_PHONE_PICKER") == "1" else ""


def fetch(url, token="", data=None, method=None, binary=False):
    if parse.urlsplit(url).scheme != "https":
        raise ValueError("HTTPS required")
    req = request.Request(url, data=data, method=method)
    if token:
        req.add_unredirected_header("Authorization", "Bearer " + token)
    if data == b"{}":
        req.add_header("Content-Type", "application/json")
    with request.urlopen(req, timeout=20) as res:
        raw = res.read(photos.MAX_FILE + 1)
    if len(raw) > photos.MAX_FILE:
        raise ValueError("File too large")
    return raw if binary else json.loads(raw)


def oauth(endpoint, **fields):
    try:
        return fetch(MS + endpoint, data=parse.urlencode(dict(client_id=CLIENT, **fields)).encode())
    except error.HTTPError as exc:
        if exc.code == 400:
            return json.load(exc)
        raise


def token_file():
    return photos.ROOT / "microsoft.refresh"


def disconnect():
    global generation
    with lock:
        generation += 1
        token_file().unlink(missing_ok=True)
        for p in photos.files():
            if p.name.startswith("drive-"):
                photos.erase(p.name)
        state.update(drive="Disconnected", code="", folders=[])
        remember(folder="", driveAt="")
        wake.set()


def verification_url(info):
    url = info["verification_uri"]
    if url.rstrip("/") not in {
        "https://www.microsoft.com/link",
        "https://microsoft.com/link",
        "https://www.microsoft.com/devicelogin",
        "https://microsoft.com/devicelogin",
    }:
        raise ValueError("Unexpected Microsoft sign-in address")
    return url


def authorize():
    global generation
    with lock:
        if not CLIENT or token_file().exists() or state["code"] or state["drive"] == "Requesting code":
            raise ValueError("Check OneDrive configuration and connection.")
        generation += 1
        version = generation
        state["drive"] = "Requesting code"

    def worker():
        try:
            info = oauth("devicecode", scope="Files.ReadWrite.AppFolder offline_access")
            interval = int(info.get("interval", 5))
            end = time.monotonic() + info["expires_in"]
            with lock:
                if version != generation:
                    return
                state.update(
                    code=info["user_code"],
                    verification=verification_url(info),
                    drive="Waiting for sign-in",
                )
            while time.monotonic() < end:
                time.sleep(interval)
                if version != generation:
                    return
                result = oauth(
                    "token",
                    grant_type="urn:ietf:params:oauth:grant-type:device_code",
                    device_code=info["device_code"],
                )
                if result.get("error") == "authorization_pending":
                    continue
                if result.get("error") == "slow_down":
                    interval += 5
                    continue
                with lock:
                    if version == generation:
                        photos.atomic(token_file(), result["refresh_token"].encode())
                        state.update(drive="Connected", code="")
                        wake.set()
                return
        except Exception:
            pass
        with lock:
            if version == generation:
                state.update(drive="Sign-in expired or failed", code="")

    threading.Thread(target=worker, daemon=True).start()


def sync(version, token):
    folder = preferences().get("folder", "")
    url = GRAPH
    folders = []
    root = True
    expected = set()
    existing = {p.name for p in photos.files()}
    while url:
        if parse.urlsplit(url).hostname != "graph.microsoft.com":
            raise ValueError("Invalid page")
        try:
            page = fetch(url, token)
        except error.HTTPError as exc:
            if exc.code != 404 or url != GRAPH:
                raise
            # First use may require provisioning the application folder.
            fetch(GRAPH.removesuffix("/children"), token)
            page = fetch(GRAPH, token)
        for item in page["value"]:
            if version != generation:
                return
            if root and "folder" in item:
                folders.append(item["name"])
            if root and folder:
                continue
            if (
                not item.get("file", {}).get("mimeType", "").startswith("image/")
                or item.get("size", 0) > photos.MAX_FILE
            ):
                continue
            prefix = "drive-" + hashlib.sha256((item["id"] + item["eTag"]).encode()).hexdigest()[:32]
            name = next((n for n in existing if n.startswith(prefix + "-")), None)
            if not name:
                raw = fetch(item["@microsoft.graph.downloadUrl"], binary=True)
                with lock:
                    if version != generation:
                        return
                    try:
                        name = photos.store(raw, prefix)
                    except ValueError as exc:
                        if "Album full" in str(exc):
                            raise
                        continue
            expected.add(name)
        url = page.get("@odata.nextLink")
        if not url and root:
            with lock:
                if generation != version:
                    return
                state["folders"] = sorted(folders)
            if folder:
                if folder not in folders:
                    state["drive"] = "Folder unavailable. Choose another folder."
                    return
                root = False
                url = (
                    GRAPH.removesuffix("/children") + ":/" + parse.quote(folder, safe="") + ":/children"
                )
    with lock:
        if version != generation:
            return
        for name in existing - expected:
            if name.startswith("drive-"):
                photos.erase(name)
        remember(driveAt=timestamp())
        state["drive"] = f"Synced {len(expected)} photos at {time.strftime('%H:%M')}"


def background():
    """Refresh after restart and reconcile only after a complete listing."""
    while True:
        wake.clear()
        version = generation
        if CLIENT and token_file().exists():
            try:
                result = oauth(
                    "token", grant_type="refresh_token", refresh_token=token_file().read_text()
                )
                with lock:
                    if version != generation:
                        continue
                    if result.get("error") == "invalid_grant":
                        disconnect()
                        state["drive"] = "Access expired. Reconnect OneDrive."
                        continue
                    if "refresh_token" in result:
                        photos.atomic(token_file(), result["refresh_token"].encode())
                sync(version, result["access_token"])
            except Exception:
                if generation == version:
                    state["drive"] = "Sync unavailable. Will retry automatically."
        wake.wait(60 * preferences().get("minutes", 5))


def google(token):
    with lock:
        if state.get("googleBusy"):
            raise ValueError("A selection is already in progress.")
        state.update(googleBusy=True, google="Starting picker")

    def worker():
        endpoint = ""
        try:
            session = fetch(GOOGLE + "sessions", token, b"{}")
            endpoint = GOOGLE + "sessions/" + parse.quote(session["id"], safe="")
            state.update(picker=session["pickerUri"], google="Choose your pictures")
            for _ in range(90):
                interval = session.get("pollingConfig", {}).get("pollInterval", "5s")
                time.sleep(max(3, float(interval.rstrip("s"))))
                session = fetch(endpoint, token)
                if session.get("mediaItemsSet"):
                    break
            else:
                raise TimeoutError
            state.update(google="Importing", picker="")
            args = {"sessionId": session["id"]}
            count = 0
            while True:
                page = fetch(GOOGLE + "mediaItems?" + parse.urlencode(args), token)
                for item in page.get("mediaItems", []):
                    if item.get("type") == "PHOTO":
                        url = item["mediaFile"]["baseUrl"] + "=w1920-h1920"
                        photos.store(fetch(url, token, binary=True), "google")
                        count += 1
                if not page.get("nextPageToken"):
                    break
                args["pageToken"] = page["nextPageToken"]
            remember(googleAt=timestamp())
            state["google"] = f"Imported {count} photos"
        except Exception:
            state["google"] = "Import incomplete. Select photos again."
        finally:
            state.update(picker="", googleBusy=False)
            if endpoint:
                try:
                    fetch(endpoint, token, method="DELETE", binary=True)
                except Exception:
                    pass

    threading.Thread(target=worker, daemon=True).start()


def watch_folder():
    """Operator-selected USB or mounted network directory. Copy once, never delete originals."""
    path = Path(os.environ["FLIGHTBOARD_IMPORT"])
    while True:
        try:
            for p in path.iterdir():
                if (
                    p.is_symlink()
                    or not p.is_file()
                    or p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".heic")
                ):
                    continue
                info = p.stat()
                key = hashlib.sha256(f"{p}-{info.st_mtime_ns}-{info.st_size}".encode()).hexdigest()
                marker = photos.ROOT / "imported" / key
                if marker.exists() or info.st_size > photos.MAX_FILE:
                    continue
                try:
                    with p.open("rb") as f:
                        photos.store(f.read(photos.MAX_FILE + 1), "folder")
                    photos.atomic(marker, b"")
                except (ValueError, OSError):
                    continue
        except OSError:
            pass
        time.sleep(60)


def preferences():
    try:
        return json.loads((photos.ROOT / "connections.json").read_bytes())
    except (OSError, ValueError):
        return {}


def remember(**values):
    with lock:
        data = preferences()
        data.update(values)
        photos.atomic(photos.ROOT / "connections.json", json.dumps(data).encode())


def timestamp():
    return time.strftime("%Y-%m-%d %H:%M")


def connections():
    with lock:
        album = photos.files()
        folder = os.getenv("FLIGHTBOARD_IMPORT")
        return dict(
            state,
            connected=token_file().exists(),
            enabled=bool(CLIENT),
            prefs=preferences(),
            mounted=bool(folder and Path(folder).is_dir()),
            configured=bool(folder),
            count=len(album),
            instagramCount=sum(p.name.startswith("instagram-") for p in album),
        )


def update_drive(form):
    global generation
    with lock:
        if not CLIENT or not token_file().exists():
            raise ValueError("Connect OneDrive first.")
        folder = form.get("folder", "")
        if folder and folder not in state.get("folders", []):
            raise ValueError("Choose a folder from the app folder.")
        minutes = int(form.get("minutes", 5))
        if minutes not in (5, 15, 30, 60):
            raise ValueError("Invalid refresh interval.")
        remember(folder=folder, minutes=minutes)
        generation += 1
        state["drive"] = "Sync requested"
        wake.set()


def flickr(user, tag):
    """One-time import from a user's public stream. Never fetch a submitted URL."""
    import re

    if not re.fullmatch(r"[0-9]{1,15}@N[0-9]{2}", user):
        raise ValueError("Use the Flickr user ID, such as 12345678@N01.")
    if len(tag) > 80:
        raise ValueError("Shorten the tag to 80 characters.")
    with lock:
        if state.get("flickrBusy"):
            raise ValueError("An import is already running.")
        state.update(flickrBusy=True, flickr="Reading public feed…")

    def worker():
        count = 0
        try:
            params = dict(id=user, format="json", nojsoncallback="1")
            if tag:
                params["tags"] = tag
            feed = fetch(
                "https://www.flickr.com/services/feeds/photos_public.gne?" + parse.urlencode(params)
            )
            failed = 0
            for item in feed["items"][:20]:
                url = item["media"]["m"]
                if not re.fullmatch(
                    r"https://live[.]staticflickr[.]com/[0-9]+/[0-9]+_[a-zA-Z0-9]+_m[.]jpg", url
                ):
                    failed += 1
                    continue
                try:
                    raw = fetch(url.replace("_m.jpg", ".jpg"), binary=True)
                    photos.store(raw, "flickr")
                    count += 1
                except (OSError, ValueError):
                    failed += 1
            remember(user=user, tag=tag, flickrAt=timestamp())
            state["flickr"] = f"Imported {count} photos" + (f" · {failed} skipped" if failed else "")
        except (OSError, KeyError, TypeError, ValueError):
            state["flickr"] = "Could not read the public feed. Check the user ID and connection."
        finally:
            state["flickrBusy"] = False

    threading.Thread(target=worker, daemon=True).start()


def clear_import(provider):
    if provider not in ("google", "flickr", "instagram"):
        raise ValueError("Unknown import")
    with lock:
        if state.get(provider + "Busy"):
            raise ValueError("Wait for the import to finish.")
        for path in photos.files():
            if path.name.startswith(provider + "-"):
                photos.erase(path.name)
        if provider == "google":
            remember(googleAt="")
        elif provider == "flickr":
            remember(flickrAt="", user="", tag="")
        state[provider] = ""
