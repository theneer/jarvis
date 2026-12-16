"""Jarvis: the always-on loop that ties overlay, ears, brain and hands together."""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .actions import Executor
from .audio import Player
from .brain import Brain
from .config import MEMORY_PATH, STATE_DIR, load_config, load_profile
from .hermes import ask_hermes, extract_request as extract_hermes_request
from .idle import IdleWatcher, PendingCleanup, Target, format_size
from .instant import InstantRouter
from .memory import Memory
from .prompt import SYSTEM, build_user_message
from .screen import capture
from .server import Hub
from .speech import clean_transcript, is_stop
from .stt import Transcriber
from .tts import Speaker
from .tools import capability_summary
from .voice import VoiceLoop
from . import devices as dev


def _grab(box: dict, cfg: dict, cursor) -> None:
    """Background screenshot: fills ``box`` with the shot or the error."""
    try:
        box["shot"] = capture(
            int(cfg["screen"].get("max_width", 1100)),
            int(cfg["screen"].get("jpeg_quality", 65)),
            cursor=cursor,
        )
    except Exception as exc:  # noqa: BLE001 - reported by the caller
        box["error"] = exc


class Jarvis:
    def __init__(self, config: Optional[Dict[str, Any]] = None,
                 overlay=None, tts: Optional[bool] = None):
        self.cfg = config or load_config()
        self.profile = load_profile(self.cfg)
        self._memory_cfg = self.cfg.get("memory", {}) or {}
        self.memory = Memory(
            MEMORY_PATH,
            max_facts=int(self._memory_cfg.get("max_facts", 40)),
            enabled=bool(self._memory_cfg.get("enabled", True)),
        )
        self.overlay = overlay
        self.brain = Brain(self.cfg)
        self.player = Player()
        self.transcriber = Transcriber(self.cfg["voice"].get("stt_model", "small"),
                                       self.cfg["voice"].get("language"))
        self.speaker = Speaker(self.cfg["voice"].get("piper_model", "en_US-lessac-medium"))
        self.executor = Executor(self.cfg, clipboard=self._clipboard, memory=self.memory)
        # Peers: this process is the desktop, the phone joins over the hub.
        self.registry = dev.Registry(STATE_DIR / "devices.json")
        self.tasks = dev.TaskStore()
        phone_cfg = self.cfg.get("phone") or {}
        self.link = dev.DeviceLink(self.registry, self.tasks,
                                   timeout_s=float(phone_cfg.get("step_timeout_s", 25)))
        self.executor.link = self.link
        self.hub: Optional[Hub] = None
        self.tts_on = bool(self.cfg["voice"].get("tts", True)) if tts is None else tts
        self.voice = VoiceLoop(self, self.cfg)
        self.history: list[dict] = []
        self.busy = False
        self.busy_since = 0.0
        self.latched = False
        self._talk_started = 0.0
        self._hotkeys = None
        self._idle_watcher: Optional[IdleWatcher] = None
        self._idle_thread: Optional[threading.Thread] = None
        self._idle_stop = threading.Event()
        self._cleanup_lock = threading.Lock()
        self._pending_cleanup: Optional[PendingCleanup] = None
        self._cleanup_reply_until = 0.0
        self._cleanup_snooze: dict[tuple[int, str], float] = {}
        self._confirm_lock = threading.Lock()
        self._pending_confirm: Optional[dict] = None
        self._confirm_until = 0.0
        self.instant = (InstantRouter()
                        if (self.cfg.get("actions", {}) or {}).get("instant_commands", True)
                        else None)
        self.transcriber.warm()

    # ------------------------------------------------------------------ helpers
    def _ui(self, fn, *args):
        if self.overlay is None:
            return
        try:
            from gi.repository import GLib
            GLib.idle_add(fn, *args)
        except Exception:
            pass

    def _clipboard(self, text: str):
        if self.overlay is None:
            return
        from .overlay import set_clipboard_from_main_thread
        set_clipboard_from_main_thread(text)

    def pointer(self):
        return self.executor.x.pointer()

    def shutdown(self):
        self._idle_stop.set()
        if self.hub is not None:
            self.hub.stop()
            self.hub = None
        self.voice.shutdown()
        self.player.stop()
        if self.overlay is not None:
            self._ui(self.overlay.close)

    # ---------------------------------------------------------------------- hub
    def start_hub(self) -> Optional[Hub]:
        """Open the one port the phone can reach.

        Never fatal: a desktop with no phone paired is still a working buddy.
        """
        hub_cfg = self.cfg.get("hub") or {}
        if self.hub is not None or not hub_cfg.get("enabled", True):
            return self.hub
        try:
            self.hub = Hub(
                self.cfg, self.registry, self.tasks, turn_fn=self.think_text,
                bind=str(hub_cfg.get("bind") or "127.0.0.1"),
                port=int(hub_cfg.get("port") or 8765),
            )
            self.hub.start()
        except RuntimeError as exc:
            self.hub = None
            print(f"jarvis: {exc}", flush=True)
        return self.hub

    def think_text(self, text: str, device: str = "phone") -> str:
        """A turn with no screen: the phone asks, it gets words back.

        Deliberately no screenshot. The question is about the phone, so the
        desktop's screen would be both useless and invasive here.
        """
        try:
            self.memory.reload_if_changed()
        except Exception as exc:  # noqa: BLE001 - memory must never block an answer
            print(f"jarvis: memory reload failed: {exc}", flush=True)
        remembered = self.memory.render(
            text,
            int(self._memory_cfg.get("limit_items", 6)),
            int(self._memory_cfg.get("limit_chars", 320)),
        )
        filled = {k: v for k, v in (self.profile or {}).items()
                  if v not in (None, "", [], {})}
        message = "\n".join([
            f"ASKED FROM: {device} (a paired device, not this computer's screen).",
            f"PROFILE: {json.dumps(filled, ensure_ascii=False)[:420] if filled else '(empty)'}",
            f"MEMORY: {remembered}" if remembered else "MEMORY: (empty)",
            f"USER: {text[:1200]}",
            "You cannot see or touch this computer right now. Answer in words. If the "
            "phone has to do something, say what it should do and stop there.",
        ])
        decision = self.brain.think(SYSTEM, message, None)
        if decision.get("error"):
            return f"I can't reach my brain: {decision['error']}"
        return (decision.get("say") or "").strip() or "I have nothing useful to say to that."

    # ------------------------------------------------------------ voice triggers
    def on_listen_started(self, manual: bool):
        self._ui(self.overlay.set_state, "listening")
        self._ui(self.overlay.say, "Listening…" if manual else "Yes?", 30)

    def on_listen_cancelled(self):
        self._ui(self.overlay.set_state, "idle")
        self._ui(self.overlay.clear_text)

    def start_listening(self):
        """Push-to-talk: begin a command without needing the wake word."""
        if self.busy:
            self.player.stop()
            self._ui(self.overlay.clear_text)
        if not self.voice.listening:
            self._talk_started = time.time()
            self.voice.begin(manual=True)

    def stop_listening(self, force: bool = False):
        if not self.voice.listening:
            return
        latch_ms = float(self.cfg["voice"].get("latch_after_ms", 400))
        if not force and not self.latched and (time.time() - self._talk_started) * 1000 < latch_ms:
            self.latched = True
            self._ui(self.overlay.say, "Listening… tap again to send", 30)
            return
        self.latched = False
        self.voice.finish()

    def on_talk_pressed(self):
        if self.voice.listening:
            if self.latched:
                self.stop_listening(force=True)
            return
        self.start_listening()

    def on_talk_released(self):
        if self.voice.listening and not self.latched:
            self.stop_listening()

    def on_autofill(self):
        if self.voice.listening:
            self.voice.cancel()
        self.run_preset("Autofill this form from my profile.", "autofill")

    def run_preset(self, text: str, mode: str = "talk"):
        threading.Thread(target=self.turn, args=(None, text, mode), daemon=True).start()

    def submit_audio(self, path: Path):
        if self.busy:
            return
        threading.Thread(target=self.turn, args=(path, None, "talk"), daemon=True).start()

    def submit_text(self, text: str):
        """The wake phrase and the request arrived in the same breath."""
        if self.busy:
            return
        threading.Thread(target=self.turn, args=(None, text, "talk"), daemon=True).start()

    # --------------------------------------------------------------------- turn
    def turn(self, audio_path: Optional[Path], preset_text: Optional[str], mode: str):
        self.busy = True
        self.busy_since = time.time()
        try:
            self._ui(self.overlay.set_state, "thinking")
            # The screenshot and the transcript are independent, so take the shot
            # while whisper is still decoding instead of after it.
            cursor = self.pointer()
            # Screenshot the monitor the focused window is on: the form you asked
            # about is there, and that is not always where the cursor sits.
            focus = self.executor.x.active_window_center() or cursor
            grabbed: dict = {}
            shot_thread = threading.Thread(target=_grab, args=(grabbed, self.cfg, focus),
                                           daemon=True, name="jarvis-shot")
            shot_thread.start()
            if preset_text is None:
                try:
                    transcript = self.transcriber.transcribe(audio_path)
                except Exception as exc:  # noqa: BLE001
                    self._fail(f"transcription failed: {exc}")
                    return
                finally:
                    try:
                        audio_path.unlink()
                    except OSError:
                        pass
                transcript = self.voice.wake_text(clean_transcript(transcript))
                if not transcript.strip():
                    self._ui(self.overlay.set_state, "idle")
                    self._ui(self.overlay.clear_text)
                    return
            else:
                transcript = clean_transcript(preset_text) or (preset_text or "")

            # A stop word stops the current speech/prompt; it is never a task.
            if is_stop(transcript):
                self._stop_requested()
                self._settle()
                return

            # A pending cleanup question owns the next yes/no. Answer it before
            # the brain sees the words, so "yes" can never become a shell action.
            if self._cleanup_reply(transcript):
                self._settle()
                return

            # A pending risky-action question also owns the next yes/no.
            if self._confirm_reply(transcript):
                self._settle()
                return

            # A request explicitly addressed to Hermes is a delegation, not a
            # Jarvis turn. Do it before the vision call so it uses Hermes's own
            # tools and memory and does not need a screenshot.
            hermes_request = extract_hermes_request(transcript)
            if hermes_request:
                self._hermes_turn(hermes_request, transcript)
                return

            # Fast local commands need no screenshot and no model call.
            instant = self.instant.match(transcript) if self.instant is not None else None
            if instant is not None:
                print(f"jarvis: instant {instant.kind}: {transcript}", flush=True)
                self._ui(self.overlay.set_state, "acting")
                self._ui(self.overlay.say, instant.say, 8)
                self._speak(instant.say)
                self._run_actions(instant.actions, None)
                self.history.append({"role": "user", "text": transcript})
                self.history.append({"role": "jarvis", "text": instant.say})
                self.history = self.history[-8:]
                self._settle()
                return

            shot_thread.join(timeout=10)
            shot = grabbed.get("shot")
            if shot is None:
                self._fail(f"could not capture the screen: {grabbed.get('error')}")
                return

            # Pick up anything the user just told us, and anything they edited
            # into the file, before building the prompt.
            self.memory.reload_if_changed()
            self.profile = load_profile(self.cfg)
            try:
                learned = self.memory.from_utterance(transcript)
                if learned:
                    print(f"jarvis: remembered {learned!r}", flush=True)
                self.memory.forget_from_utterance(transcript)
            except Exception as exc:  # noqa: BLE001 - memory must never block a turn
                print(f"jarvis: memory write failed: {exc}", flush=True)
            remembered = self.memory.render(
                transcript,
                int(self._memory_cfg.get("limit_items", 6)),
                int(self._memory_cfg.get("limit_chars", 320)),
            )

            continuation = ""
            last_details: list[str] = []
            agent_cfg = self.cfg.get("agent", {}) or {}
            max_steps = max(1, int(agent_cfg.get("max_steps", 5)))
            deadline = time.time() + max(5.0, float(agent_cfg.get("max_seconds", 120)))
            fail_streak = 0
            for step in range(max_steps):
                if step:
                    if time.time() >= deadline:
                        print("jarvis: agent loop hit time limit", flush=True)
                        break
                    try:
                        cursor = self.pointer()
                        focus = self.executor.x.active_window_center() or cursor
                        shot = capture(
                            int(self.cfg["screen"].get("max_width", 1100)),
                            int(self.cfg["screen"].get("jpeg_quality", 65)),
                            cursor=focus,
                        )
                    except Exception as exc:  # noqa: BLE001
                        self._fail(f"could not capture the screen: {exc}")
                        return
                    done = "; ".join(last_details)[:300]
                    continuation = (f" [Continue step {step + 1} of {max_steps}. The actions just "
                                    f"ran: {done or 'done'}. Look at the new screenshot, check "
                                    "whether the task is complete, and take the next step. Set "
                                    "done true only when complete.]")

                message = build_user_message(
                    transcript + continuation, shot, self.profile, shot.to_norm(*cursor),
                    self.executor.x.active_window_title(), mode, self.history,
                    remembered, devices=self.registry.prompt_block(),
                    tools=capability_summary(),
                    windows=self.executor.x.window_summary(),
                )

                decision = self.brain.think(SYSTEM, message, shot.b64)
                if decision.get("error"):
                    if step == 0:
                        print(f"jarvis: brain failed ({decision['error']}); using hermes", flush=True)
                        self._ui(self.overlay.set_state, "acting")
                        self._ui(self.overlay.say, "Trying Hermes…", 30)
                        ok, answer = ask_hermes(transcript, self.cfg)
                        if ok:
                            self._ui(self.overlay.say, answer, 14)
                            self._ui(self.overlay.set_state, "speaking")
                            self._speak(answer)
                            self.history.append({"role": "user", "text": transcript})
                            self.history.append({"role": "jarvis", "text": answer})
                            self.history = self.history[-8:]
                            self._settle()
                            return
                        self._fail(f"brain: {decision['error']}; hermes: {answer[:120]}")
                    else:
                        self._fail(f"brain: {decision['error']}")
                    return

                say = decision.get("say") or ""
                if say:
                    self._ui(self.overlay.say, say)
                    self._ui(self.overlay.set_state, "speaking")
                    self._speak(say)

                if step == 0:
                    self.history.append({"role": "user", "text": transcript})
                if say:
                    self.history.append({"role": "jarvis", "text": say})
                self.history = self.history[-8:]

                point = decision.get("point")
                if isinstance(point, (list, tuple)) and len(point) == 2:
                    sx, sy = shot.norm_to_screen(point[0], point[1])
                    self._ui(self.overlay.highlight, sx, sy)
                    if self.cfg["overlay"].get("move_cursor_to_point", True):
                        try:
                            self.executor.x.move(sx, sy)
                        except Exception:
                            pass

                actions = decision.get("actions") or []
                details: list[str] = []
                if actions:
                    self._ui(self.overlay.set_state, "acting")
                    details = self._run_actions(actions, shot)
                if (self.confirmation_reply_open() or
                        any(d.startswith(("refused:", "needs confirmation:"))
                            for d in details)):
                    break
                failed = any(d.startswith("failed:") for d in details)
                done_flag = decision.get("done")
                if failed:
                    fail_streak += 1
                    if fail_streak >= 2 or step + 1 >= max_steps or done_flag is True:
                        break
                    last_details = details
                    continue
                fail_streak = 0
                if done_flag is True or not actions:
                    break
                if done_flag is False or decision.get("more"):
                    if step + 1 >= max_steps or time.time() >= deadline:
                        print("jarvis: agent loop hit step limit", flush=True)
                        break
                    last_details = details
                    continue
                break

            self._settle()
        finally:
            self.busy = False

    def _hermes_turn(self, request: str, transcript: str):
        """Let Hermes handle an explicit delegation, then speak its answer."""
        timeout = int(self.cfg.get("hermes", {}).get("timeout_s", 120))
        self._ui(self.overlay.set_state, "acting")
        self._ui(self.overlay.say, "Asking Hermes…", timeout + 5)
        ok, answer = ask_hermes(request, self.cfg)
        if not ok:
            self._fail(answer)
            return

        self._ui(self.overlay.say, answer, 14)
        self._ui(self.overlay.set_state, "speaking")
        self._speak(answer)
        self.history.append({"role": "user", "text": transcript})
        self.history.append({"role": "jarvis", "text": answer})
        self.history = self.history[-8:]
        self._settle()

    # ---------------------------------------------------------- safe actions
    def _stop_requested(self):
        """Stop speech and cancel any pending question right away."""
        self.player.stop()
        self._clear_pending()
        with self._confirm_lock:
            self._pending_confirm = None
            self._confirm_until = 0.0
        if self.overlay is not None:
            self._ui(self.overlay.bandit_done, False)
            self._ui(self.overlay.clear_text)
            self._ui(self.overlay.set_state, "idle")
            self._ui(self.overlay.say, "Stopped.", 4)

    def _run_actions(self, actions, shot, assume_confirmed: bool = False,
                     announce_failure: bool = True):
        details = self.executor.run(actions, shot, assume_confirmed=assume_confirmed)
        for detail in details:
            print(f"jarvis: {detail}", flush=True)
        pending = self.executor.take_confirmation()
        if pending is not None:
            timeout = float(self.cfg.get("actions", {}).get("confirm_timeout_s", 30))
            with self._confirm_lock:
                self._pending_confirm = {
                    "action": pending["action"],
                    "remaining": pending.get("remaining") or [],
                    "shot": shot,
                }
                self._confirm_until = time.time() + max(5.0, timeout)
            message = f"{pending['reason']}. Should I do it? Yes or no."
            if self.overlay is not None:
                self._ui(self.overlay.say, message, 20)
            self._speak(message)
            return details
        if announce_failure:
            failures = [d for d in details if d.startswith(("failed:", "refused:"))]
            if failures:
                reason = failures[-1].split(": ", 1)[-1].strip()
                message = f"That did not work: {reason[:110]}"
                if self.overlay is not None:
                    self._ui(self.overlay.say, message, 10)
                self._speak(message)
        return details

    def confirmation_reply_open(self) -> bool:
        with self._confirm_lock:
            if self._pending_confirm is None:
                return False
            if time.time() > self._confirm_until:
                self._pending_confirm = None
                return False
            return True

    def looks_like_confirmation_reply(self, transcript: str) -> bool:
        with self._confirm_lock:
            pending = self._pending_confirm
        return pending is not None and self._cleanup_answer(transcript) is not None

    def _confirm_reply(self, transcript: str) -> bool:
        """Consume yes/no for a risky action waiting at the safety gate."""
        with self._confirm_lock:
            pending = self._pending_confirm
            if pending is None:
                return False
            if time.time() > self._confirm_until:
                self._pending_confirm = None
                return False
        answer = self._cleanup_answer(transcript)
        if answer is None:
            # Some other request arrived: drop the stale question rather than
            # letting a later "yes" run it by accident.
            with self._confirm_lock:
                self._pending_confirm = None
            return False
        with self._confirm_lock:
            self._pending_confirm = None
            self._confirm_until = 0.0
        if answer == "no":
            message = "Okay, cancelled."
            if self.overlay is not None:
                self._ui(self.overlay.say, message, 6)
            self._speak(message)
            return True
        actions = [pending["action"]] + list(pending.get("remaining") or [])
        if self.overlay is not None:
            self._ui(self.overlay.set_state, "acting")
        details = self._run_actions(actions, pending.get("shot"), assume_confirmed=True,
                                    announce_failure=False)
        if not self.confirmation_reply_open():
            bad = [d for d in details if d.startswith(("failed:", "refused:", "needs confirmation:"))]
            message = "Done." if not bad else "I could not do that: " + bad[-1][:100]
            if self.overlay is not None:
                self._ui(self.overlay.say, message, 8)
            self._speak(message)
        return True

    # ---------------------------------------------------------- idle cleanup
    def start_idle_watcher(self):
        """Start the optional desktop cleanup watcher after the overlay exists."""
        opts = self.cfg.get("idle_cleanup", {}) or {}
        if not opts.get("enabled", True):
            print("jarvis: idle cleanup off in config", flush=True)
            return
        if self.overlay is None or self._idle_thread is not None:
            return
        self._idle_watcher = IdleWatcher(opts)
        self._idle_stop.clear()
        self._idle_thread = threading.Thread(
            target=self._idle_loop, daemon=True, name="jarvis-idle")
        self._idle_thread.start()
        print(
            "jarvis: idle cleanup on "
            f">= {int(opts.get('min_memory_mb', 500))} MB, "
            f"{int(opts.get('idle_minutes', 10))} min idle, "
            f"{int(opts.get('confirm_minutes', 5))} min confirmation",
            flush=True,
        )

    def _idle_loop(self):
        opts = self.cfg.get("idle_cleanup", {}) or {}
        interval = max(10, int(opts.get("check_interval_s", 60)))
        while not self._idle_stop.wait(interval):
            try:
                self._idle_tick()
            except Exception as exc:  # noqa: BLE001 - a scan must never stop the daemon
                print(f"jarvis: idle scan failed: {exc}", flush=True)

    def _idle_tick(self):
        with self._cleanup_lock:
            pending = self._pending_cleanup
        now = time.time()
        if pending is not None:
            self._resume_pending(pending, now)
            return
        if self.busy or self.voice.listening or self.player.busy():
            return
        if self._idle_watcher is None:
            return
        for target in self._idle_watcher.scan():
            with self._cleanup_lock:
                if self._cleanup_snooze.get(target.key, 0.0) > now:
                    continue
            safe, _reason = self._idle_watcher.still_safe(target)
            if not safe:
                continue
            self._ask_cleanup(target)
            return

    def _ask_cleanup(self, target: Target):
        opts = self.cfg.get("idle_cleanup", {}) or {}
        minutes = max(1, int(opts.get("confirm_minutes", 5)))
        reply_s = max(5, int(opts.get("reply_window_s", 30)))
        now = time.time()
        with self._cleanup_lock:
            self._pending_cleanup = PendingCleanup(
                target=target, asked_at=now, deadline=now + minutes * 60)
            self._cleanup_reply_until = now + reply_s
        message = (
            f"{target.label} is using about {format_size(target.rss_mb)} and has "
            f"been idle for {target.idle_minutes} minutes. Should I close it? "
            "Yes or no."
        )
        print(f"jarvis: idle prompt: {message}", flush=True)
        self._ui(self.overlay.bandit, target.center[0], target.center[1],
                 target.label, 8.0)
        self._ui(self.overlay.say, message, 20)
        self._speak(message)

    def _resume_pending(self, pending: PendingCleanup, now: float):
        """Keep waiting, cancel on use, or close when the five minutes expire."""
        if self._idle_watcher is None:
            self._clear_pending()
            return
        target = pending.target
        if not self._idle_watcher.window_exists(target.wid):
            self._clear_pending()
            self._ui(self.overlay.bandit_done, False)
            return
        safe, reason = self._idle_watcher.still_safe(target)
        if not safe:
            self._clear_pending()
            self._ui(self.overlay.bandit_done, False)
            print(f"jarvis: not closing {target.label}: {reason}", flush=True)
            if reason not in ("it already closed", "you're using it"):
                self._ui(self.overlay.say,
                         f"Leaving {target.label} open: {reason}.", 9)
            return
        if now >= pending.deadline:
            self._close_pending(target, automatic=True)

    @staticmethod
    def _cleanup_answer(transcript: str) -> Optional[str]:
        """Classify a reply as yes, no, or unrelated. No wins over yes."""
        text = " " + re.sub(r"[^a-z0-9']+", " ", transcript.lower()) + " "
        no = re.search(
            r"\b(no|nope|nah|don't|do not|keep|leave|not now|cancel|stop|snooze)\b",
            text,
        )
        if no:
            return "no"
        yes = re.search(
            r"\b(yes|yeah|yep|yup|sure|okay|ok|do it|go ahead|please do|get rid of it)\b",
            text,
        )
        if not yes and re.search(r"\bclose\b", text) and re.search(
                r"\b(it|them|that|this|window|app|terminal|document|browser)\b", text):
            yes = True
        return "yes" if yes else None

    def cleanup_reply_open(self) -> bool:
        """True for a short window where a bare yes/no is a valid answer."""
        with self._cleanup_lock:
            return (self._pending_cleanup is not None
                    and time.time() < self._cleanup_reply_until)

    def looks_like_cleanup_reply(self, transcript: str) -> bool:
        with self._cleanup_lock:
            pending = self._pending_cleanup
        return pending is not None and self._cleanup_answer(transcript) is not None

    def _cleanup_reply(self, transcript: str) -> bool:
        """Consume a yes/no meant for the pending cleanup prompt."""
        with self._cleanup_lock:
            pending = self._pending_cleanup
        if pending is None:
            return False
        answer = self._cleanup_answer(transcript)
        target = pending.target
        if answer == "no":
            self._clear_pending()
            minutes = max(1, int(self.cfg.get("idle_cleanup", {}).get(
                "snooze_minutes", 30)))
            with self._cleanup_lock:
                self._cleanup_snooze[target.key] = time.time() + minutes * 60
            self._ui(self.overlay.bandit_done, False)
            message = f"Okay, keeping {target.label} open."
            self._ui(self.overlay.say, message, 8)
            self._speak(message)
            return True
        if answer == "yes":
            self._close_pending(target, automatic=False)
            return True
        return False

    def _clear_pending(self):
        with self._cleanup_lock:
            self._pending_cleanup = None
            self._cleanup_reply_until = 0.0

    def _close_pending(self, target: Target, automatic: bool):
        if self._idle_watcher is None:
            self._clear_pending()
            return
        # A "yes" can arrive after the user has gone back to the window, or
        # after an editor/job made it unsafe. Re-check even for explicit yes.
        safe, reason = self._idle_watcher.still_safe(target)
        if not safe:
            self._clear_pending()
            self._ui(self.overlay.bandit_done, False)
            if reason != "it already closed":
                message = f"Leaving {target.label} open: {reason}."
                self._ui(self.overlay.say, message, 9)
                self._speak(message)
                print(f"jarvis: not closing {target.label}: {reason}", flush=True)
            return
        self._clear_pending()
        if not self._idle_watcher.close_window(target.wid):
            self._ui(self.overlay.bandit_done, False)
            message = f"I couldn't close {target.label}."
            self._ui(self.overlay.say, message, 8)
            self._speak(message)
            return
        self._ui(self.overlay.bandit_done, True)
        message = (f"Five minutes up. Closing {target.label}." if automatic
                   else f"Closing {target.label}.")
        self._ui(self.overlay.say, message, 8)
        self._speak(message)
        print(f"jarvis: {'auto-' if automatic else ''}closing {target.label} "
              f"({format_size(target.rss_mb)}, {target.idle_minutes} min idle)",
              flush=True)
        threading.Thread(target=self._verify_close, args=(target,),
                         daemon=True, name="jarvis-idle-close").start()

    def _verify_close(self, target: Target):
        if self._idle_watcher is None:
            return
        if self._idle_watcher.wait_closed(target.wid):
            return
        message = (f"{target.label} is still open; it may be asking you to save.")
        self._ui(self.overlay.say, message, 10)
        print(f"jarvis: {message}", flush=True)

    def _speak(self, text: str):
        if not self.tts_on:
            return
        wav = self.speaker.synthesize(text)
        if wav:
            self.player.play(wav)

    def _settle(self):
        """Keep the bubble up until speech ends, then fade back to idle."""
        deadline = time.time() + 60
        while self.player.busy() and time.time() < deadline:
            time.sleep(0.15)
        time.sleep(0.25)
        if not self.voice.listening:
            self._ui(self.overlay.set_state, "idle")

    def _fail(self, message: str):
        print(f"jarvis: {message}", flush=True)
        self._ui(self.overlay.set_state, "error")
        self._ui(self.overlay.say, message[:140], 8)
        if self.tts_on and "key" not in message:
            self._speak("I hit a problem. " + message[:120])

    # ------------------------------------------------------------------ hotkeys
    def install_hotkeys(self):
        from .hotkeys import Hotkeys
        voice = self.cfg["voice"]
        self._hotkeys = Hotkeys(
            talk_combo=voice.get("hotkey", "<ctrl>+<alt>+space"),
            extra={voice.get("autofill_hotkey", "<ctrl>+<alt>+f"): self.on_autofill},
            on_talk_press=self.on_talk_pressed,
            on_talk_release=self.on_talk_released,
        )
        self._hotkeys.start()
