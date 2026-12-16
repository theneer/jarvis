"""Configuration, credentials and the personal profile Jarvis may type for you."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any, Dict

CONFIG_DIR = Path(os.environ.get("JARVIS_CONFIG_DIR", Path.home() / ".config" / "jarvis"))
STATE_DIR = Path(os.environ.get("JARVIS_STATE_DIR", Path.home() / ".local" / "state" / "jarvis"))
CONFIG_PATH = CONFIG_DIR / "config.json"
ENV_PATH = CONFIG_DIR / "env"
PROFILE_PATH = CONFIG_DIR / "profile.json"
MEMORY_PATH = CONFIG_DIR / "memory.json"
LOG_PATH = STATE_DIR / "jarvis.log"

DEFAULTS: Dict[str, Any] = {
    "agent": {
        # Freefall-style loop: act, take a fresh screenshot, verify, then
        # choose the next step. Bounded so a stuck model cannot loop forever.
        "max_steps": 5,
        "max_seconds": 120,
    },
    "gateway": {
        "base_url": "http://localhost:20128/v1",
        # OmniRoute routes per request and some routes hang or answer empty, so we
        # walk a chain with a short leash per attempt and take the first usable reply.
        "models": [
            "gemini/gemini-3.1-flash-lite",
            "auto/best-coding",
            "gemini/gemini-3-flash-preview",
            "gemini/gemini-3.7-flash",
            "auto/best-chat",
            "auto/vision",
        ],
        "timeout_s": 45,
        "attempt_timeout_s": 15,
        # Reasoning tokens count towards this budget; at 600 an autofill reply
        # with six fields was truncated mid-JSON and rejected as unusable.
        "max_tokens": 1200,
        "temperature": 0.2,
    },
    "hermes": {
        # Explicit "ask Hermes" / "use Hermes" turns delegate to the local
        # Hermes agent. Jarvis's own OmniRoute brain still handles everything
        # else, including screen reading and desktop actions.
        "enabled": True,
        "binary": "hermes",
        "cwd": "~",              # where delegated work runs; set to a project if needed
        "timeout_s": 120,
    },
    "hub": {
        # The phone talks to this port, so it is the only thing that listens.
        # Loopback until you pair a phone, then set bind to 0.0.0.0.
        "enabled": True,
        "bind": "127.0.0.1",
        "port": 8765,
    },
    "phone": {
        # The phone has no brain. It is given concrete actions, and anything
        # irreversible comes back as a question before it happens.
        "enabled": True,
        "device": "phone",
        "step_timeout_s": 25,
        "task_deadline_s": 300,
    },
    "idle_cleanup": {
        # Ask before closing a memory-heavy window that has been idle for a
        # while. Only normal app windows are considered. Browser windows are
        # opt-in whole-window targets; browser-extension/ handles tabs.
        "enabled": True,
        "check_interval_s": 60,
        "min_memory_mb": 500,
        "idle_minutes": 10,
        "confirm_minutes": 5,
        "reply_window_s": 30,
        "graceful_timeout_s": 8,
        "snooze_minutes": 30,
        "allow_terminals": True,
        # Opt-in only: a whole-window close takes every tab with it.
        "allow_browsers": False,
    },
    "voice": {
        "hotkey": "<ctrl>+<alt>+space",
        "autofill_hotkey": "<ctrl>+<alt>+f",
        "tts": True,
        "piper_model": "en_US-lessac-medium",
        "stt_model": "small",
        "language": None,          # None = auto detect (handles Hindi/Hinglish)
        "max_record_s": 25,
        "mic_gain_percent": 70,     # applied at startup; 0 disables
        "latch_after_ms": 400,     # a quick tap keeps listening until the next tap
        "beep": True,
        "wake_word": {
            "enabled": True,
            "model": "hey_jarvis",
            "threshold": 0.9,
            "patience": 2,              # consecutive frames above threshold
            "chime": True,              # blip when the wake word lands
            # The acoustic model only knows "hey jarvis". Anything else is caught
            # by transcribing idle utterances and regex-matching the phrase, so
            # "hi jarvis", "jarvis, open chrome" and a bare "hello" all work.
            "phrase_fallback": True,
            "allow_bare_greeting": True,
            "utterance_silence_ms": 500,
            "rms_threshold": 0.005,     # floor; the live gate adapts to the noise floor
            "margin_db": 12,            # speech must be this far above room noise
            "min_db": -45,              # absolute speech floor in dBFS
            "noise_escape_ms": 750,     # steady fan/hum this long ends the command
            "noise_escape_db": 10,      # at least this far below loudest speech
            "noise_steady_db": 6,       # and steady within this dB range
            "min_speech_ms": 400,
            "silence_ms": 650,          # this much quiet ends the command
            "no_speech_timeout_ms": 5000,
            "max_command_ms": 15000,
        },
    },
    "screen": {
        "max_width": 1100,
        "jpeg_quality": 65,
    },
    "overlay": {
        # "cat" uses the original oneko sprites, "kitten3d" is the optional
        # GLB renderer, and "orb" is the old glowing sphere.
        "style": "cat",
        "click_through": True,   # clicks outside the cat pass through
        "interactive": True,     # click/pet the cat for hearts and a purr
        "orb_radius": 13,
        "cat_size": 72,           # px; the 3D kitten is framed a little larger
        "follow_cursor": False,  # False = independent desktop wandering
        "show_bubble": True,
        "bubble_seconds": 9,
        "sleep_after_s": 45,      # a long still spell lets the cat nap; 0 disables
        "water_reminder_minutes": 45,  # gentle hydration nudge; 0 disables
        "water_message": "Water break? 💧",
        "health_reminder_minutes": 60,  # gentle stretch/eyes check-in; 0 disables
        "health_message": "Quick check-in: stretch, rest your eyes, and take a breath. 🌿",
        "move_cursor_to_point": True,
    },
    "actions": {
        "allow_shell": True,
        "instant_commands": True,   # simple phrases run locally without the model
        "confirm_risky": True,      # ask before delete/send/system-changing actions
        "confirm_timeout_s": 30,
        "typing_delay_ms": 6,
        "action_timeout_s": 12,
        # Refused even when allow_shell is on: the words that end a workday.
        "deny_patterns": [
            r"\brm\s+-[a-z]*r[a-z]*f?r?f?\s+/(?:\s|$)",
            r"\brm\s+-rf\s+~",
            r"\bmkfs(\.\w+)?\b",
            r"\bdd\s+if=",
            r"\bshutdown\b",
            r"\breboot\b",
            r"\bpoweroff\b",
            r":\(\)\s*\{",
        ],
    },
    "profile": {
        # Inline facts take precedence over profile.json for small answers.
        "facts": {},
    },
    "memory": {
        # What Jarvis picks up about you and reuses instead of asking again.
        # Only the facts relevant to the current sentence are sent each turn,
        # and they are capped, so memory does not inflate the prompt.
        "enabled": True,
        "max_facts": 40,
        "limit_items": 6,
        "limit_chars": 320,
    },
}


def _deep_merge(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> Dict[str, Any]:
    cfg = copy.deepcopy(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            cfg = _deep_merge(cfg, json.loads(CONFIG_PATH.read_text()))
        except Exception as exc:  # a broken config must not stop the daemon
            print(f"jarvis: ignoring unreadable config ({exc})")
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")


def api_key(cfg: Dict[str, Any]) -> str:
    """Env var > ~/.config/jarvis/env > market-agent's env.txt (this machine)."""
    for var in ("JARVIS_OMNIROUTE_KEY", "OMNIROUTE_API_KEY", "OPENAI_API_KEY"):
        if os.environ.get(var):
            return os.environ[var].strip()
    for path in (ENV_PATH, Path.home() / "market-agent" / "env.txt"):
        try:
            for line in path.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                if "=" in line:
                    _, _, value = line.partition("=")
                    value = value.strip().strip('"').strip("'")
                    if value.startswith("sk-"):
                        return value
                elif line.startswith("sk-"):
                    return line
        except OSError:
            continue
    return ""


