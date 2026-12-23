"""Display backends. Everything above this layer just hands over a PIL image."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from PIL import Image

from .config import DisplayConfig
from .panels import Panel


def quantize(img: Image.Image, panel: Panel, dither: bool = False) -> Image.Image:
    """Map an RGB image onto the panel's exact palette (what the e-ink will really show)."""
    pal = Image.new("P", (1, 1))
    flat = [c for rgb in panel.palette for c in rgb]
    flat += flat[:3] * (256 - len(panel.palette))  # pad unused entries with color 0
    pal.putpalette(flat)
    mode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    return img.convert("RGB").quantize(palette=pal, dither=mode).convert("RGB")


class Display(Protocol):
    panel: Panel

    def show(self, img: Image.Image) -> None: ...


class PngDisplay:
    """Dev backend: writes what the panel would show to a PNG."""

    def __init__(self, panel: Panel, path: Path):
        self.panel = panel
        self.path = path

    def show(self, img: Image.Image) -> None:
        if img.size != (self.panel.width, self.panel.height):
            raise ValueError(f"image {img.size} != panel {self.panel.width}x{self.panel.height}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        quantize(img, self.panel).save(self.path)


# Waveshare driver module per panel profile (from waveshareteam/e-Paper, copied to the Pi).
EPD_MODULES = {"waveshare_7in3e": "epd7in3e", "waveshare_10in85g": "epd10in85g"}


class WaveshareDisplay:
    """Real e-ink panel via Waveshare's Python driver. Sleeps the panel between refreshes."""

    def __init__(self, panel: Panel, driver_dir: Path, also_png: Path | None = None):
        import importlib
        import sys

        sys.path.insert(0, str(driver_dir.expanduser()))
        mod = importlib.import_module(f"waveshare_epd.{EPD_MODULES[panel.key]}")
        self.epd = mod.EPD()
        self.panel = panel
        self.png = PngDisplay(panel, also_png) if also_png else None

    def show(self, img: Image.Image, save_png: bool=True) -> None:
        if self.png and save_png:
            self.png.show(img)
        frame = quantize(img, self.panel)
        self.epd.init()
        self.epd.display(self.epd.getbuffer(frame))
        self.epd.sleep()


LED_LIT = (235, 225, 255)   # white text becomes a cool white LED, as on real panels


def led_look(img: Image.Image, out_size: tuple[int, int], columns: int = 192,
             glow: float = 0.5) -> Image.Image:
    """Make any card look like an RGB LED matrix: black background, round glowing dots.

    The card is sampled down to `columns` LEDs across, then each LED is drawn as a dot.
    """
    from PIL import ImageChops, ImageDraw, ImageFilter

    img = img.convert("RGB")
    r, g, b = img.split()
    lo, hi = ImageChops.darker(ImageChops.darker(r, g), b), ImageChops.lighter(
        ImageChops.lighter(r, g), b)
    k = max(3, img.width // 100)              # "large area" scale for the masks below
    out = img.point(lambda v: int(v * 0.4))   # colored blocks: dimmed, like lit LED fills
    white = lo.point(lambda v: 255 if v > 235 else 0)
    # White is "paper" when it fills its surroundings; thin white strokes on a colored
    # band are text, and stay lit.
    paper = white.filter(ImageFilter.BoxBlur(k)).point(
        lambda v: 255 if v > 150 else 0)
    out.paste(LED_LIT, mask=white)
    out.paste((0, 0, 0), mask=ImageChops.multiply(white, paper))
    black = hi.point(lambda v: 255 if v < 40 else 0)
    # Black areas that are thick (the moon's dark side) or reach the edge (header bands)
    # are background and stay unlit; letter strokes are thinner and light up.
    size = (img.width // 26) | 1
    black_fill = black.filter(ImageFilter.MinFilter(size)).filter(ImageFilter.MaxFilter(size))
    edge = Image.new("L", img.size, 0)
    work = black.copy()
    w_, h_ = img.size
    px_ = work.load()
    for x, y in [(x, 0) for x in range(w_)] + [(x, h_ - 1) for x in range(w_)] + \
            [(0, y) for y in range(h_)] + [(w_ - 1, y) for y in range(h_)]:
        if px_[x, y] == 255:
            ImageDraw.floodfill(work, (x, y), 128)
    edge = work.point(lambda v: 255 if v == 128 else 0)
    black_fill = ImageChops.lighter(black_fill, edge)
    out.paste(LED_LIT, mask=black)                                         # black ink → lit
    out.paste((0, 0, 0), mask=ImageChops.multiply(black, black_fill))      # black bands → off
    W, H = out_size
    rows = max(1, round(columns * img.height / img.width))
    small = out.resize((columns, rows), Image.Resampling.BOX)
    pitch = max(2, int(min(W / columns, H / rows)))  # whole pixels: no moiré
    ox, oy = (W - pitch * columns) / 2, (H - pitch * rows) / 2
    canvas = Image.new("RGB", (W, H), (4, 4, 6))
    d = ImageDraw.Draw(canvas)
    rad = pitch * 0.4
    px = small.load()
    for y in range(rows):
        for x in range(columns):
            c = px[x, y]
            cx, cy = ox + (x + 0.5) * pitch, oy + (y + 0.5) * pitch
            d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad],
                      fill=c if sum(c) > 40 else (20, 20, 24))
    if glow:
        halo = small.resize((round(pitch * columns), round(pitch * rows)), Image.Resampling.NEAREST)
        halo = halo.filter(ImageFilter.GaussianBlur(pitch)).point(lambda v: int(v * glow))
        layer = Image.new("RGB", (W, H))
        layer.paste(halo, (round(ox), round(oy)))
        canvas = ImageChops.add(canvas, layer)
    return canvas


def _pixel_aspect(size: tuple[int, int], drm: Path = Path("/sys/class/drm")) -> float:
    """Read the physical width/height of one pixel from the active display's EDID timing."""
    try:
        active = [p for p in drm.glob("card*-HDMI-*") if (p / "enabled").read_text().strip() == "enabled"]
        edid = (active[0] / "edid").read_bytes() if len(active) == 1 else b""
    except OSError:
        return 1.0
    if len(edid) < 128 or not edid.startswith(b"\x00\xff\xff\xff\xff\xff\xff\x00") or sum(edid[:128]) % 256:
        return 1.0
    for offset in range(54, 126, 18):
        timing = edid[offset:offset + 18]
        if timing[:2] == b"\0\0":
            continue
        w = timing[2] + ((timing[4] & 0xf0) << 4)
        h = timing[5] + ((timing[7] & 0xf0) << 4)
        mm_w = timing[12] + ((timing[14] & 0xf0) << 4)
        mm_h = timing[13] + ((timing[14] & 0x0f) << 8)
        if (w, h) == size and mm_w and mm_h:
            return (mm_w * h) / (mm_h * w)
    return 1.0


class FramebufferDisplay:
    """HDMI LCD via the Linux framebuffer (/dev/fb0): no desktop or extra libraries.

    The card is scaled to fill the screen (letterboxed if the shape differs). Writing
    is instant, so there is no flashing; the user running it must be in group 'video'.
    """

    def __init__(self, panel: Panel, fb: Path = Path("/dev/fb0"), also_png: Path | None = None,
                 style: str = "card", led_columns: int = 192):
        self.panel = panel
        self.style = style            # "card" (as drawn) or "led" (LED-matrix look)
        self.led_columns = led_columns
        self.fb = fb
        self.png = PngDisplay(panel, also_png) if also_png else None
        sysfs = Path("/sys/class/graphics") / fb.name
        try:
            w, h = (int(v) for v in (sysfs / "virtual_size").read_text().split(","))
            self.bpp = int((sysfs / "bits_per_pixel").read_text())
            self.stride = int((sysfs / "stride").read_text()) if (sysfs / "stride").exists() \
                else w * self.bpp // 8
        except OSError:  # tests / not a real framebuffer
            w, h, self.bpp = panel.width, panel.height, 32
            self.stride = w * 4
        self.size = (w, h)
        self.pixel_aspect = _pixel_aspect(self.size) if self.style == "card" and sysfs.exists() else 1.0

    def frame_bytes(self, img: Image.Image) -> bytes:
        w, h = self.size
        img = img.convert("RGB")
        if getattr(self,"brightness",100)<100:
            from PIL import ImageEnhance
            img=ImageEnhance.Brightness(img).enhance(self.brightness/100)
        if self.style == "led":
            img = led_look(img, (w, h), self.led_columns)
        if img.size == (w, h):   # drawn at the screen's own size: sharpest, no resize
            canvas = img
        else:
            scale = min(w / img.width, h / img.height)
            sw, sh = round(img.width * scale), round(img.height * scale)
            canvas = Image.new("RGB", (w, h), "black")
            canvas.paste(img.resize((sw, sh), Image.Resampling.LANCZOS),
                         ((w - sw) // 2, (h - sh) // 2))
        if self.bpp == 16:   # RGB565, little-endian: packed with channel ops (fast)
            from PIL import ImageChops

            r, g, b = canvas.split()
            high = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
            low = ImageChops.add(g.point(lambda v: (v & 0x1C) << 3), b.point(lambda v: v >> 3))
            raw = Image.merge("LA", (low, high)).tobytes()
            row = w * 2
        else:                # 32 bpp, stored B,G,R,X
            raw = canvas.tobytes("raw", "BGRX")
            row = w * 4
        if self.stride == row:
            return raw
        pad = b"\0" * (self.stride - row)
        return b"".join(raw[i:i + row] + pad for i in range(0, len(raw), row))

    def show(self, img: Image.Image, save_png: bool = True) -> None:
        if self.png and save_png:   # animation frames skip this (slow, and wears the SD card)
            self.png.show(img)
        data = self.frame_bytes(img)
        with open(self.fb, "r+b" if self.fb.exists() else "wb") as f:
            f.write(data)

    def show_region(self, img: Image.Image, box: tuple[int, int, int, int]) -> None:
        """Write just one rectangle of a full-screen image (for fast animation).

        Only works when the image is already at the screen's size and style is "card".
        """
        if img.size != self.size or self.style != "card":
            self.show(img, save_png=False)
            return
        x0, y0, x1, y1 = box
        part = img.crop(box)
        saved = self.size, self.stride
        self.size, self.stride = part.size, part.width * self.bpp // 8
        try:
            data = self.frame_bytes(part)
        finally:
            self.size, self.stride = saved
        row = (x1 - x0) * self.bpp // 8
        with open(self.fb, "r+b" if self.fb.exists() else "wb") as f:
            for i in range(y1 - y0):
                f.seek((y0 + i) * self.stride + x0 * self.bpp // 8)
                f.write(data[i * row:(i + 1) * row])

    def blank(self, off: bool) -> None:
        """Turn the backlight/picture off (quiet hours) or back on. Best effort."""
        p = Path("/sys/class/graphics") / self.fb.name / "blank"
        try:
            p.write_text("1" if off else "0")
        except OSError:
            pass


def make(cfg: DisplayConfig, panel: Panel) -> Display:
    if cfg.backend == "png":
        return PngDisplay(panel, cfg.png_path)
    if cfg.backend == "waveshare":
        return WaveshareDisplay(panel, cfg.driver_dir, cfg.png_path)
    if cfg.backend == "lcd":
        return FramebufferDisplay(panel, Path(cfg.framebuffer), cfg.png_path if cfg.mirror_png else None,
                                  cfg.style, cfg.led_columns)
    raise ValueError(f"unknown display backend {cfg.backend!r} (png | waveshare | lcd)")
