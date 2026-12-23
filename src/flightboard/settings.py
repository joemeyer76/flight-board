"""Change config.toml from the setup page, and turn an address into coordinates.

The writer edits values in place (keeping comments and layout) rather than
re-serializing the file, since the standard library can read TOML but not write it.
"""

from __future__ import annotations

import tomllib
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

# OpenStreetMap's free geocoder. Its policy asks for an identifying User-Agent and at
# most one request a second, which a hand-typed setup form never gets near.
NOMINATIM = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "flightboard/0.1 (home e-ink flight display)"


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)  # a JSON string is a valid TOML basic string


def update(path: Path, changes: dict[str, dict[str, object]]) -> None:
    """Set [section] key = value for each change, adding keys/sections that are missing."""
    import fcntl
    import os

    # The touchscreen and setup server run separately. Lock the parent across the
    # read and replace, since the config file itself changes inode on every save.
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        _update(path, changes)
    finally:
        os.close(directory)


def _update(path: Path, changes: dict[str, dict[str, object]]) -> None:
    text = path.read_text()
    for section, values in changes.items():
        m = re.search(rf"^\[{re.escape(section)}\][^\n]*\n", text, re.M)
        if not m:
            text = text.rstrip("\n") + f"\n\n[{section}]\n"
            m = re.search(rf"^\[{re.escape(section)}\][^\n]*\n", text, re.M)
        start = m.end()
        nxt = re.search(r"^\[", text[start:], re.M)
        end = start + nxt.start() if nxt else len(text)
        body = text[start:end]
        for key, v in values.items():
            line = f"{key} = {_toml_value(v)}"
            pat = re.compile(rf'^{re.escape(key)}[ 	]*=[ 	]*("(?:[^"\\]|\\.)*"|[^#\n]*?)([ 	]*#.*)?$', re.M)
            if pat.search(body):
                body = pat.sub(lambda mm: line + (mm.group(2) or ""), body, count=1)
            else:
                body = line + "\n" + body
        text = text[:start] + body + text[end:]
    tomllib.loads(text)
    _write_safely(path, text)


def _write_safely(path: Path, text: str) -> None:
    """Write via a temp file and rename, so a power cut leaves the old or new file, never half."""
    import os

    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    st = path.stat() if path.exists() else None
    os.replace(tmp, path)
    if st is not None:
        try:
            os.chown(path, st.st_uid, st.st_gid)  # the setup page runs as root
        except PermissionError:
            pass
    dfd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def geocode(query: str, timeout: float = 10) -> tuple[float, float, str] | None:
    """(lat, lon, display name) for an address or ZIP code, or None if not found."""
    url = NOMINATIM + "?" + urllib.parse.urlencode(
        {"q": query, "format": "json", "limit": 1, "countrycodes": "us"})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        hits = json.load(r)
    if not hits:
        return None
    h = hits[0]
    return float(h["lat"]), float(h["lon"]), h.get("display_name", query)
