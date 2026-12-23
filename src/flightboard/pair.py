"""Pair on demand. A browser can request a challenge but never read the PIN."""

import json
import secrets
import time

from . import photos


def challenge(create=False):
    path = photos.ROOT / "pair.json"
    try:
        data = json.loads(path.read_bytes())
        if data["expires"] > time.time():
            return data["code"]
    except (OSError, ValueError, KeyError):
        pass
    if create:
        code = f"{secrets.randbelow(1000000):06}"
        photos.atomic(path, json.dumps(dict(code=code, expires=time.time() + 120)).encode())
        return code
    return ""


def clear():
    (photos.ROOT / "pair.json").unlink(missing_ok=True)


def card(panel, url, code):
    from . import render as r

    img, d, u = r._canvas(panel)
    w, h = img.size
    bg = panel.nearest(r.BLUE) if not panel.full_color else "#102642"
    d.rectangle((0, 0, w, h), fill=bg)
    local = url.startswith(("http://localhost:", "http://127.0.0.1:"))
    if not local:
        r._qr(img, url, (w - 0.8 * h, 0.12 * h, w - 0.08 * h, 0.84 * h))
    width = w * 0.9 if local else w - 0.95 * h
    for y, text, size in [
        (0.15, "FLIGHT BOARD   /   SETUP", 26),
        (0.36, "Enter this code on your Mac" if local else "Enter this code on your phone", 30),
        (0.55, code[:3] + "  " + code[3:], 94),
        (0.74, url, 26),
        (0.85, "Code expires in two minutes", 22),
    ]:
        d.text(
            (0.05 * w, h * y),
            text,
            font=r._fit(d, text, width, size * u, 12, True),
            fill=r.WHITE,
            anchor="lm",
        )
    return img
