"""Microphone capture (arecord) and playback (ffplay), no extra Python deps."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

RATE = 16000
FRAME = 1280          # 80 ms, what openWakeWord expects
BYTES_PER_FRAME = FRAME * 2


def has(binary: str) -> bool:
    return bool(shutil.which(binary))


class MicStream:
    """Continuous 16 kHz mono int16 stream from arecord, read in 80 ms frames."""

    def __init__(self, rate: int = RATE, frame: int = FRAME):
        self.rate = rate
        self.frame_bytes = frame * 2
        self.proc = subprocess.Popen(
            ["arecord", "-q", "-f", "S16_LE", "-r", str(rate), "-c", "1",
             "-t", "raw", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
        )

    def read(self) -> bytes | None:
        """Block until one full frame is available; None when the stream dies."""
        chunks, need = [], self.frame_bytes
        while need > 0:
            piece = self.proc.stdout.read(need)
            if not piece:
                return None
            chunks.append(piece)
            need -= len(piece)
        return b"".join(chunks)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class Player:
    """Plays a wav and can stop it mid-sentence."""

    def __init__(self):
        self._proc: subprocess.Popen | None = None

    def play(self, path: str | Path) -> None:
        self.stop()
        if has("ffplay"):
            cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)]
        elif has("aplay"):
            cmd = ["aplay", "-q", str(path)]
        elif has("paplay"):
            cmd = ["paplay", str(path)]
        else:
            return
        self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)

    def busy(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None


def apply_gain(percent: int = 70, device: str = "0") -> None:
    """Set a sane capture level at startup.

    This laptop's capture control came back at 100% after a reboot, where the
    mic's own hiss reads as speech and the wake word never fires. Boost stays at
    0 for the same reason.
    """
    if not has("amixer"):
        return
    for command in (["sset", "Capture", f"{int(percent)}%"],
                    ["sset", "Internal Mic Boost", "0"],
                    ["sset", "Mic Boost", "0"]):
        subprocess.run(["amixer", "-c", device, *command],
                       capture_output=True, timeout=5)


def tone(frequency: int = 880, ms: int = 70) -> None:
    """Short 'I heard you' blip; fire and forget, never blocks the caller."""
    if not has("ffplay"):
        return
    subprocess.Popen(
        ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-f", "lavfi",
         "-i", f"sine=frequency={frequency}:duration={ms / 1000:.2f}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
