"""Screenshot of the monitor under the cursor, scaled down for the model."""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple, Union

import mss
from PIL import Image


@dataclass
class Shot:
    b64: str
    origin: Tuple[int, int]      # monitor top-left in screen pixels
    scale: float                 # screenshot px -> screen px (1/scale to go back)
    monitor: Tuple[int, int, int, int]
    screen_size: Tuple[int, int]
    image_size: Tuple[int, int]
    monitors: List[Tuple[int, int, int, int]]

    def to_screen(self, x: float, y: float) -> Tuple[int, int]:
        """Model coordinates (screenshot pixels) -> real screen pixels."""
        return (
            int(self.origin[0] + float(x) / self.scale),
            int(self.origin[1] + float(y) / self.scale),
        )

    def norm_to_screen(self, nx: float, ny: float) -> Tuple[int, int]:
        """0-1000 normalized coordinates (what vision models emit) -> screen pixels."""
        nx = max(0.0, min(1000.0, float(nx)))
        ny = max(0.0, min(1000.0, float(ny)))
        return (
            int(self.origin[0] + nx / 1000.0 * self.monitor[2]),
            int(self.origin[1] + ny / 1000.0 * self.monitor[3]),
        )

    def norm_to_shot(self, nx: float, ny: float) -> Tuple[int, int]:
        return int(nx / 1000.0 * self.image_size[0]), int(ny / 1000.0 * self.image_size[1])

    def to_norm(self, x: int, y: int) -> Tuple[int, int]:
        """Screen pixels -> 0-1000 coordinates, for telling the model where the cursor is.

        Clamped: the cursor can sit on another monitor than the one captured.
        """
        nx = int((x - self.origin[0]) / max(1, self.monitor[2]) * 1000)
        ny = int((y - self.origin[1]) / max(1, self.monitor[3]) * 1000)
        return (max(0, min(1000, nx)), max(0, min(1000, ny)))


def _monitor_for(sct, cursor: Tuple[int, int] | None):
    monitors = [m for m in sct.monitors[1:]] or [sct.monitors[0]]
    cx, cy = cursor if cursor else (0, 0)
    for mon in monitors:
        left, top, width, height = mon["left"], mon["top"], mon["width"], mon["height"]
        if left <= cx < left + width and top <= cy < top + height:
            return mon, monitors
    return monitors[0], monitors


def capture(max_width: int = 1100, quality: int = 65,
            cursor: Tuple[int, int] | None = None) -> Shot:
    with mss.MSS() as sct:
        mon, monitors = _monitor_for(sct, cursor)
        raw = sct.grab(mon)

    image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    screen_size = image.size
    if image.width > max_width:
        ratio = max_width / image.width
        image = image.resize((max_width, int(image.height * ratio)), Image.LANCZOS)

    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=quality, optimize=True)

    rect = (mon["left"], mon["top"], mon["width"], mon["height"])
    return Shot(
        b64=base64.b64encode(buf.getvalue()).decode("ascii"),
        origin=(mon["left"], mon["top"]),
        scale=image.width / screen_size[0],
        monitor=rect,
        screen_size=screen_size,
        image_size=image.size,
        monitors=[(m["left"], m["top"], m["width"], m["height"]) for m in monitors],
    )


def save_screenshot(directory: Union[str, Path, None] = None) -> Path:
    """Save a full-resolution PNG of the main monitor without an external app."""
    with mss.MSS() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(mon)
    image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    folder = Path(directory) if directory else Path.home() / "Pictures" / "Jarvis"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("screenshot_%Y-%m-%d_%H-%M-%S")
    path = folder / f"{stamp}.png"
    counter = 2
    while path.exists():
        path = folder / f"{stamp}_{counter}.png"
        counter += 1
    image.save(path, "PNG")
    return path
