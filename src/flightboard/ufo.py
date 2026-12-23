"""The illustrated LCD fallback with pulsing rim lights and drifting exhaust."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache, reduce
from math import cos, exp, pi, sin, tau
from pathlib import Path
from random import Random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .planeart import fit_size

ART = Path(__file__).parent / "data" / "ufo.png"
LAMPS = ((33, 91, 57, 99), (203, 97, 235, 105), (384, 89, 408, 97))
FRAME_S = 0.09
SCAN_FRAMES = 40
FRAME_COUNT = 2 * SCAN_FRAMES
LIGHTS = "ufo_lights"
EXHAUST_HEADROOM = 32
Box = tuple[int, int, int, int]


def _rim_y(x: int) -> int:
    span = (x - 219) / 176
    return round(101 - 7 * span * span - span)


@lru_cache(maxsize=1)
def _soot_texture() -> Image.Image:
    """Periodic multiscale noise, so its motion loops without a seam."""
    rng = Random(731)
    tile = Image.new("L", (FRAME_COUNT, 100), 128)
    for nx, ny, blend in ((5, 7, .76), (11, 14, .34), (26, 32, .19)):
        grid = Image.new("L", (nx * 3, ny))
        values = [rng.randrange(256) for _ in range(nx * ny)]
        grid.putdata([value for row in range(ny) for value in values[row * nx:(row + 1) * nx] * 3])
        strip = grid.resize((FRAME_COUNT * 3, 100), Image.Resampling.BICUBIC)
        tile = Image.blend(tile, strip.crop((FRAME_COUNT, 0, FRAME_COUNT * 2, 100)), blend)
    return tile


def _exhaust(size: tuple[int, int], index: int) -> Image.Image:
    """Advect overlapping soot billows from the pipe, with frayed, turbulent edges."""
    width, height = size
    smoke = Image.new("RGBA", (width, height + EXHAUST_HEADROOM))
    pixels = smoke.load()
    pipe_x, pipe_y = 347, 49 + EXHAUST_HEADROOM

    parcels = [(pipe_x + 1, pipe_y - 2, 3.3, 6.0, .91),
               (pipe_x + 3, pipe_y - 9, 4.5, 7.0, .89),
               (pipe_x + 6, pipe_y - 16, 5.8, 8.0, .86),
               (pipe_x + 11, pipe_y - 21, 7.2, 8.8, .78)]
    for i in range(12):
        age = (index / FRAME_COUNT + i / 12) % 1
        x = pipe_x + 155 * age ** 1.25
        y = pipe_y - 49 * (1 - exp(-5 * age)) + 6 * age * sin(i * 2.39)
        rx = 2.8 + 25 * age ** .83
        ry = 3.8 + 31 * age ** .78
        density = min(1.0, age * 40) * (1 - .27 * age)
        parcels.append((x, y, rx, ry, density))
        # Offset a smaller, darker lobe to break up the main billow.
        if age > .08:
            parcels.append((x + rx * .37, y + ry * .33 * sin(i * 1.71),
                            rx * .63, ry * .70, density * min(.84, (age - .08) * 9)))

    xmin = max(0, pipe_x - 8)
    # Store a depth and a highlight at each point. Overlapping parcels share one silhouette.
    depth = [[0.0] * (width - xmin) for _ in range(pipe_y + 16)]
    light = [[0.0] * (width - xmin) for _ in depth]
    texture = _soot_texture().load()
    grains = [[(texture[(px - index) % FRAME_COUNT, py] - 128) / 215
               for px in range(xmin, width)] for py in range(len(depth))]
    for x, y, rx, ry, density in parcels:
        for py in range(max(0, int(y - 1.25 * ry)), min(len(depth), int(y + 1.25 * ry) + 1)):
            ny = (py - y) / ry
            for px in range(max(xmin, int(x - 1.25 * rx)), min(width, int(x + 1.25 * rx) + 1)):
                nx = (px - x) / rx
                col = px - xmin
                grain = grains[py][col]
                radius = nx * nx + ny * ny
                body = max(0.0, min(1.0, (1.05 - radius + grain) * 2.2)) * density
                if body > depth[py][col]:
                    depth[py][col] = body
                    # Diffuse light catches the upper lobes and leaves dark soot below.
                    light[py][col] = max(0.0, min(1.0, .36 - .38 * ny + 1.45 * grain))
    for y, row in enumerate(depth):
        for col, body in enumerate(row):
            if body > 0:
                shade = round(22 + 112 * light[y][col])
                pixels[xmin + col, y] = (shade + 4, shade + 2, shade, round(249 * body ** .81))
    return smoke.filter(ImageFilter.GaussianBlur(.55))


def phases(pic: Image.Image) -> tuple[Image.Image, ...]:
    """Pulse the red scanner along the copper lip and brighten each lens as it passes."""
    start, end = 44, 396
    rail = Image.new("RGBA", pic.size)
    ImageDraw.Draw(rail).line([(x, _rim_y(x)) for x in range(start, end + 1)],
                             fill=(92, 10, 20, 165), width=3)
    base = Image.alpha_composite(pic, rail)
    source = pic.load()
    lenses = []
    for x0, y0, x1, y1 in LAMPS:
        pixels = []
        for y in range(y0, y1):
            for x in range(x0, x1):
                red, green, blue, alpha = source[x, y]
                if red >= green and red - blue > 38 and red > 90:
                    pixels.append((x, y, red, green, alpha))
        lenses.append(((x0 + x1) / 2, pixels))

    frames = []
    for index in range(FRAME_COUNT):
        angle = tau * (index % SCAN_FRAMES) / SCAN_FRAMES - pi / 2
        center = start + (end - start) * (1 - cos(angle)) / 2
        charges = [max(0.0, 1 - ((lens - center) / 48) ** 2) ** 2 for lens, _ in lenses]
        flare = max(charges)
        pulse = 0.40 + 0.60 * flare
        frame = base.copy()
        pixels = frame.load()
        for (_, mask), charge in zip(lenses, charges):
            for x, y, red, green, alpha in mask:
                pixels[x, y] = (round(red * (0.68 + 0.32 * charge)),
                                round(green * (0.08 + 0.32 * charge)),
                                round(red * (0.06 + 0.26 * charge)), alpha)

        glow = Image.new("RGBA", pic.size)
        draw = ImageDraw.Draw(glow)
        halo = 5 + round(4 * flare)
        core = (255, round(70 + 84 * flare), round(77 + 86 * flare))
        for x in range(max(start, int(center - 43)), min(end, int(center + 43)) + 1):
            strength = pulse * max(0.0, 1 - abs(x - center) / 43) ** 0.65
            y = _rim_y(x)
            draw.line((x, y - halo, x, y + halo), fill=(255, 18, 28, round(80 * strength)))
            draw.line((x, y - 2, x, y + 2), fill=(255, 36, 47, round(220 * strength)))
            draw.point((x, y), fill=(*core, round(250 * strength)))
        smoke = _exhaust(pic.size, index)
        smoke.alpha_composite(Image.alpha_composite(frame, glow), (0, EXHAUST_HEADROOM))
        frames.append(smoke)
    return tuple(frames)


@lru_cache(maxsize=1)
def _source() -> tuple[Image.Image, ...]:
    with Image.open(ART) as source:
        return phases(source.convert("RGBA"))


@lru_cache(maxsize=12)
def _scaled(max_w: int, max_h: int, max_scale: float = 1.0) -> tuple[Image.Image, Box, tuple[Image.Image, ...]] | None:
    try:
        source = _source()
    except OSError:
        return None
    size = fit_size(source[0].size, max_w, max_h, max_scale=max_scale)
    frames = (source if size == source[0].size else
              tuple(frame.resize(size, Image.Resampling.LANCZOS) for frame in source))
    changed = reduce(ImageChops.lighter, (ImageChops.difference(frames[0], frame)
                                         for frame in frames[1:]))
    bounds = changed.getbbox(alpha_only=False) or (0, 0, *size)
    return frames[0], bounds, tuple(frame.crop(bounds) for frame in frames)


@dataclass(frozen=True)
class Lights:
    box: Box
    frames: tuple[Image.Image, ...]


def draw(canvas: Image.Image, box: tuple[float, float, float, float], *,
         max_scale: float = 1.0) -> bool:
    """Draw the saucer, and attach composited animation patches for the LCD animation."""
    x0, y0, x1, y1 = box
    ready = _scaled(int(x1 - x0), int(y1 - y0), max_scale)
    if ready is None:
        return False
    pic, (left, top, right, bottom), frames = ready
    x, y = int((x0 + x1 - pic.width) / 2), int((y0 + y1 - pic.height) / 2)
    area = (x + left, y + top, x + right, y + bottom)
    background = canvas.crop(area)
    patches = []
    for lamp in frames:
        patch = background.copy()
        patch.paste(lamp, (0, 0), lamp)
        patches.append(patch)
    canvas.paste(pic, (x, y), pic)
    canvas.info[LIGHTS] = Lights(area, tuple(patches))
    return True


@dataclass
class Animation:
    image: Image.Image
    lights: Lights
    due: float
    phase: int = 0

    def advance(self, now: float) -> None:
        steps = 1 + int(max(0.0, now - self.due) / FRAME_S)
        self.phase = (self.phase + steps) % len(self.lights.frames)
        self.due += steps * FRAME_S
        self.image.paste(self.lights.frames[self.phase], self.lights.box[:2])
