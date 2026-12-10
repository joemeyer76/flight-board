"""Panel profiles: resolution and the exact colors each e-ink panel can show."""

from __future__ import annotations

from dataclasses import dataclass

RGB = tuple[int, int, int]

BLACK: RGB = (0, 0, 0)
WHITE: RGB = (255, 255, 255)
RED: RGB = (255, 0, 0)
YELLOW: RGB = (255, 255, 0)
BLUE: RGB = (0, 0, 255)
GREEN: RGB = (0, 255, 0)


@dataclass(frozen=True)
class Panel:
    key: str
    name: str
    width: int
    height: int
    palette: tuple[RGB, ...]
    full_color: bool = False   # LCD: gradients, photos-style icons, no palette limits

    @property
    def aspect(self) -> float:
        return self.width / self.height

    def nearest(self, color: RGB) -> RGB:
        """Closest palette color, so layouts degrade gracefully on fewer-color panels."""
        return min(self.palette, key=lambda p: sum((a - b) ** 2 for a, b in zip(p, color)))


PANELS: dict[str, Panel] = {
    p.key: p
    for p in (
        Panel("waveshare_7in3e", 'Waveshare 7.3" Spectra 6', 800, 480,
              (BLACK, WHITE, YELLOW, RED, BLUE, GREEN)),
        Panel("waveshare_10in85g", 'Waveshare 10.85" (G) 4-color', 1360, 480,
              (BLACK, WHITE, YELLOW, RED)),
        # 7" HDMI LCD (Waveshare (C)): drawn at its native 1024x600 so text stays sharp.
        # Keeps the e-ink palette so both options look the same.
        Panel("lcd_hdmi", "HDMI LCD", 1024, 600,
              (BLACK, WHITE, YELLOW, RED, BLUE, GREEN), full_color=True),
    )
}


def get(key: str) -> Panel:
    try:
        return PANELS[key]
    except KeyError:
        raise ValueError(f"unknown panel {key!r}; choose from {sorted(PANELS)}") from None
