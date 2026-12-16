"""Brain: talks to OmniRoute (OpenAI-compatible), runs tool loops.

Keeps the last 10 turns in memory. On a phone error, a connection
error, or an unknown tool, it returns a plain, cute sentence so
the face can show the dizzy state instead of breaking.
"""

import json
import os
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import config
import expressions
import shizuku_tasker

# Conversation memory survives a server restart (Super-LOOI idea:
# tasks and chats are saved on the device and restored on open).
STATE_FILE = Path(__file__).resolve().parent / "state" / "conversation.json"

SYSTEM_PROMPT = (
    "You are a cute desk-buddy AI on a phone stand. Helpful, playful, "
    "concise, attentive. Speak in short natural sentences for voice "
    "output: no markdown, no lists, no long paragraphs. You can act "
    "on the phone with tools: open apps, tap or type on screen, read "
    "the screen, change wifi/bluetooth/brightness, control media, "
    "set timers, check battery. Use a tool when the user asks you to "
    "do something on the phone. After a tool runs, confirm in one "
    "short sentence. If a tool fails, say so kindly in one sentence. "
    "Never invent a result you did not see from a tool."
)

MAX_TURNS = 10
history = []  # user/assistant turns only; system prompt is added per call


def _load_history():
    try:
        data = json.loads(STATE_FILE.read_text())
        if isinstance(data, list):
            history.extend([t for t in data if isinstance(t, dict)][:MAX_TURNS * 2])
    except (OSError, ValueError):
        pass


def _save_history():
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(history[-MAX_TURNS * 2:], indent=2) + "\n")
    except OSError:
        pass


_load_history()

# Face expressions (Super-LOOI idea, fresh Buddy code): the LLM may
# ask for a mood with the set_expression tool. Moods resolve to the
# 72-mood library in expressions.py; the chat replies carry the full
# recipe so the face page can draw it. No Super-LOOI code is used
# (GPL-3.0 licence).
EXPRESSION_STATES = {
    "happy": "happy", "joyful": "happy", "laughing": "happy",
    "love": "happy", "shy": "happy", "proud": "happy",
    "curious": "listening", "listening": "listening", "attentive": "listening",
    "thinking": "thinking", "aha": "thinking", "eureka": "thinking",
    "speaking": "speaking", "excited": "speaking",
    "sleepy": "sleepy", "tired": "sleepy", "sleeping": "sleepy",
    "confused": "dizzy", "dizzy": "dizzy", "alarmed": "dizzy",
    "working": "executing", "focused": "executing",
    "calm": "idle", "neutral": "idle",
}
MOOD_HINT = (
    "available moods: neutral, listening, thinking, speaking, curious, "
    "aha, confused, wave_bye, happy, laughing, wink, love, shy, starry, "
    "proud, kitty, zen, pouty, sad, shocked, dizzy, mischievous, sleepy, "
    "yawn, music, focus, reading, celebrate, bored, coding, searching, "
    "done, warn"
)
EXPRESSION_TOOLS = [
    {"type": "function", "function": {
        "name": "set_expression",
        "description": ("Show a face mood for a few seconds (1-6s). "
                        + MOOD_HINT + "."),
        "parameters": {"type": "object", "properties": {
            "mood": {"type": "string"},
            "seconds": {"type": "integer"}}, "required": ["mood"]}}},
]


def resolve_expression(mood, seconds=None):
    """Mood name + seconds -> (base state, clamped seconds, recipe)."""
    recipe = expressions.payload_for(mood, seconds)
    return recipe["base"], recipe["seconds"], recipe


def _headers():
    h = {"Content-Type": "application/json"}
    if config.OMNIROUTE_API_KEY:
        h["Authorization"] = f"Bearer {config.OMNIROUTE_API_KEY}"
    return h


def _post(path, payload, timeout=60):
    url = config.OMNIROUTE_BASE_URL + path
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers=_headers(), method="POST")
    last = None
    for attempt in range(3):  # OmniRoute can give a short 503. Try again.
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "ignore") or "{}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "ignore")[:300]
            last = RuntimeError(f"OmniRoute not answering at {url}: HTTP {exc.code}: {body}")
            if exc.code not in (429, 502, 503, 504) or attempt == 2:
                raise last from exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last = RuntimeError(f"OmniRoute not answering at {url}: {exc}")
            if attempt == 2:
                raise last from exc
        time.sleep(1.5 * (attempt + 1))
    raise last


def health() -> dict:
    """GET /models. Used by the server status line and the drawer."""
    url = config.OMNIROUTE_BASE_URL + "/models"
    req = urllib.request.Request(url, headers=_headers())
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
        models = [m.get("id") for m in body.get("data", []) if m.get("id")]
        return {"ok": True, "models": models[:40], "base_url": config.OMNIROUTE_BASE_URL}
    except Exception as exc:  # noqa: BLE001 - report, never crash the face
        return {"ok": False, "error": str(exc), "base_url": config.OMNIROUTE_BASE_URL}


# --- voice to text: same local model as Jarvis (faster-whisper "small") ---
# Loaded once in the background and kept warm. The cloud Whisper path
# stays as a fallback for a true on-phone (Termux) run.
_stt_model = None
_stt_lock = threading.Lock()
_stt_loading = threading.Event()
_stt_error = None


