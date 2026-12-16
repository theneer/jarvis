"""FastAPI server: REST + WebSocket + the face page.

Run:  uvicorn main:app --host $COMPANION_HOST --port $COMPANION_PORT
States pushed to the face: idle, listening, thinking, speaking,
happy, sleepy, executing, dizzy.
"""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

from fastapi import FastAPI, File, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

import config
import expressions
import omniroute_brain
import shizuku_tasker

BASE = Path(__file__).resolve().parent
INDEX = BASE / "static" / "index.html"

app = FastAPI(title="Desk Companion")
_clients = set()
_last_logs = []


def log_line(text):
    _last_logs.append(text)
    del _last_logs[:-100]


async def broadcast(payload: dict):
    msg = json.dumps(payload)
    dead = []
    for ws in list(_clients):
        try:
            await ws.send_text(msg)
        except Exception:  # noqa: BLE001 - drop dead sockets quietly
            dead.append(ws)
    for ws in dead:
        _clients.discard(ws)


def speak_clip(text: str):
    """Make one voice clip for the phone page. Return mp3 bytes or None.

    The sound plays in the Buddy page on the phone. It does not play
    on this PC. Termux voice is only a fallback for a true on-phone run.
    """
    if not config.TTS_ENABLED or not text.strip():
        return None
    exe = shutil.which("edge-tts") or str(BASE / ".venv" / "bin" / "edge-tts")
    if Path(exe).exists():
        out = BASE / "tts.mp3"
        log_line(f"tts: make voice clip {config.TTS_VOICE}")
        try:
            proc = subprocess.run(
                [exe, "--voice", config.TTS_VOICE, "--text", text[:600],
                 "--write-media", str(out)],
                capture_output=True, text=True, timeout=40)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode == 0 and out.exists() and out.stat().st_size > 0:
            return out.read_bytes()
    return None


def speak(text: str):
    """True phone-only fallback (Termux voice). Page voice uses speak_clip()."""
    if not config.TTS_ENABLED or not text.strip():
        return ""
    termux_tts = shutil.which("termux-tts-speak")
    if termux_tts:
        subprocess.Popen([termux_tts, text[:600]],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "termux-tts"
    return ""


@app.get("/")
async def index():
    return FileResponse(INDEX, media_type="text/html")


@app.get("/api/status")
async def status():
    omni = await asyncio.to_thread(omniroute_brain.health)
    phone = await asyncio.to_thread(shizuku_tasker.shizuku_status)
    batt = await asyncio.to_thread(shizuku_tasker.check_device_status)
    return {"omniroute": omni, "phone": phone, "battery": batt,
            "model": config.OMNIROUTE_MODEL, "logs": _last_logs[-30:]}


@app.get("/api/models")
async def models():
    return JSONResponse(await asyncio.to_thread(omniroute_brain.health))


@app.get("/api/expressions")
async def expression_list():
    """All face moods + recipes, so the page draws any mood the brain asks for."""
    return {"names": expressions.all_names(),
            "tints": expressions.TINTS,
            "recipes": {n: expressions.payload_for(n)
                        for n in expressions.all_names()}}


@app.post("/api/chat")
async def chat(req: Request):
    body = await req.json()
    text = (body or {}).get("text", "")
    loop = asyncio.get_running_loop()
    holder = {}

    def on_status(state, recipe=None):
        holder["state"] = state
        payload = {"type": "state", "state": state}
        if recipe:
            payload["expression"] = recipe
        asyncio.run_coroutine_threadsafe(broadcast(payload), loop)

    result = await asyncio.to_thread(omniroute_brain.chat, text, on_status)
    log_line(f"chat: {text[:80]} -> {result['text'][:120]}")
    # Voice plays in the Buddy page on the phone, never on this PC.
    clip = None
    if result.get("state") != "dizzy" and not result.get("error"):
        clip = await asyncio.to_thread(speak_clip, result["text"])
    how = "page-tts" if clip else await asyncio.to_thread(speak, result["text"])
    body = {**result, "tts": how}
    if clip:
        import base64
        body["tts_audio"] = base64.b64encode(clip).decode()
    return body


@app.post("/api/tts")
async def tts_clip(req: Request):
    """Make a voice clip for the page. The page plays the sound."""
    body = await req.json()
    clip = await asyncio.to_thread(speak_clip, (body or {}).get("text", ""))
    if not clip:
        return JSONResponse({"ok": False, "error": "voice clip failed"}, status_code=502)
    return Response(clip, media_type="audio/mpeg")


@app.post("/api/transcribe")
async def transcribe(file: UploadFile = File(...)):
    data = await file.read()
    try:
        text = await asyncio.to_thread(omniroute_brain.transcribe, data,
                                       file.filename or "voice.webm")
        return {"ok": True, "text": text}
    except Exception as exc:  # noqa: BLE001 - face shows dizzy, tells the user
        log_line(f"stt failed: {exc}")
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)


@app.post("/api/tool")
async def tool(req: Request):
    """Direct tool call from the drawer quick buttons (no LLM)."""
    body = await req.json()
    name = (body or {}).get("tool", "")
    args = (body or {}).get("args", {})
    result = await asyncio.to_thread(shizuku_tasker.call_tool, name, args)
    log_line(f"tool: {name} ok={result.get('ok')}")
    return {"tool": name, "result": result}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    _clients.add(ws)
    try:
        await ws.send_text(json.dumps(
            {"type": "state", "state": "idle",
             "battery": await asyncio.to_thread(
                 shizuku_tasker.check_device_status)}))
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            kind = msg.get("type")
            if kind == "state":
                await broadcast({"type": "state", "state": msg.get("state", "idle")})
            elif kind == "chat":
                task = asyncio.create_task(chat({"text": msg.get("text", "")}))
                task.add_done_callback(lambda t: t.exception())  # keep quiet
                await broadcast({"type": "state", "state": "thinking"})
            elif kind == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        pass
    finally:
        _clients.discard(ws)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.HOST, port=config.PORT)
