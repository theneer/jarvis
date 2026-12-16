"""Wake word detection with openWakeWord's bundled "hey jarvis" model."""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Optional

import numpy as np

# Anything a person might actually say to get its attention. Whisper hears
# "Jarvis" consistently, but mangles vowels on some variants, so allow them.
_NAME = r"(?:jarvis|jervis|jarvas|jarvis'?s?|jaarvis)"
_PREFIX = r"(?:hey|hi|hello|ok|okay|yo|namaste|are|arre|oye)"

WAKE_PATTERNS = [
    re.compile(rf"^\W*{_PREFIX}\W+{_NAME}\b", re.I),
    re.compile(rf"^\W*{_NAME}\b", re.I),
]

# A bare "hi" / "hello" is enough to wake it (config: allow_bare_greeting).
BARE_GREETING = re.compile(r"^\W*(?:hi|hello|hey|namaste|yo)\W*[.!?,]*$", re.I)

_STRIP = re.compile(
    rf"^\W*(?:{_PREFIX}\W+)?{_NAME}\b[\s,.!?-]*|^\W*(?:hi|hello|hey|namaste|yo)\W*[.!?,]*\s*",
    re.I,
)


def matches_wake(text: str, allow_bare_greeting: bool = True) -> bool:
    cleaned = (text or "").strip()
    if any(pattern.match(cleaned) for pattern in WAKE_PATTERNS):
        return True
    return bool(allow_bare_greeting and BARE_GREETING.match(cleaned))


def strip_wake_phrase(text: str) -> str:
    """'Hey Jarvis, open freebuff' -> 'open freebuff'; 'hi' -> ''."""
    cleaned = _STRIP.sub("", (text or "").strip(), count=1).strip(" ,.!?-")
    return cleaned


class WakeWord:
    """Scores 80 ms int16 frames; 1.0 means the phrase was just said."""

    def __init__(self, model: str = "hey_jarvis", threshold: float = 0.6,
                 patience: int = 2):
        self.model_name = model
        self.threshold = threshold
        self.patience = patience
        # Resolved lazily: importing openwakeword costs ~1.7 s here (onnxruntime),
        # and paying that in the constructor delays the cat by the same amount.
        self._path: Optional[Path] = None
        self._resolved = False
        self.last_score = 0.0
        self._model = None
        self._label = ""
        self._lock = threading.Lock()
        self._resolve_lock = threading.Lock()

    @property
    def path(self) -> Optional[Path]:
        if not self._resolved:
            with self._resolve_lock:
                if not self._resolved:
                    self._path = self._find_model(self.model_name)
                    self._resolved = True
        return self._path

    @staticmethod
    def _find_model(name: str) -> Optional[Path]:
        try:
            import openwakeword
            for path in openwakeword.get_pretrained_model_paths():
                if name in Path(path).name:
                    return Path(path)
        except Exception:
            return None
        return None

    @property
    def available(self) -> bool:
        return self.path is not None


    def _ensure(self):
        if self._model is not None:
            return self._model
        if self.path is None:
            return None
        with self._lock:
            if self._model is None:
                from openwakeword.model import Model
                try:
                    self._model = Model(
                        wakeword_model_paths=[str(self.path)],
                        enable_speex_noise_suppression=True,
                    )
                except ImportError:
                    # speexdsp_ns is optional; the detector works without it.
                    self._model = Model(wakeword_model_paths=[str(self.path)])
                self._label = next(iter(self._model.models.keys()))
        return self._model

    def warm(self) -> None:
        """Import, find and load the ONNX model in the background.

        Loading on the first frame used to stall the audio loop for about a
        second right after startup, which is exactly when people say hello.
        """
        if self._model is not None:
            return

        def _load():
            try:
                if self.path is None:
                    return
                self._ensure()
            except Exception as exc:  # noqa: BLE001 - reported by the voice loop
                print(f"jarvis: wake model failed to load: {exc}", flush=True)

        threading.Thread(target=_load, daemon=True, name="jarvis-wake-warm").start()

    def reset(self):
        if self._model is not None:
            self._model.reset()

    def score(self, frame: bytes) -> float:
        """Feed one 80 ms frame; returns the raw score (0..1)."""
        if not self.available:
            return 0.0
        model = self._ensure()
        if model is None:
            return 0.0
        samples = np.frombuffer(frame, dtype=np.int16)
        with self._lock:
            scores = model.predict(
                samples,
                patience={self._label: self.patience},
                threshold={self._label: self.threshold},
            )
        value = float(scores.get(self._label, 0.0))
        self.last_score = value
        return value
