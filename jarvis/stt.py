"""Speech to text with faster-whisper (CPU, int8). Model is loaded once, kept warm."""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Optional


class Transcriber:
    def __init__(self, model_name: str = "small", language: Optional[str] = None):
        self.model_name = model_name
        self.language = language
        self._model = None
        self._lock = threading.Lock()
        self._loading = threading.Event()
        self.last_error: Optional[str] = None

    def warm(self) -> None:
        """Load the model in the background so the first question is not slow."""
        if self._model is not None or self._loading.is_set():
            return

        def _load():
            self._loading.set()
            try:
                self._ensure_model()
            except Exception as exc:  # noqa: BLE001 - reported by doctor()
                self.last_error = f"{type(exc).__name__}: {exc}"
            finally:
                self._loading.clear()

        threading.Thread(target=_load, daemon=True, name="jarvis-stt-warm").start()

    def _ensure_model(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            self._model = WhisperModel(self.model_name, device="cpu",
                                       compute_type="int8")
        return self._model

    @property
    def ready(self) -> bool:
        return self._model is not None

    @staticmethod
    def _decode(path: str | Path):
        """ffmpeg -> 16 kHz mono float32 samples.

        Passing a path straight to faster-whisper breaks on this box: PyAV's
        ``av.open`` has no ``metadata_errors`` kwarg, so its decoder raises
        TypeError. Decoding ourselves avoids that path entirely.
        """
        fd, tmp = tempfile.mkstemp(suffix=".wav", prefix="jarvis-stt-")
        os.close(fd)
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path),
                 "-ac", "1", "-ar", "16000", "-f", "wav", tmp],
                check=True, timeout=120,
            )
            import soundfile as sf
            samples, _rate = sf.read(tmp, dtype="float32")
            if getattr(samples, "ndim", 1) > 1:
                samples = samples.mean(axis=1)
            return samples
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def transcribe(self, path: str | Path) -> str:
        model = self._ensure_model()
        samples = self._decode(path)
        with self._lock:
            segments, _info = model.transcribe(
                samples,
                language=self.language,
                beam_size=1,
                # VAD eats quiet speech and whole clauses; the recorder already
                # trims silence, so keep the full clip.
                vad_filter=False,
                condition_on_previous_text=False,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text).strip()
        return text
