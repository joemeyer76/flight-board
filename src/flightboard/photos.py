"""Private, bounded local derivatives. No network calls from the frame renderer."""

import hashlib
import io
import math
import os
import random
import tempfile
import threading
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from . import render as r

ROOT = Path(os.environ.get("FLIGHTBOARD_STATE", "~/.local/share/flightboard")).expanduser()
MAX_FILE = 24 * 1024**2
LIMIT = 500
LOCK = threading.RLock()


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def library():
    return ROOT / "album"


def files():
    return sorted(library().glob("*.jpg"), key=lambda p: p.name)


SEALED = b"FBG1"


def _cipher(create=False):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = ROOT / "album.key"
    if create and not key.exists():
        if any(p.name.startswith(("google-", "instagram-")) and _sealed(p) for p in files()):
            raise OSError("Missing album key")
        with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as f:
            try:
                f.write(AESGCM.generate_key(bit_length=256))
                f.flush()
                os.fsync(f.fileno())
                os.link(f.name, key)
            except FileExistsError:
                pass
            finally:
                Path(f.name).unlink(missing_ok=True)
    raw = key.read_bytes()
    if len(raw) != 32 or key.stat().st_mode & 0o077:
        raise OSError("Check album key permissions")
    return AESGCM(raw)


def _sealed(path):
    with path.open("rb") as f:
        return f.read(len(SEALED)) == SEALED


def _seal(path, content):
    nonce = os.urandom(12)
    return SEALED + nonce + _cipher(True).encrypt(nonce, content, path.name.encode())


def read_photo(path):
    content = path.read_bytes()
    if not content.startswith(SEALED):
        return content
    from cryptography.exceptions import InvalidTag

    try:
        return _cipher().decrypt(content[4:16], content[16:], path.name.encode())
    except (InvalidTag, ValueError) as exc:
        raise OSError("Damaged encrypted photo") from exc


def protect_imports():
    """Offline migration. Verify each encrypted copy before atomic replacement."""
    with LOCK:
        for path in library().glob("google-*.jpg"):
            raw = path.read_bytes()
            if raw.startswith(SEALED):
                read_photo(path)
                continue
            with Image.open(io.BytesIO(raw)) as image:
                image.verify()
            sealed = _seal(path, raw)
            if _cipher().decrypt(sealed[4:16], sealed[16:], path.name.encode()) != raw:
                raise OSError("Migration verification failed")
            old = path.stat()
            atomic(path, sealed)
            os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))


def store(data, source="local"):
    if len(data) > MAX_FILE:
        raise ValueError("Use a photo smaller than 24 MB.")
    with LOCK:
        ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
        except ImportError:
            pass
        try:
            with Image.open(io.BytesIO(data)) as pic:
                if (
                    pic.format not in {"JPEG", "PNG", "WEBP", "HEIF", "AVIF"}
                    or pic.width * pic.height > 50000000
                ):
                    raise ValueError("Unsupported format or more than 50 megapixels.")
                pic.draft("RGB", (1920, 1920))
                pic.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
                image = ImageOps.exif_transpose(pic).convert("RGB")
                image.info.clear()
        except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
            raise ValueError("Cannot read this picture. Try a JPEG or PNG.") from exc
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=89)
        content = buf.getvalue()
        key = source + "-" + hashlib.sha256(content).hexdigest()[:32]
        path = library() / (key + ".jpg")
        if not path.exists():
            items = files()
            if (
                len(items) >= LIMIT
                or sum(p.stat().st_size for p in items) + len(content) > 512 * 1024**2
            ):
                raise ValueError("Album full. Remove a picture first.")
            atomic(path, _seal(path, content) if source in ("google", "instagram") else content)
        return path.name


def erase(name):
    with LOCK:
        for path in files():
            if name in (path.name, "all"):
                path.unlink(missing_ok=True)