def load_profile(cfg: Dict[str, Any]) -> Dict[str, Any]:
    profile: Dict[str, Any] = {}
    if PROFILE_PATH.exists():
        try:
            profile = json.loads(PROFILE_PATH.read_text())
        except Exception as exc:
            print(f"jarvis: ignoring unreadable profile ({exc})")
    profile = _deep_merge(profile, cfg.get("profile", {}) or {})
    return profile


def ensure_config_files() -> None:
    """Create config/profile/env skeletons so the first run is debuggable."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        save_config(DEFAULTS)
    if not PROFILE_PATH.exists():
        PROFILE_PATH.write_text(json.dumps({
            "full_name": "",
            "first_name": "",
            "last_name": "",
            "email": "",
            "phone": "",
            "address": "",
            "city": "",
            "state": "",
            "pincode": "",
            "country": "India",
            "date_of_birth": "",
            "company": "",
            "job_title": "",
            "website": "",
            "linkedin": "",
            "github": "",
            "username": "",
            "notes": "",
        }, indent=2) + "\n")
        PROFILE_PATH.chmod(0o600)
    if not MEMORY_PATH.exists():
        MEMORY_PATH.write_text('{\n  "facts": {}\n}\n')
        MEMORY_PATH.chmod(0o600)
    if not ENV_PATH.exists():
        ENV_PATH.write_text("# OmniRoute key. Written by install.sh, or paste your own:\n# JARVIS_OMNIROUTE_KEY=sk-...\n")
        ENV_PATH.chmod(0o600)
