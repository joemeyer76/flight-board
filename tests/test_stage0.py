from datetime import time
from pathlib import Path

import pytest
from PIL import Image

from flightboard import cli, config, panels
from flightboard.model import SAMPLE, Flight
from flightboard.render import render_flight

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("key", sorted(panels.PANELS))
def test_png_uses_only_panel_colors(tmp_path, key):
    out = tmp_path / f"{key}.png"
    assert cli.main(["--once", "--sample", "--config", str(ROOT / "config.example.toml"),
                     "--panel", key, "--out", str(out)]) == 0
    img = Image.open(out).convert("RGB")
    p = panels.get(key)
    assert img.size == (p.width, p.height)
    used = {c for _, c in img.getcolors(maxcolors=1 << 16)}
    assert used <= set(p.palette)


@pytest.mark.parametrize("key", sorted(panels.PANELS))
def test_render_handles_missing_fields(key):
    img = render_flight(panels.get(key), Flight(hex="abc123"))
    assert img.size == (panels.get(key).width, panels.get(key).height)


def test_example_config_loads():
    cfg = config.load(ROOT / "config.example.toml")
    assert cfg.display.panel in panels.PANELS


def test_quiet_hours_wrap_midnight():
    q = config.QuietHours(time(23, 0), time(6, 0))
    assert q.contains(time(23, 30)) and q.contains(time(2, 0))
    assert not q.contains(time(12, 0))


def test_nearest_falls_back_on_4color():
    p = panels.get("waveshare_10in85g")
    assert p.nearest(panels.BLUE) in p.palette
    assert SAMPLE.callsign