def background(path, size, fit):
    with Image.open(io.BytesIO(read_photo(path))) as im:
        pic = im.convert("RGB")
    if fit == "fill":
        return ImageOps.fit(pic, size, Image.Resampling.LANCZOS)
    cover = ImageOps.fit(pic, (128, 75)).filter(ImageFilter.GaussianBlur(6))
    result = Image.blend(cover.resize(size), Image.new("RGB", size), 0.44)
    pic = ImageOps.contain(pic, size, Image.Resampling.LANCZOS)
    result.paste(pic, tuple((a - b) // 2 for a, b in zip(size, pic.size)))
    return result


def frame(path, size, opts, when, weather="", controls=False, paused=False, offline=False):
    image = background(path, size, opts.get("fit", "fill"))
    w, h = size
    d = ImageDraw.Draw(image, "RGBA")
    overlay = opts.get("overlay", "clock")
    if overlay != "none":
        for y in range(h - 200, h):
            d.line((0, y, w, y), fill=(2, 16, 35, int(195 * ((y - h + 200) / 200) ** 1.5)))
        d.text((35, h - 67), r._clock(when), font=r._font(62, True), fill="white", anchor="ls")
        d.text((38, h - 28), when.strftime("%A, %B %-d"), font=r._font(24), fill="white", anchor="ls")
        if overlay == "weather" and weather:
            d.text(
                (w - 35, h - 30),
                weather,
                font=r._fit(d, weather, w * 0.47, 28, 14),
                fill="white",
                anchor="rs",
            )
    if offline:
        d.rounded_rectangle((18, 17, 255, 60), 12, fill=(12, 26, 49, 220))
        d.text((136, 39), "Flight data offline", font=r._font(21, True), fill="white", anchor="mm")
    if controls or paused:
        d.rounded_rectangle((w * 0.12, h * 0.40, w * 0.88, h * 0.60), 24, fill=(8, 24, 50, 224))
        for i, name in enumerate(("Previous", "Resume" if paused else "Pause", "Next", "Hide")):
            d.text(
                (w * (0.215 + 0.19 * i), h * 0.50),
                name,
                font=r._font(25, True),
                fill="white",
                anchor="mm",
            )
    return image


class Album:
    def __init__(self):
        self.current = None
        self.until = self.controls = 0
        self.paused = False
        self.hidden = set()
        self.move = 0

    def tap(self, x, y, now):
        if (self.controls > now or self.paused) and 0.4 <= y <= 0.6 and 0.12 <= x < 0.88:
            index = int((x - 0.12) / 0.19)
            if index == 1:
                self.paused = not self.paused
            elif index == 3:
                self.hidden.add(self.current)
            else:
                self.move = -1 if index == 0 else 1
            self.until = 0
        self.controls = now + 5

    def select(self, now, opts):
        try:
            items = sorted(
                (p for p in files() if p not in self.hidden), key=lambda p: p.stat().st_mtime_ns
            )
        except OSError:
            return None
        if not items:
            return None
        seconds = max(5, int(opts.get("seconds", 30)))
        if self.current not in items:
            self.current = random.choice(items) if opts.get("shuffle") else items[0]
            self.until = now + seconds
        elif self.move or (self.until and now >= self.until and not self.paused):
            if opts.get("shuffle") and not self.move and len(items) > 1:
                self.current = random.choice([p for p in items if p != self.current])
            else:
                self.current = items[(items.index(self.current) + (self.move or 1)) % len(items)]
            self.until = now + seconds
        if not self.until:
            self.until = now + seconds
        self.move = 0
        return self.current


def analog(size, when, line):
    w, h = size
    image = Image.new("RGB", size, "#0c203a")
    d = ImageDraw.Draw(image)
    x, y = w // 2, h // 2

    def point(n, length):
        a = n * math.pi / 30
        return x + length * math.sin(a), y - length * math.cos(a)

    for n in range(60):
        d.line(
            [point(n, 225 if n % 5 else 209), point(n, 234)], fill="#abc4db", width=3 if n % 5 else 6
        )
    for i in range(1, 13):
        d.text(point(i * 5, 178), str(i), font=r._font(31, True), fill="white", anchor="mm")
    d.line([(x, y), point(when.hour * 5 + when.minute / 12, 103)], fill="white", width=13)
    d.line([(x, y), point(when.minute, 151)], fill="#ffcf36", width=7)
    d.ellipse((x - 11, y - 11, x + 11, y + 11), fill="#ffcf36")
    caption = when.strftime("%A, %B %-d") + ("    /    " + line if line else "")
    d.text((x, h - 28), caption, font=r._fit(d, caption, w - 50, 24, 14), fill="white", anchor="mm")
    return image
