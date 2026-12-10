"""The illustrated aircraft pack (data/aircraft): pick the picture for a plane.

The pack's manifest.json says how to choose, most specific first:
1. A registration override (a special paint on one airframe), if its type still matches.
2. Type + painted airline, e.g. "A21N|DAL|standard". The airline comes from the callsign
   prefix, so regional callsigns (SKW, RPA, ENY...) never match a mainline paint.
3. The type's unbranded picture.
4. Nothing: the caller falls back to the generated drawing (art.plane).
Another airline's picture is never used as a stand-in.

Every image is 439 px wide with the model name drawn in a bar underneath. The bar is
erased on load (the card already shows the name), and pictures are only ever scaled
down, never up.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path

from PIL import Image

PACK = Path(__file__).parent / "data" / "aircraft"


@functools.lru_cache(maxsize=1)
def _manifest() -> dict:
    try:
        return json.loads((PACK / "manifest.json").read_text())
    except (OSError, ValueError):
        return {}


def pick(type_code: str | None, callsign: str | None = None,
         registration: str | None = None) -> str | None:
    """The pack-relative path of the best picture, or None if the pack has nothing for it."""
    m = _manifest()
    t = (type_code or "").strip().upper()
    if not t:
        return None
    reg = (registration or "").strip().upper()
    over = m.get("registration_overrides", {}).get(reg) if reg else None
    if over and over.get("type") == t:
        return over["path"]
    prefix = (callsign or "")[:3].upper()
    if prefix.isalpha():
        path = m.get("airline_by_type_and_brand", {}).get(f"{t}|{prefix}|standard")
        if path:
            return path
    return m.get("type_default", {}).get(t)


def strip_label(pic: Image.Image) -> Image.Image:
    """Erase the model-name bar drawn under the plane; the card prints the name itself.

    The bar is a solid rounded rectangle at the bottom. Find its width a few rows above its
    lowest row, then walk up while that span stays fully opaque. Only the bar's own box is
    cleared, so wheels that hang down beside it stay whole.
    """
    a = pic.getchannel("A").point(lambda v: 255 if v > 128 else 0)
    box = a.getbbox()
    if not box:
        return pic
    bot = box[3] - 1
    span = a.crop((0, bot - 12, pic.width, bot - 6)).getbbox()
    if not span or bot < 30:
        return pic
    lx0, lx1 = span[0], span[2]
    corner = 10
    top = bot - 6
    while top > 0 and a.crop((lx0 + corner, top - 1, lx1 - corner, top)).getextrema()[0] == 255:
        top -= 1
    if not 12 <= bot - top <= 45:   # not a label-sized bar: leave the picture alone
        return pic
    out = pic.copy()   # clear the bar and its soft glow, down to the bottom edge
    out.paste((0, 0, 0, 0), (max(0, lx0 - 5), max(0, top - 4), min(pic.width, lx1 + 5),
                             pic.height))
    alpha = out.getchannel("A")
    solid = alpha.point(lambda v: 255 if v > 24 else 0).getbbox()   # ignore faint haze
    return out.crop(solid or (0, 0, pic.width, pic.height))


@functools.lru_cache(maxsize=24)
def _load(path: str) -> Image.Image:
    return strip_label(Image.open(PACK / path).convert("RGBA"))


@functools.lru_cache(maxsize=24)
def image(path: str, max_w: int, max_h: int) -> Image.Image | None:
    """The picture scaled to fit max_w x max_h (down only); None if the file won't load."""
    try:
        pic = _load(path)
    except OSError:
        return None
    s = min(1.0, max_w / pic.width, max_h / pic.height)
    if s < 1.0:
        pic = pic.resize((max(1, round(pic.width * s)), max(1, round(pic.height * s))),
                         Image.Resampling.LANCZOS)
    return pic
