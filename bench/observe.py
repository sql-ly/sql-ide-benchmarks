"""Watches the screen from outside the tool. No tool is asked how fast it was; pixels and packets decide."""
import threading
import time

import mss
import numpy as np

from .config import HEIGHT, WIDTH

TILE = 40
ROWS, COLS = HEIGHT // TILE, WIDTH // TILE
TILES = ROWS * COLS
now = time.perf_counter_ns


def tiles_changed(a, b):
    """Boolean grid of 40x40 px tiles that differ between two frames."""
    sy, sx = a.shape[0] // ROWS, a.shape[1] // COLS
    d = a[:ROWS * sy, :COLS * sx] != b[:ROWS * sy, :COLS * sx]
    return d.reshape(ROWS, sy, COLS, sx).any(axis=(1, 3))


class Screen(threading.Thread):
    """Grabs the 1920x1080 region as fast as the platform allows and logs which tiles changed and when."""

    def __init__(self):
        super().__init__(daemon=True)
        self.log, self.grabs, self.on, self.lock = [], [], True, threading.Lock()
        self.error = None
        self.frame = None

    def run(self):
        try:
            with mss.mss() as s:
                box = {"left": 0, "top": 0, "width": WIDTH, "height": HEIGHT}
                prev = None
                while self.on:
                    shot = s.grab(box)
                    t = now()
                    cur = np.frombuffer(shot.raw, np.uint32).reshape(shot.height, shot.width)
                    self.grabs.append(t)
                    if prev is not None and not np.array_equal(prev, cur):
                        ch = tiles_changed(prev, cur)
                        with self.lock:
                            self.log.append((t, ch))
                    prev = self.frame = cur
        except Exception as e:  # surfaced by the runner; a dead observer must never look like a fast tool
            self.error = e

    def since(self, t, mask=None):
        with self.lock:
            items = [x for x in self.log if x[0] >= t]
        if mask is None:
            return items
        return [(a, c & ~mask) for a, c in items if (c & ~mask).any()]

    def stop(self):
        self.on = False
        self.join(5)

    def clear(self):
        with self.lock:
            self.log.clear()
            self.grabs.clear()


def drop_blinks(events):
    """Remove caret blinks: a change of one or two tiles that repeats exactly. Real progress moves or grows."""
    seen, out = {}, []
    for t, c in events:
        key = c.tobytes() if c.sum() <= 2 else None
        if key is not None:
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 2:
                continue
        out.append((t, c))
    return out


def intervals_ms(events):
    ts = [t for t, _ in events]
    return [(b - a) / 1e6 for a, b in zip(ts, ts[1:])]


def pct(values, p):
    return round(float(np.percentile(values, p)), 2) if len(values) else None
