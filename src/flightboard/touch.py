"""Swipes from a USB touchscreen, read straight from Linux input events (no extra libs).

A background thread finds the first device that reports absolute X, follows each
touch, and puts "left", "right", "up", "down" or "tap" on a queue when the finger lifts.
"""

from __future__ import annotations

import fcntl
import glob
import logging
import queue
import struct
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

EV_KEY, EV_ABS = 0x01, 0x03
BTN_TOUCH = 0x14A
ABS_X, ABS_Y, ABS_MT_X, ABS_MT_Y, ABS_MT_TRACKING_ID = 0x00, 0x01, 0x35, 0x36, 0x39
EVENT = struct.Struct("llHHi")       # struct input_event on 64-bit Linux
ABSINFO = struct.Struct("6i")        # value, min, max, fuzz, flat, resolution
SWIPE_FRACTION = 0.15                # finger must travel this share of the width


def _eviocgabs(axis: int) -> int:
    return (2 << 30) | (ABSINFO.size << 16) | (ord("E") << 8) | (0x40 + axis)


def _caps(dev: Path) -> set[int]:
    try:
        bits = int((dev / "device/capabilities/abs").read_text().split()[-1], 16)
    except (OSError, ValueError, IndexError):
        return set()
    return {i for i in range(64) if bits >> i & 1}


def find_device() -> str | None:
    for ev in sorted(glob.glob("/sys/class/input/event*")):
        caps = _caps(Path(ev))
        if ABS_X in caps or ABS_MT_X in caps:
            return "/dev/input/" + Path(ev).name
    return None


def classify(x0: float, y0: float, x1: float, y1: float, width: float,
             height: float | None = None) -> str | None:
    dx, dy = x1 - x0, y1 - y0
    height = height or width
    if abs(dx) >= width * SWIPE_FRACTION and abs(dx) > abs(dy) * 1.5:
        return "left" if dx < 0 else "right"
    if abs(dy) >= height * SWIPE_FRACTION * 1.5 and abs(dy) > abs(dx) * 1.5:
        return "up" if dy < 0 else "down"      # screen y grows downward
    if abs(dx) < width * 0.03 and abs(dy) < width * 0.03:
        return "tap"
    return None


class Touch:
    def __init__(self):
        self.events: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True, name="touch")

    def start(self) -> "Touch":
        self._thread.start()
        return self

    def _run(self) -> None:
        while True:  # keep looking: the screen may be plugged in later
            path = find_device()
            if path:
                try:
                    self._read(path)
                except OSError as e:
                    log.info("touchscreen %s gone (%s)", path, e)
            time.sleep(10)

    def _read(self, path: str) -> None:
        with open(path, "rb") as f:
            def span(axes) -> float:
                for axis in axes:
                    try:
                        info = ABSINFO.unpack(fcntl.ioctl(f, _eviocgabs(axis),
                                                          bytes(ABSINFO.size)))
                        if info[2] > info[1]:
                            return float(info[2] - info[1])
                    except OSError:
                        continue
                return 4096.0
            width, height = span((ABS_MT_X, ABS_X)), span((ABS_MT_Y, ABS_Y))
            log.info("touchscreen on %s (width %d)", path, width)
            x = y = 0.0
            start: tuple[float, float] | None = None
            down = False
            while True:
                data = f.read(EVENT.size)
                if len(data) < EVENT.size:
                    raise OSError("short read")
                _, _, typ, code, val = EVENT.unpack(data)
                if typ == EV_ABS and code in (ABS_X, ABS_MT_X):
                    x = val
                elif typ == EV_ABS and code in (ABS_Y, ABS_MT_Y):
                    y = val
                elif (typ == EV_KEY and code == BTN_TOUCH) or \
                        (typ == EV_ABS and code == ABS_MT_TRACKING_ID):
                    pressed = val > 0 if typ == EV_KEY else val >= 0
                    if pressed and not down:
                        down, start = True, None
                        began = time.monotonic()
                    elif not pressed and down:
                        down = False
                        if start:
                            g = classify(*start, x, y, width, height)
                            if g == "tap":
                                self.events.put(("hold" if time.monotonic() - began >= .8 else "tap", x / width, y / height))
                            elif g:
                                self.events.put(g)
                elif typ == 0 and down and start is None:  # first full report of a touch
                    start = (x, y)
