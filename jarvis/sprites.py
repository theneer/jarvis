"""Oneko sprite frames for Jarvis's desktop companion.

The artwork is the public-domain oneko cat by Juan J. Gotoh (the same set used
by adryd325/oneko.js). Jarvis keeps its state colours as a halo and uses this
module to decide which frame a state or walking direction should show.

The sprites are 128x128 RGBA PNGs copied from the original oneko sheet, so the
overlay can scale them without carrying a sprite-sheet parser at runtime.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, Tuple

SPRITE_DIR = Path(__file__).with_name("sprites")

# Jarvis state -> oneko frames. Grooming reads as "thinking", the walk cycle
# reads as purposeful "working", and alert ears read as "listening".
STATE_FRAMES: Dict[str, Tuple[str, ...]] = {
    "idle": ("idle1",),
    "listening": ("alert1",),
    "thinking": ("groom1", "groom2", "groom3"),
    "speaking": ("idle1",),
    "acting": ("e1", "e2"),
    "error": ("tired1",),
}

# Seconds per frame. A single-frame state ignores this.
FRAME_SECONDS: Dict[str, float] = {
    "thinking": 0.22,
    "acting": 0.18,
    "sleep": 0.75,
}

SLEEP_FRAMES: Tuple[str, ...] = ("sleep1", "sleep2")

# Oneko also has grooming and directional scratching frames. Jarvis borrows
# them for small idle play behaviours, so the cat does more than slide around.
POSE_FRAMES: Dict[str, Tuple[str, ...]] = {
    "groom": ("groom1", "groom2", "groom3"),
    "scratch": ("scratche1", "scratche2"),
}
SCRATCH_FRAMES: Dict[str, Tuple[str, ...]] = {
    "e": ("scratche1", "scratche2"),
    "se": ("scratchs1", "scratchs2"),
    "s": ("scratchs1", "scratchs2"),
    "sw": ("scratchs1", "scratchs2"),
    "w": ("scratchw1", "scratchw2"),
    "nw": ("scratchn1", "scratchn2"),
    "n": ("scratchn1", "scratchn2"),
    "ne": ("scratchn1", "scratchn2"),
}

# Oneko ships a frame pair for each compass direction. The cat uses these when
# it wanders on its own instead of sliding sideways while facing east.
TRAVEL_FRAMES: Dict[str, Tuple[str, ...]] = {
    "e": ("e1", "e2"),
    "se": ("se1", "se2"),
    "s": ("s1", "s2"),
    "sw": ("sw1", "sw2"),
    "w": ("w1", "w2"),
    "nw": ("nw1", "nw2"),
    "n": ("n1", "n2"),
    "ne": ("ne1", "ne2"),
}
_TRAVEL_ORDER = ("e", "se", "s", "sw", "w", "nw", "n", "ne")


def travel_frames(dx: float, dy: float) -> Tuple[str, ...]:
    """Frame pair for a screen-space movement vector (y grows downward)."""
    if abs(dx) < 0.01 and abs(dy) < 0.01:
        return ()
    angle = math.atan2(dy, dx)
    octant = int((angle + math.pi / 8.0) // (math.pi / 4.0)) % 8
    return TRAVEL_FRAMES[_TRAVEL_ORDER[octant]]


def frame_names(state: str, resting: bool = False) -> Tuple[str, ...]:
    """Frames for a state; an idle cat that has been still naps instead."""
    if resting and state == "idle":
        return SLEEP_FRAMES
    return STATE_FRAMES.get(state, STATE_FRAMES["idle"])


def _octant(dx: float, dy: float) -> str:
    if abs(dx) < 0.01 and abs(dy) < 0.01:
        return "s"
    angle = math.atan2(dy, dx)
    return _TRAVEL_ORDER[int((angle + math.pi / 8.0) // (math.pi / 4.0)) % 8]


def pose_name(pose: str, elapsed: float,
              direction: Tuple[float, float] | None = None) -> str:
    """Frame for a grooming or scratching idle pose."""
    if pose == "scratch":
        frames = SCRATCH_FRAMES.get(_octant(*(direction or (0.0, 1.0))),
                                    POSE_FRAMES["scratch"])
    else:
        frames = POSE_FRAMES.get(pose, POSE_FRAMES["groom"])
    if len(frames) == 1:
        return frames[0]
    return frames[int(max(0.0, elapsed) / 0.22) % len(frames)]


def frame_name(state: str, elapsed: float, resting: bool = False,
               travel: Tuple[float, float] | None = None) -> str:
    frames = travel_frames(*travel) if travel else ()
    if not frames or state != "idle" or resting:
        frames = frame_names(state, resting)
    if len(frames) == 1:
        return frames[0]
    interval = FRAME_SECONDS.get("sleep" if resting else state,
                                 0.16 if frames in TRAVEL_FRAMES.values() else 0.25)
    return frames[int(max(0.0, elapsed) / interval) % len(frames)]


def missing_frames() -> Tuple[str, ...]:
    """Frames referenced above that are not on disk (for the overlay fallback)."""
    names = ({name for frames in STATE_FRAMES.values() for name in frames}
             | {name for frames in TRAVEL_FRAMES.values() for name in frames}
             | {name for frames in POSE_FRAMES.values() for name in frames}
             | {name for frames in SCRATCH_FRAMES.values() for name in frames}
             | set(SLEEP_FRAMES))
    return tuple(sorted(name for name in names
                        if not (SPRITE_DIR / f"{name}.png").is_file()))