def _stt_load():
    global _stt_model, _stt_error
    try:
        from faster_whisper import WhisperModel
        _stt_model = WhisperModel(config.STT_MODEL, device="cpu", compute_type="int8")
    except Exception as exc:  # noqa: BLE001 - reported in the reply text
        _stt_error = f"{type(exc).__name__}: {exc}"


def _stt_warm():
    if _stt_model is not None or _stt_loading.is_set():
        return
    _stt_loading.set()
    def run():
        try:
            _stt_load()
        finally:
            _stt_loading.clear()
    threading.Thread(target=run, daemon=True, name="buddy-stt-warm").start()


def _local_transcribe(audio_bytes: bytes) -> str:
    """Decode the clip with ffmpeg, then faster-whisper. Same steps as jarvis/stt.py."""
    if _stt_model is None:
        _stt_load()
    if _stt_model is None:
        raise RuntimeError(f"local voice model failed: {_stt_error}")
    fd, src = tempfile.mkstemp(suffix=".audio", prefix="buddy-stt-")
    os.write(fd, audio_bytes)
    os.close(fd)
    wav = src + ".wav"
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src,
                        "-ac", "1", "-ar", "16000", "-f", "wav", wav],
                       check=True, timeout=60)
        import soundfile as sf
        samples, _rate = sf.read(wav, dtype="float32")
        if getattr(samples, "ndim", 1) > 1:
            samples = samples.mean(axis=1)
    finally:
        for p in (src, wav):
            try:
                os.unlink(p)
            except OSError:
                pass
    with _stt_lock:
        segments, _info = _stt_model.transcribe(
            samples, language=None, beam_size=1, vad_filter=False,
            condition_on_previous_text=False)
        return " ".join(seg.text.strip() for seg in segments if seg.text).strip()


_stt_warm()


def transcribe(audio_bytes: bytes, filename="voice.webm") -> str:
    """Jarvis's local model first; cloud Whisper only if that fails."""
    if config.STT_ENABLED:
        try:
            return _local_transcribe(audio_bytes)
        except Exception:  # noqa: BLE001 - fall through to the cloud path
            pass
    boundary = "----companionboundary"
    parts = []
    def field(name, value):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="{name}"\r\n\r\n{value}\r\n'.encode())
    field("model", config.OMNIROUTE_WHISPER_MODEL)
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="file"; filename="{filename}"\r\n'
        "Content-Type: audio/webm\r\n\r\n".encode() + audio_bytes + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    body = b"".join(parts)
    url = config.OMNIROUTE_BASE_URL + "/audio/transcriptions"
    headers = _headers()
    headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        out = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    return (out.get("text") or "").strip()


def _remember(role, content):
    history.append({"role": role, "content": content})
    while len(history) > MAX_TURNS * 2:
        history.pop(0)
    _save_history()


def chat(user_text: str, on_status=None) -> dict:
    """One user turn. Returns {text, state, tools_run, error?}.

    on_status(state_str) is called for thinking/executing UI states
    when the server wants live updates (WebSocket broadcast).
    """
    def status(state):
        if on_status:
            on_status(state)

    text = (user_text or "").strip()
    if not text:
        return {"text": "I did not hear anything. Tap me and try again.",
                "state": "idle", "tools_run": []}
    _remember("user", text)
    status("thinking")
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + list(history)
    tools_run = []
    expr_recipe_holder = []
    expr_state_holder = []
    # Reasoning models behind auto/* spend most output tokens on hidden
    # thinking. A small max_tokens leaves content empty. Give room.
    max_tokens = 1200
    try:
        for _ in range(6):  # tool loop: model -> tool -> model ...
            resp = _post("/chat/completions", {
                "model": config.OMNIROUTE_MODEL,
                "messages": messages,
                "tools": shizuku_tasker.TOOLS + EXPRESSION_TOOLS,
                "tool_choice": "auto",
                "temperature": 0.7,
                "max_tokens": max_tokens,
            })
            choice = (resp.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            calls = message.get("tool_calls") or []
            if not calls:
                reply = (message.get("content") or "").strip()
                if not reply and choice.get("finish_reason") == "length":
                    # Thinking ate the budget. Retry once with more room.
                    max_tokens = 2500
                    continue
                break
            messages.append(message)
            for call in calls:
                fn = call.get("function") or {}
                name = fn.get("name") or ""
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                status("executing")
                if name == "set_expression":
                    expr_state, expr_secs, expr_recipe = resolve_expression(
                        args.get("mood"), args.get("seconds"))
                    if on_status:
                        on_status(expr_state)
                    result = {"ok": True, "state": expr_state,
                              "seconds": expr_secs, "mood": expr_recipe["name"],
                              "recipe": expr_recipe}
                    expr_recipe_holder.append(expr_recipe)
                else:
                    result = shizuku_tasker.call_tool(name, args)
                tools_run.append({"tool": name, "args": args, "ok": result.get("ok")})
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id") or name,
                    "content": json.dumps(result)[:3000],
                })
            status("thinking")
        else:
            reply = "I got stuck in a loop. Sorry, say that again?"
    except RuntimeError as exc:
        reply = "I cannot reach my brain right now. Check OmniRoute, then try again."
        return {"text": reply, "state": "dizzy", "tools_run": tools_run,
                "error": str(exc)}
    if not reply:
        reply = "Hmm, I have no words for that. Ask me again?"
    _remember("assistant", reply)
    out = {"text": reply, "state": "speaking", "tools_run": tools_run}
    if expr_recipe_holder:
        out["expression"] = expr_recipe_holder[-1]
    return out
