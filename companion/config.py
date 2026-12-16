"""Central settings for the desk companion.

Copy .env.example to .env and edit it, or set real environment
variables in Termux. The server reads this file on startup only.
"""

import os
from pathlib import Path

BASE = Path(__file__).resolve().parent


def _load_dotenv():
    """companion/.env next to this file, set only if not already set."""
    path = BASE / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


def _env(name, default=""):
    return os.environ.get(name, default).strip()


# OmniRoute: OpenAI-compatible gateway. On this PC it listens on
# http://127.0.0.1:20128/v1 (change here or in .env when it runs
# on the phone / another host). Empty key means "no key needed".
OMNIROUTE_BASE_URL = _env("OMNIROUTE_BASE_URL", "http://127.0.0.1:20128/v1").rstrip("/")
OMNIROUTE_API_KEY = _env("OMNIROUTE_API_KEY", "")
OMNIROUTE_MODEL = _env("OMNIROUTE_MODEL", "auto/best-chat")
# Model tiers (idea from Super-LOOI: pick the model by job, not one
# model for all). chat = daily talk, fast = tiny jobs, reason = stocks
# and hard questions. All values come from the OmniRoute model list.
OMNIROUTE_FAST_MODEL = _env("OMNIROUTE_FAST_MODEL", "auto/best-fast")
OMNIROUTE_REASON_MODEL = _env("OMNIROUTE_REASON_MODEL", "auto/best-reasoning")
OMNIROUTE_WHISPER_MODEL = _env("OMNIROUTE_WHISPER_MODEL", "whisper-1")
# Voice-to-text uses the same local model as Jarvis: faster-whisper "small".
# No cloud key is needed, and Hindi/Hinglish work with auto language.
STT_MODEL = _env("COMPANION_STT_MODEL", "small")
STT_ENABLED = _env("COMPANION_STT", "1") not in ("0", "false", "no")

HOST = _env("COMPANION_HOST", "0.0.0.0")
PORT = int(_env("COMPANION_PORT", "8000") or "8000")

# Voice: edge-tts voice name, and the fallback local command.
TTS_VOICE = _env("COMPANION_TTS_VOICE", "en-IN-NeerjaNeural")
TTS_ENABLED = _env("COMPANION_TTS", "1") not in ("0", "false", "no")

# rish (Shizuku shell) on the phone. When RISH is empty the tasker
# falls back to `adb shell` from a PC, which is how this was tested.
RISH = _env("COMPANION_RISH", "")
ADB_SERIAL = _env("COMPANION_ADB_SERIAL", "192.168.1.13:5555")

# Safety: shell lines must contain one of these starts, or be a
# name-free read. This stops the LLM from running arbitrary commands.
RISH_WHITELIST = (
    "monkey -p ",
    "pm list packages",
    "input tap ",
    "input swipe ",
    "input text ",
    "input keyevent ",
    "svc wifi ",
    "cmd bluetooth_manager ",
    "cmd notification set_dnd ",
    "settings put system screen_brightness",
    "settings get system screen_brightness",
    "dumpsys battery",
    "am start -a android.intent.action.SET_TIMER",
    "uiautomator dump",
    "cat /sdcard/window_dump.xml",
    "getprop ro.product.model",
    "termux-battery-status",
    "termux-notification-list",
    "termux-brightness",
    "termux-wifi-connectioninfo",
    "termux-telephony-deviceinfo",
)

# Common spoken names -> Android package names. launch_app also
# searches installed packages when a name is not listed here.
APP_ALIASES = {
    "youtube": "com.google.android.youtube",
    "youtube create": "com.google.android.apps.youtube.producer",
    "yt create": "com.google.android.apps.youtube.producer",
    "spotify": "com.spotify.music",
    "whatsapp": "com.whatsapp",
    "chrome": "com.android.chrome",
    "camera": "com.sec.android.app.camera",
    "settings": "com.android.settings",
    "termux": "com.termux",
    "shizuku": "moe.shizuku.privileged.api",
}
