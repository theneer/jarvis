"""Text to speech with piper (offline neural voice) and a graceful fallback."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

VOICE_DIRS = [Path.home() / ".piper" / "models", Path.home() / ".local" / "share" / "piper"]
PIPER_BINARIES = [
    Path.home() / "OpenMontage" / ".venv" / "bin" / "piper",
    Path.home() / ".local" / "bin" / "piper",
    Path("/usr/local/bin/piper"),
    Path("/usr/bin/piper"),
]


def _clean_for_speech(text: str, limit: int = 420) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"[*_#`>~]", "", text)
    text = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        cut = text[:limit]
        text = cut[:cut.rfind(" ")] + "."
    return text


class Speaker:
    def __init__(self, voice: str = "en_US-lessac-medium"):
        self.voice = voice
        self.binary = next((p for p in PIPER_BINARIES if p.exists()), None) or shutil.which("piper")
        self.model: Optional[Path] = None
        for directory in VOICE_DIRS:
            candidate = directory / f"{voice}.onnx"
            if candidate.exists():
                self.model = candidate
                break
        self.last_error: Optional[str] = None
        self._cache_dir = Path(tempfile.gettempdir()) / "jarvis-tts"

    @property
    def available(self) -> bool:
        return bool(self.binary and self.model)

    def synthesize(self, text: str) -> Optional[Path]:
        spoken = _clean_for_speech(text)
        if not spoken or not self.available:
            return None
        digest = hashlib.sha1(f"{self.voice}:{spoken}".encode()).hexdigest()[:16]
        out = self._cache_dir / f"{digest}.wav"
        if out.exists() and out.stat().st_size > 1024:
            return out
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        cmd = [str(self.binary), "-m", str(self.model), "-f", str(out)]
        config = self.model.with_suffix(".onnx.json")
        if config.exists():
            cmd += ["-c", str(config)]
        try:
            proc = subprocess.run(cmd, input=spoken.encode("utf-8"),
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                  timeout=90)
            if proc.returncode != 0 or not out.exists():
                self.last_error = proc.stderr.decode("utf-8", "replace")[-300:]
                return None
            return out
        except Exception as exc:  # noqa: BLE001 - speech is optional, never fatal
            self.last_error = f"{type(exc).__name__}: {exc}"
            return None
