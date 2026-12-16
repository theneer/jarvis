"""Always-on microphone loop: wake word -> capture command -> endpoint -> turn."""

from __future__ import annotations

import json
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Optional

import numpy as np

from .audio import FRAME, RATE, MicStream, apply_gain, tone
from .wake import WakeWord, matches_wake, strip_wake_phrase
from .config import STATE_DIR
from .speech import clean_transcript, rms_db


def _rms(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean((samples.astype(np.float32) / 32768.0) ** 2)))


class VoiceLoop(threading.Thread):
    """One arecord stream for the whole app.

    Idle: every 80 ms frame goes to the wake-word model. A detection (or the
    push-to-talk hotkey) switches to command mode, which buffers frames and ends
    the utterance on ~0.65 s of silence. The turn then runs off-thread so this
    loop keeps draining the microphone.
    """

    def __init__(self, app, config: dict):
        super().__init__(daemon=True, name="jarvis-voice")
        self.app = app
        voice = config.get("voice", {})
        wake_cfg = voice.get("wake_word", {}) or {}
        self.enabled = True
        self.wake_enabled = bool(wake_cfg.get("enabled", True))
        self.wake = WakeWord(
            model=wake_cfg.get("model", "hey_jarvis"),
            threshold=float(wake_cfg.get("threshold", 0.6)),
            patience=int(wake_cfg.get("patience", 2)),
        )
        self.min_speech_ms = float(wake_cfg.get("min_speech_ms", 400))
        self.silence_ms = float(wake_cfg.get("silence_ms", 900))
        self.no_speech_ms = float(wake_cfg.get("no_speech_timeout_ms", 5000))
        self.max_ms = float(wake_cfg.get("max_command_ms", 15000))
        self.rms_threshold = float(wake_cfg.get("rms_threshold", 0.008))
        # Energy VAD in dBFS with an adaptive noise floor and noise escape.
        # A quiet mic and a noisy room both need the gate to move with the room.
        self.margin_db = float(wake_cfg.get("margin_db", 12.0))
        self.min_db = max(float(wake_cfg.get("min_db", -45.0)), rms_db(self.rms_threshold))
        self.noise_escape_ms = float(wake_cfg.get("noise_escape_ms", 750.0))
        self.noise_escape_db = float(wake_cfg.get("noise_escape_db", 10.0))
        self.noise_steady_db = float(wake_cfg.get("noise_steady_db", 6.0))
        self._noise_db = -60.0
        self._peak_db = -120.0
        self._steady_frames = 0
        self._steady_lo = 0.0
        self._steady_hi = 0.0
        self.chime = bool(wake_cfg.get("chime", True))
        self.phrase_fallback = bool(wake_cfg.get("phrase_fallback", True))
        self.debug = bool(wake_cfg.get("debug", False))
        self.allow_bare_greeting = bool(wake_cfg.get("allow_bare_greeting", True))
        self.utterance_silence_ms = float(wake_cfg.get("utterance_silence_ms", 500))

        self.mode = "idle"                 # idle | command
        self.manual = False                # started by hotkey, not wake word
        self._buffer: list[np.ndarray] = []
        self._preroll: deque[np.ndarray] = deque(maxlen=6)
        self._speech_frames = 0
        self._last_voice = 0.0
        self._started_at = 0.0
        # Rolling idle utterance, used by the speech fallback when the acoustic
        # model misses ("hi jarvis", "jarvis", a plain "hello").
        self._utt: list[np.ndarray] = []
        self._utt_speech = 0
        self._utt_voice = 0.0
        self._checking = False
        self._zero_frames = 0
        self.last_rms = 0.0
        self._was_busy = False
        self._resume_at = 0.0
        self.mic_gain = int(voice.get("mic_gain_percent", 70) or 0)
        self._gain_fix_at = 0.0
        self._warm_skip = 0
        # Adaptive dB noise floor: a fixed threshold is either deaf on a quiet
        # mic or permanently "hearing speech" on a hot one (both were observed).
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.stream: Optional[MicStream] = None
        self.status = "starting"
        self.frames = 0
        self.last_wake = 0.0
        self._best_recent = 0.0
        self._status_path = STATE_DIR / "voice.json"
        self._status_at = 0.0

    # ------------------------------------------------------------------ control
    def begin(self, manual: bool = False):
        with self._lock:
            if self.mode == "command":
                return
            self.mode = "command"
            self.last_wake = time.time()
            self.manual = manual
            # Keep ~320 ms of what was just said so the first syllable survives.
            self._buffer = list(self._preroll)
            self._speech_frames = 0
            self._last_voice = time.time()
            self._started_at = time.time()
            self._peak_db = -120.0
            self._steady_frames = 0
            self._utt = []
            self._utt_speech = 0
        print(f"jarvis: listening ({'hotkey' if manual else 'wake word'})", flush=True)
        self.app.on_listen_started(manual)
        if self.chime and not manual:
            tone(880, 60)

    def finish(self, force: bool = True) -> Optional[Path]:
        with self._lock:
            if self.mode != "command":
                return None
            self.mode = "idle"
            frames = self._buffer
            self._buffer = []
            self._speech_frames = 0
            self.manual = False
        if not frames:
            self.app.on_listen_cancelled()
            return None
        pcm = np.concatenate(frames)
        seconds = len(pcm) / RATE
        if seconds < 0.3:
            print("jarvis: command too short, ignored", flush=True)
            self.app.on_listen_cancelled()
            return None
        print(f"jarvis: captured {seconds:.1f}s of speech, transcribing", flush=True)
        fd, name = tempfile.mkstemp(prefix="jarvis-cmd-", suffix=".wav")
        import os
        os.close(fd)
        path = Path(name)
        import soundfile as sf
        sf.write(path, pcm, RATE, subtype="PCM_16")
        self.app.submit_audio(path)
        return path

    def cancel(self):
        with self._lock:
            was = self.mode
            self.mode = "idle"
            self._buffer = []
            self._speech_frames = 0
            self.manual = False
        if was == "command":
            print("jarvis: no speech after the wake word, back to listening", flush=True)
        self.app.on_listen_cancelled()

    @property
    def listening(self) -> bool:
        return self.mode == "command"

    def shutdown(self):
        self._stop.set()
        if self.stream is not None:
            self.stream.close()

    # --------------------------------------------------------------------- loop
    def run(self):
        # Importing/loading ONNX takes ~1.7 s on this machine. Doing it off-thread
        # keeps startup off the UI thread and off the microphone path.
        self.wake.warm()
        wake_reported = False

        while not self._stop.is_set():
            try:
                self.stream = MicStream()
            except Exception as exc:  # noqa: BLE001 - keep trying
                self.status = f"microphone unavailable: {exc}"
                print(f"jarvis: {self.status}", flush=True)
                time.sleep(3)
                continue

            # PulseAudio rewrites the ALSA mixer the moment a client opens the
            # device, undoing gain set earlier. Set it again now that the stream
            # is live, and skip the opening transient.
            if self.mic_gain:
                apply_gain(self.mic_gain)
                time.sleep(0.3)
                apply_gain(self.mic_gain)
            self._warm_skip = 15
            self.status = "idle"
            print("jarvis: microphone open, listening for the wake word", flush=True)
            if not wake_reported and self.wake_enabled and not self.wake.available:
                wake_reported = True
                self.status = "wake model missing; hotkey only"
                print(f"jarvis: {self.status}", flush=True)

            while not self._stop.is_set():
                frame = self.stream.read()
                if frame is None:
                    # arecord died (device yanked, another app grabbed it): reacquire.
                    self.status = "microphone stream ended, reopening"
                    print(f"jarvis: {self.status}", flush=True)
                    break
                self.frames += 1
                if self._warm_skip > 0:
                    self._warm_skip -= 1
                    continue
                samples = np.frombuffer(frame, dtype=np.int16)
                try:
                    self._handle(frame, samples)
                except Exception as exc:  # noqa: BLE001 - keep listening
                    print(f"jarvis: voice loop error: {exc}", flush=True)
                    time.sleep(0.2)

                # A capture device that hands us digital silence forever is dead
                # even though arecord still runs. Reopen it; this is what made
                # Jarvis go deaf mid-session.
                if samples.size and not samples.any():
                    self._zero_frames += 1
                else:
                    self._zero_frames = 0
                if self._zero_frames > 60:      # 5 s of exact zeros
                    print("jarvis: microphone silent for 5s, reopening the stream",
                          flush=True)
                    break

            if self.stream is not None:
                self.stream.close()
                self.stream = None
            if not self._stop.is_set():
                time.sleep(1.5)

    def _handle(self, frame: bytes, samples: np.ndarray):
        now = time.time()
        self.last_rms = _rms(samples)
        db = rms_db(self.last_rms)
        dc = float(samples.mean()) / 32768.0
        # Clipped capture (gain reverted by the sound server) is unrecoverable
        # audio, so correct it instead of transcribing a wall of noise.
        if (self.last_rms > 0.25 or abs(dc) > 0.12) and now - self._gain_fix_at > 10:
            self._gain_fix_at = now
            print(f"jarvis: capture clipping (rms {self.last_rms:.2f}, dc {dc:+.2f}) "
                  "- resetting microphone gain", flush=True)
            apply_gain(self.mic_gain or 70)
        self._write_status()

        # Never listen to ourselves: skip the whole turn, including playback.
        # A wedged turn (a model that never answered) must not make us deaf
        # forever, so release the mic after a hard cap.
        # `busy` covers a model turn; `player.busy()` covers a cleanup prompt
        # spoken outside a turn. Without the second check, Jarvis would hear its
        # own "Should I close it? Yes or no." and treat that as a yes.
        if self.app.busy or self.app.player.busy():
            self._was_busy = True
            if self.app.busy and now - getattr(self.app, "busy_since", now) > 90:
                print("jarvis: turn stuck for 90s, releasing the microphone", flush=True)
                self.app.busy = False
            else:
                with self._lock:
                    self._buffer = []
                self._utt = []
                return

        if self._was_busy:
            # Coming back from a turn: the mic buffer still holds the tail of our
            # own voice, and the detector keeps feature history. Flush both or
            # Jarvis wakes itself up by answering.
            self._was_busy = False
            self._resume_at = now + 1.5
            self.wake.reset()
            self._preroll.clear()
            self._utt = []
            self._utt_speech = 0
            self._best_recent = 0.0
            self._peak_db = -120.0
            self._steady_frames = 0
            return

        if now < self._resume_at:
            return

        gate_db = max(self.min_db, self._noise_db + self.margin_db)
        voiced = db > gate_db
        if not voiced and self._speech_frames == 0:
            self._noise_db = 0.95 * self._noise_db + 0.05 * db

        if self.mode == "idle":
            self._preroll.append(samples.copy())
            self._track_utterance(samples, now)
            if not self.wake_enabled or not self.wake.available:
                return
            score = self.wake.score(frame)
            self._best_recent = max(self._best_recent * 0.995, score)
            if score > 0:
                print(f"jarvis: wake word detected (score {score:.2f})", flush=True)
                self.begin(manual=False)
            return

        # ---- command mode ----
        with self._lock:
            self._buffer.append(samples.copy())
            if voiced:
                self._speech_frames += 1
                self._last_voice = now
                self._peak_db = max(self._peak_db, db)
                self._track_steady(db)

        speech_ms = self._speech_frames * (FRAME / RATE) * 1000
        silent_ms = (now - self._last_voice) * 1000
        total_ms = (now - self._started_at) * 1000
        frame_ms = FRAME / RATE * 1000
        escaped = (self.noise_escape_ms > 0
                   and self._steady_frames * frame_ms >= self.noise_escape_ms)
        if escaped:
            # Steady fan or hum after speech is background now, not a command.
            self._noise_db = max(self._noise_db, self._steady_hi)

        if total_ms > self.max_ms:
            self.finish()
        elif speech_ms >= self.min_speech_ms and (silent_ms >= self.silence_ms or escaped):
            self.finish()
        elif speech_ms < self.min_speech_ms and total_ms > self.no_speech_ms:
            # Nobody spoke: drop it quietly instead of sending silence to whisper.
            self.cancel()

    # ------------------------------------------------------------------ helpers
    def wake_text(self, text: str) -> str:
        return strip_wake_phrase(text)

    # ------------------------------------------------------- speech fallback
    def _is_speech(self, rms: float) -> bool:
        return rms_db(rms) > max(self.min_db, self._noise_db + self.margin_db)

    def _track_steady(self, db: float) -> None:
        """Detect steady quiet sound after speech (a fan or a hum).

        Speech swings loud and quiet from syllable to syllable; a fan stays at
        one level well below the loudest speech. That run can end the turn even
        when its energy is above the silence floor.
        """
        if db > self._peak_db - self.noise_escape_db:
            self._steady_frames = 0
            return
        if self._steady_frames:
            lo = min(self._steady_lo, db)
            hi = max(self._steady_hi, db)
            if hi - lo <= self.noise_steady_db:
                self._steady_lo, self._steady_hi = lo, hi
                self._steady_frames += 1
                return
        self._steady_lo = self._steady_hi = db
        self._steady_frames = 1

    def _track_utterance(self, samples: np.ndarray, now: float):
        """Buffer quiet utterances while idle so they can be checked by text.

        The acoustic model only knows "hey jarvis"; this catches everything else
        people actually say ("hi jarvis", "jarvis, open X", a plain "hello").
        """
        if not self.phrase_fallback:
            return
        if self._checking:
            # Drop audio while the previous utterance is being transcribed,
            # otherwise the stale buffer gets re-checked as if it were new.
            self._utt = []
            self._utt_speech = 0
            self._utt_voice = 0.0
            return
        rms = _rms(samples)
        if self._is_speech(rms):
            self._utt.append(samples.copy())
            self._utt_speech += 1
            self._utt_voice = now
            if len(self._utt) > 250:      # 20 s of continuous noise
                self._utt = self._utt[-60:]
            return
        if not self._utt:
            return
        self._utt.append(samples.copy())
        speech_ms = self._utt_speech * (FRAME / RATE) * 1000
        if (now - self._utt_voice) * 1000 >= self.utterance_silence_ms:
            frames = self._utt
            self._utt, self._utt_speech, self._utt_voice = [], 0, 0.0
            if speech_ms < 280 or self.mode != "idle" or self.app.busy:
                return
            pcm = np.concatenate(frames)
            print(f"jarvis: heard {speech_ms / 1000:.1f}s of speech, checking for a wake phrase",
                  flush=True)
            self._checking = True
            threading.Thread(target=self._check_utterance, args=(pcm,),
                             daemon=True, name="jarvis-phrase-check").start()

    def _check_utterance(self, pcm: np.ndarray):
        try:
            fd, name = tempfile.mkstemp(prefix="jarvis-wake-", suffix=".wav")
            import os
            os.close(fd)
            path = Path(name)
            import soundfile as sf
            sf.write(path, pcm, RATE, subtype="PCM_16")
            try:
                text = clean_transcript(self.app.transcriber.transcribe(path))
            finally:
                try:
                    path.unlink()
                except OSError:
                    pass
            if self.debug:
                print(f"jarvis: idle transcript {text.strip()[:80]!r}", flush=True)
            if not text.strip() or self.mode != "idle" or self.app.busy:
                return
            # After an idle-cleanup question, a bare "yes" / "no" is enough:
            # the user should not have to say the wake word again.
            if self.app.cleanup_reply_open() and self.app.looks_like_cleanup_reply(text):
                print(f"jarvis: cleanup answer: {text.strip()[:60]!r}", flush=True)
                self.app.submit_text(text)
                return
            if self.app.confirmation_reply_open() and self.app.looks_like_confirmation_reply(text):
                print(f"jarvis: confirmation answer: {text.strip()[:60]!r}", flush=True)
                self.app.submit_text(text)
                return
            if not matches_wake(text, self.allow_bare_greeting):
                return
            remainder = strip_wake_phrase(text)
            print(f"jarvis: wake phrase in speech: {text.strip()[:60]!r}", flush=True)
            if len(remainder.split()) >= 2:
                # They said the whole thing in one breath: answer it directly.
                print(f"jarvis: acting on the same breath: {remainder[:80]!r}", flush=True)
                self.app.submit_text(remainder)
            else:
                self.begin(manual=False)
        except Exception as exc:  # noqa: BLE001 - never kill the listener
            print(f"jarvis: phrase check failed: {exc}", flush=True)
        finally:
            self._checking = False

    def _write_status(self):
        """Heartbeat for debugging: what the loop hears, once a second."""
        now = time.time()
        if now - self._status_at < 1.0:
            return
        self._status_at = now
        try:
            self._status_path.parent.mkdir(parents=True, exist_ok=True)
            self._status_path.write_text(json.dumps({
                "mode": self.mode,
                "status": self.status,
                "frames": self.frames,
                "last_score": round(self.wake.last_score, 3),
                "peak_recent": round(self._best_recent, 3),
                "rms": round(self.last_rms, 4),
                "noise_db": round(self._noise_db, 1),
                "speech_gate_db": round(max(self.min_db, self._noise_db + self.margin_db), 1),
                "noise_escape_ms": self.noise_escape_ms,
                "last_wake_age_s": round(now - self.last_wake, 1) if self.last_wake else None,
                "busy": bool(self.app.busy),
                "mic_pid": self.stream.proc.pid if self.stream else None,
                "at": time.strftime("%H:%M:%S"),
            }))
        except Exception:
            pass
