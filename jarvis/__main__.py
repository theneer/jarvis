"""CLI entry point: `jarvis run`, `jarvis ask`, `jarvis doctor`, `jarvis autostart`."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .actions import TERMINALS
from .audio import has
from .brain import Brain
from .config import (CONFIG_PATH, ENV_PATH, LOG_PATH, MEMORY_PATH, PROFILE_PATH,
                     STATE_DIR, api_key, ensure_config_files, load_config,
                     load_profile, save_config)
from .prompt import SYSTEM, build_user_message
from .screen import capture
from .tools import capability_summary


def _mask(key: str) -> str:
    return f"{key[:7]}…{key[-4:]}" if len(key) > 12 else ("set" if key else "missing")


SYSTEMD_UNIT = "jarvis.service"
EXIT_ALREADY_RUNNING = 75      # systemd: do not restart, another daemon is up


def _launcher() -> Path:
    return Path(__file__).resolve().parents[1] / "bin" / "jarvis"


def _unit_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / SYSTEMD_UNIT


def _desktop_path() -> Path:
    return Path.home() / ".config" / "autostart" / "jarvis.desktop"


def _x_socket(display: str) -> Path | None:
    match = re.match(r"^(?:[^:]*)?:(\d+)", display or "")
    return Path(f"/tmp/.X11-unix/X{match.group(1)}") if match else None


def _adopt_display() -> bool:
    """Find the X server, because at boot the user manager has no DISPLAY.

    Guessing a display that is not up yet would start Gtk against a dead socket
    and crash seconds after boot, so wait for the real one instead.
    """
    socket = _x_socket(os.environ.get("DISPLAY", ""))
    if socket is not None and socket.exists():
        return True
    for number in range(10):
        candidate = Path(f"/tmp/.X11-unix/X{number}")
        if candidate.exists():
            os.environ["DISPLAY"] = f":{number}"
            auth = Path.home() / ".Xauthority"
            if auth.exists() and not os.environ.get("XAUTHORITY"):
                os.environ["XAUTHORITY"] = str(auth)
            return True
    return False


def _wait_for_display(seconds: float) -> bool:
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        if _adopt_display():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(1.0)


def _single_instance():
    """One daemon per machine: two would fight over the microphone.

    The returned handle must stay open for the life of the process; closing it
    releases the lock.
    """
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    handle = open(STATE_DIR / "daemon.lock", "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(f"{os.getpid()}\n")
    handle.flush()
    return handle


def _hub_url(cfg) -> str:
    hub = cfg.get("hub") or {}
    return f"http://127.0.0.1:{int(hub.get('port') or 8765)}"


def _hub_call(cfg, method: str, path: str, body=None, timeout: float = 45.0):
    """One request to this machine's hub. Returns (status, payload)."""
    import urllib.error
    import urllib.request

    from .server import device_token

    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(_hub_url(cfg) + path, data=data, method=method, headers={
        "Authorization": "Bearer " + device_token(),
        "X-Jarvis-Device": "desktop",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except ValueError:
            return exc.code, {"error": str(exc)}
    except (urllib.error.URLError, OSError) as exc:
        return 0, {"error": f"hub is not running ({exc})"}


def cmd_serve(args) -> int:
    """The hub on its own: mailbox and agent card, no brain attached."""
    from . import devices as dev
    from .config import STATE_DIR
    from .server import lan_url, serve

    cfg = load_config()
    registry = dev.Registry(STATE_DIR / "devices.json")
    tasks = dev.TaskStore()
    try:
        hub = serve(cfg, registry, tasks, turn_fn=None,
                    bind=getattr(args, "bind", None),
                    port=getattr(args, "port", None))
    except RuntimeError as exc:
        print(f"jarvis: {exc}", file=sys.stderr)
        return 1
    print(f"jarvis hub on http://{hub.bind}:{hub.port}")
    print(f"agent card: http://127.0.0.1:{hub.port}/.well-known/agent-card.json")
    print(f"phone would use: {lan_url(hub.port)}")
    print("no brain here (`/turn` answers 503); `jarvis run` serves the same hub with one.")
    print("ctrl-c to stop", flush=True)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        hub.stop()
        print("stopped")
        return 0


def cmd_phone(args) -> int:
    """Drive the paired phone from this terminal: status, read, task, ask."""
    cfg = load_config()
    device = getattr(args, "device", None) or (cfg.get("phone") or {}).get("device", "phone")
    what = getattr(args, "what", "status") or "status"
    value = list(getattr(args, "value", []) or [])

    if what == "token":
        from .server import device_token, lan_url

        hub_cfg = cfg.get("hub") or {}
        port = int(hub_cfg.get("port") or 8765)
        bind = str(hub_cfg.get("bind") or "127.0.0.1")
        print(f"server: {lan_url(port)}")
        print(f"token:  {device_token()}")
        if bind != "0.0.0.0":
            print(f"note:   hub binds {bind}; set hub.bind to 0.0.0.0 in config to reach "
                  f"it from the phone")
        print("\non the phone (Termux):")
        print(f"  python jarvis_phone.py setup {lan_url(port)} {device_token()} {device}")
        print("  termux-wake-lock && python jarvis_phone.py agent")
        return 0

    status, payload = _hub_call(cfg, "GET", "/health")
    if status != 200:
        print(f"jarvis: {payload.get('error')}; start it with `jarvis serve` or `jarvis run`")
        return 1
    if what == "status":
        for peer in payload.get("devices") or []:
            state = "online" if peer.get("online") else "offline"
            print(f"{peer['device']:<10} {state:<8} {peer.get('label', '')} "
                  f"[{', '.join(peer.get('capabilities') or [])[:80]}]")
        print(f"brain attached: {payload.get('turn')}")
        return 0

    # The configured name is only a hint: pair as "pixel" and "the phone"
    # should still mean that pixel, so fall back to the first paired phone.
    if not getattr(args, "device", None):
        peers = payload.get("devices") or []
        configured = (cfg.get("phone") or {}).get("device", "phone")
        if any(p.get("device") == configured for p in peers):
            device = configured
        else:
            phones = [p.get("device") for p in peers if p.get("kind") == "phone"]
            if not phones:
                print("no phone has paired yet; run `jarvis phone token` for the setup line")
                return 1
            device = phones[0]

    if what == "ask":
        text = " ".join(value).strip()
        if not text:
            print("usage: jarvis phone ask <words...>")
            return 2
        status, payload = _hub_call(cfg, "POST", "/turn", {"text": text}, timeout=120)
        print(payload.get("say") or payload.get("error") or f"no answer ({status})")
        return 0 if status == 200 else 1

    if what in ("read", "task"):
        if what == "read":
            action = {"type": "read_screen"}
        else:
            try:
                action = json.loads(" ".join(value))
            except ValueError as exc:
                print(f"that is not JSON: {exc}")
                return 2
            if not isinstance(action, dict) or not action.get("type"):
                print("an action needs at least {\"type\": ...}")
                return 2
        deadline = float((cfg.get("phone") or {}).get("task_deadline_s", 300))
        status, payload = _hub_call(cfg, "POST", "/a2a/tasks", {
            "intent": str(action.get("type")), "device": device,
            "payload": {"action": action}, "deadline_s": deadline,
        }, timeout=10)
        if status != 202:
            print(f"rejected: {payload.get('error') or status}")
            return 1
        task_id = payload["task"]["id"]
        waited = 0.0
        while waited < deadline:
            status, task = _hub_call(cfg, "GET", f"/a2a/tasks/{task_id}", timeout=10)
            state = (task or {}).get("state", "")
            if state in ("COMPLETED", "FAILED", "CANCELED", "REJECTED", "INPUT_REQUIRED"):
                break
            time.sleep(0.5)
            waited += 0.5
        result = (task or {}).get("result") or {}
        error = str(result.get("error") or "")
        detail = str(result.get("detail") or "")
        if state == "COMPLETED":
            print(f"[{state}] {detail or 'ok'}")
        else:
            print(f"[{state}] {error or detail or 'no detail'}")
            if detail and detail != error:  # the screen it saw is the useful part
                print(detail)
        if (task or {}).get("question"):
            print(f"asks: {task['question']}")
        return 0 if state == "COMPLETED" else 1

    print(f"unknown phone command {what!r}")
    return 2


def cmd_doctor(_args) -> int:
    ensure_config_files()
    cfg = load_config()
    key = api_key(cfg)
    brain = Brain(cfg)
    ok = True

    print("jarvis doctor")
    print(f"  config        {CONFIG_PATH}")
    print(f"  profile       {PROFILE_PATH} ({'filled' if load_profile(cfg).get('email') else 'empty — edit it'})")
    print(f"  log           {LOG_PATH}")
    from .memory import Memory
    from .sprites import missing_frames
    mcfg = cfg.get("memory", {}) or {}
    memory = Memory(MEMORY_PATH, int(mcfg.get("max_facts", 40)),
                    bool(mcfg.get("enabled", True)))
    print(f"  memory        {len(memory.items())} fact(s) in {MEMORY_PATH}"
          + ("" if mcfg.get("enabled", True) else "  (disabled in config)"))
    print("  autostart     "
          + (f"systemd {SYSTEMD_UNIT}" if _unit_path().exists()
             else "not installed — run ./bin/jarvis autostart"))
    print(f"  gateway       {cfg['gateway']['base_url']}  key {_mask(key)}")
    if not key:
        print("  !!  no OmniRoute key — put JARVIS_OMNIROUTE_KEY=sk-... in "
              f"{ENV_PATH}")
        ok = False

    health = brain.health()
    print(f"  gateway health {'up' if health.get('reachable') else 'DOWN'} "
          f"({health.get('error', 'http ' + str(health.get('url')))})")
    ok = ok and bool(health.get("reachable"))

    try:
        available = brain.models()
        wanted = cfg["gateway"]["models"]
        missing = [m for m in wanted if m not in available]
        print(f"  models         {len(available)} on gateway; chain "
              f"{len(wanted) - len(missing)}/{len(wanted)} present")
        for name in missing:
            print(f"                 !! missing: {name}")
    except Exception as exc:  # noqa: BLE001
        print(f"  models         could not list: {exc}")
        ok = False

    mic_ok = has("arecord")
    print(f"  microphone     arecord {'ok' if mic_ok else 'MISSING'}")
    ok = ok and mic_ok
    import re
    try:
        mix = subprocess.run(["amixer", "-c", "0", "sget", "Capture"],
                             capture_output=True, text=True, timeout=5).stdout
        pct = re.findall(r"\[(\d+)%\]", mix)
        gain = int(pct[0]) if pct else None
        print(f"  mic gain       {str(gain) + '%' if gain is not None else 'unknown'}"
              + ("  !! muted — amixer -c 0 sset Capture 80%" if gain == 0 else ""))
        ok = ok and gain != 0
    except Exception:
        print("  mic gain       unknown (amixer unavailable)")

    from .wake import WakeWord
    wake_cfg = cfg["voice"].get("wake_word", {}) or {}
    if wake_cfg.get("enabled", True):
        detector = WakeWord(wake_cfg.get("model", "hey_jarvis"),
                            float(wake_cfg.get("threshold", 0.6)))
        print(f"  wake word      \"hey jarvis\" "
              f"{'ready (threshold ' + str(wake_cfg.get('threshold', 0.6)) + ')' if detector.available else 'MISSING openWakeWord model'}")
        ok = ok and detector.available
    else:
        print("  wake word      disabled (hotkey only)")
    import importlib.util
    model = cfg["voice"]["stt_model"]
    if importlib.util.find_spec("faster_whisper") is None:
        print("  speech-to-text MISSING faster-whisper")
        ok = False
    else:
        cached = any((Path.home() / ".cache" / "huggingface" / "hub").glob(f"models--*whisper*{model}*"))
        print(f"  speech-to-text faster-whisper '{model}' "
              f"{'cached' if cached else 'will download on first use'}")

    from .tts import Speaker
    speaker = Speaker(cfg["voice"]["piper_model"])
    print(f"  voice          {'piper + ' + cfg['voice']['piper_model'] if speaker.available else 'MISSING piper/voice model'}")
    playback = "ffplay" if has("ffplay") else "aplay" if has("aplay") else ""
    print(f"  playback       {playback or 'MISSING'}")
    ok = ok and bool(playback)
    terminals = [name for name, _ in TERMINALS if shutil.which(name)]
    print(f"  terminal       {terminals[0] if terminals else 'MISSING'}")

    try:
        import gi
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk
        display = Gdk.Display.get_default()
        screen = display.get_default_screen()
        print(f"  x11            {screen.get_width()}x{screen.get_height()} "
              f"composited={'yes' if screen.is_composited() else 'NO (cat will show a dark box)'}")
    except Exception as exc:  # noqa: BLE001
        print(f"  x11            unavailable ({exc})")
        ok = False
    style = str((cfg.get("overlay", {}) or {}).get("style", "cat")).lower()
    if style == "kitten3d":
        try:
            from .kitten3d import KITTEN_PATH, load_kitten
            if not KITTEN_PATH.is_file():
                raise FileNotFoundError(KITTEN_PATH)
            triangles = load_kitten(KITTEN_PATH)[0].shape[0]
            cat_status = f"3D kitten ready ({triangles} triangles)"
            cat_ok = True
        except Exception as exc:  # noqa: BLE001 - report the exact asset problem
            cat_status = f"MISSING 3D kitten ({exc})"
            cat_ok = False
    elif style == "cat":
        missing_cat = missing_frames()
        cat_status = ("oneko frames ready" if not missing_cat
                      else "MISSING " + ", ".join(missing_cat[:5]))
        cat_ok = not missing_cat
    else:
        cat_status = "not used (orb style)"
        cat_ok = True
    print(f"  cat asset      {cat_status}")
    ok = ok and cat_ok
    from .hermes import hermes_binary
    hcfg = cfg.get("hermes", {}) or {}
    hpath = hermes_binary(cfg)
    if not hcfg.get("enabled", True):
        print("  hermes        off in config")
    else:
        print(f"  hermes        {hpath or 'not found (optional)'}")
    print(f"  hotkeys        {cfg['voice']['hotkey']} (talk), "
          f"{cfg['voice']['autofill_hotkey']} (autofill)")
    print("  " + ("all good" if ok else "fix the !! lines above"))
    return 0 if ok else 1


def cmd_hermes(args) -> int:
    from .hermes import ask_hermes
    cfg = load_config()
    if args.timeout:
        cfg.setdefault("hermes", {})["timeout_s"] = args.timeout
    ok, answer = ask_hermes(" ".join(args.text), cfg, voice=False)
    print(answer)
    return 0 if ok else 1


def cmd_ask(args) -> int:
    from .app import Jarvis
    cfg = load_config()
    jarvis = Jarvis(cfg, overlay=None, tts=args.tts)
    text = args.text if not args.autofill else "Autofill this form from my profile."
    mode = "autofill" if args.autofill else "talk"

    cursor = jarvis.pointer()
    # The focused window decides which monitor is captured (a form is there);
    # the cursor only tells the model where the pointer is.
    focus = jarvis.executor.x.active_window_center() or cursor
    shot = capture(int(cfg["screen"]["max_width"]), int(cfg["screen"]["jpeg_quality"]),
                   cursor=focus)
    mcfg = cfg.get("memory", {}) or {}
    message = build_user_message(
        text, shot, load_profile(cfg), shot.to_norm(*cursor),
        jarvis.executor.x.active_window_title(), mode, jarvis.history,
        jarvis.memory.render(text, int(mcfg.get("limit_items", 6)),
                             int(mcfg.get("limit_chars", 320))),
        tools=capability_summary(),
        windows=jarvis.executor.x.window_summary(),
    )
    decision = jarvis.brain.think(SYSTEM, message, shot.b64)
    print(json.dumps({k: decision[k] for k in ("say", "point", "actions", "because",
                                               "model", "latency_ms", "error")
                      if k in decision}, indent=2, ensure_ascii=False))
    if decision.get("error"):
        return 1

    if args.tts and decision.get("say"):
        jarvis._speak(decision["say"])
    if args.dry_run:
        print("dry run: actions not executed", file=sys.stderr)
        return 0

    for detail in jarvis.executor.run(decision.get("actions") or [], shot):
        print(f"  {detail}")
    point = decision.get("point")
    if isinstance(point, list) and len(point) == 2 and args.move:
        jarvis.executor.x.move(*shot.norm_to_screen(point[0], point[1]))
    return 0


def _announce_health(jarvis, overlay, wake_on: bool) -> None:
    """Let the cat show a real startup health result, not a decorative dot.

    Runs off the GTK thread: the gateway health probe has a 5 s timeout, and
    boot should not wait for it. The overlay is updated on the main loop.
    """
    problems: list[str] = []
    try:
        if not jarvis.brain.health().get("reachable"):
            problems.append("brain gateway offline")
    except Exception:  # noqa: BLE001 - health must never break startup
        problems.append("brain gateway offline")
    if not has("arecord"):
        problems.append("microphone missing")
    if not (has("ffplay") or has("aplay")):
        problems.append("audio playback missing")
    if (overlay is not None and overlay.style in ("cat", "kitten3d")
            and not overlay.sprite_ready):
        problems.append("cat asset missing")

    from gi.repository import GLib
    if problems:
        message = "Health: " + "; ".join(problems)

        def show_problem():
            if overlay.state == "idle":
                overlay.set_state("error")
                overlay.say(message, 10)
            return False

        GLib.idle_add(show_problem)
        print("jarvis: " + message, flush=True)
    else:
        greeting = ("Say \u201cHey Jarvis\u201d. Systems ready." if wake_on
                    else "Jarvis online. Systems ready.")

        def show_ready():
            if overlay.state == "idle":
                overlay.say(greeting, 6)
            return False

        GLib.idle_add(show_ready)
        print("jarvis: health ok (gateway, microphone, playback, cat asset)",
              flush=True)


def cmd_run(args) -> int:
    ensure_config_files()
    started = time.monotonic()
    # At boot this daemon starts before the desktop exists; --wait is how long
    # it is allowed to hold on for X (the systemd unit asks for 900 s).
    if not _wait_for_display(float(getattr(args, "wait", 20) or 0)):
        print("jarvis: no X display (is the graphical session up?)", file=sys.stderr)
        return 1

    cfg = load_config()
    if not api_key(cfg):
        print("jarvis: no OmniRoute key. Run `jarvis doctor`.", file=sys.stderr)
        return 1

    lock = _single_instance()
    if lock is None:
        print("jarvis: already running (another daemon has the microphone)",
              file=sys.stderr)
        return EXIT_ALREADY_RUNNING

    # overlay pins Gtk 3.0 before anything else can pull in Gtk 4.
    from .overlay import Overlay
    from gi.repository import GLib, Gtk
    from .app import Jarvis

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    log = open(LOG_PATH, "a", buffering=1)
    sys.stdout = sys.stderr = log
    t_start = time.monotonic()

    jarvis = Jarvis(cfg)
    t_app = time.monotonic()
    overlay = Overlay(cfg)
    jarvis.overlay = overlay
    from .audio import apply_gain
    gain = cfg["voice"].get("mic_gain_percent")
    if gain:
        apply_gain(int(gain))
        print(f"jarvis: mic capture set to {int(gain)}%", flush=True)

    jarvis.install_hotkeys()
    jarvis.voice.start()
    jarvis.start_idle_watcher()
    hub = jarvis.start_hub()
    if hub is not None:
        print(f"jarvis: hub on {hub.bind}:{hub.port} "
              f"(phone setup: `jarvis phone token`)", flush=True)
    t_ready = time.monotonic()

    wake_on = bool(cfg["voice"].get("wake_word", {}).get("enabled", True))
    overlay.say("Jarvis online.", 4)
    threading.Thread(target=_announce_health, args=(jarvis, overlay, wake_on),
                     daemon=True, name="jarvis-health").start()

    import signal
    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, lambda: (jarvis.shutdown(), False)[1])

    (STATE_DIR / "daemon.pid").write_text(f"{os.getpid()}\n")
    print(f"jarvis: up at {Path.cwd()} (models: {cfg['gateway']['models'][0]})")
    print(f"jarvis: startup ready in {t_ready - started:.2f}s "
          f"(display+config {t_start - started:.2f}s, app {t_app - t_start:.2f}s, "
          f"overlay+voice {t_ready - t_app:.2f}s), pid {os.getpid()}", flush=True)
    Gtk.main()
    print("jarvis: stopped", flush=True)
    return 0


def cmd_calibrate(args) -> int:
    """Record the user's voice, fit the wake thresholds to it, save config."""
    import time
    import numpy as np
    import soundfile as sf
    from .audio import MicStream, apply_gain, tone
    from .voice import _rms
    from .wake import WakeWord, matches_wake

    cfg = load_config()
    voice_cfg = cfg["voice"]
    gain = int(voice_cfg.get("mic_gain_percent", 70) or 70)
    daemon_pid = STATE_DIR / "daemon.pid"
    running = False
    if daemon_pid.exists():
        try:
            pid = int(daemon_pid.read_text().strip())
            os.kill(pid, 0)
            running = True
        except Exception:
            running = False
    if running and not args.force:
        print("The daemon is holding the microphone. Re-run with --force to stop it "
              "for the calibration (it is restarted afterwards).")
        return 1
    if running:
        os.kill(pid, signal.SIGTERM)
        time.sleep(1.5)

    print(f"Recording {args.seconds}s at mic gain {gain}%.")
    print("Stay quiet ~4s, then say:")
    print("   Hi Jarvis      (twice, with a pause)")
    print("   Hey Jarvis, what is on my screen?")
    print("   open freebuff in a terminal   (this one must NOT wake it)")
    if any(Path('/usr/bin/' + b).exists() for b in ('notify-send',)):
        subprocess.run(["notify-send", "-a", "Jarvis", "Calibrating",
                        f"Recording {args.seconds}s — say 'Hi Jarvis' now"],
                       capture_output=True)
    tone(660, 120)

    wake = WakeWord(voice_cfg["wake_word"].get("model", "hey_jarvis"), 0.5, 1)
    wake._ensure()
    stream = MicStream()
    apply_gain(gain)
    time.sleep(0.3)
    apply_gain(gain)
    for _ in range(15):
        stream.read()

    rms, scores, pcm = [], [], []
    started = time.time()
    while time.time() - started < args.seconds:
        frame = stream.read()
        if frame is None:
            break
        samples = np.frombuffer(frame, dtype=np.int16)
        pcm.append(samples)
        rms.append(_rms(samples))
        scores.append(wake.score(frame))
    stream.close()
    tone(880, 120)

    rms = np.array(rms)
    scores = np.array(scores)
    ambient = float(np.percentile(rms, 20))
    gate = max(0.005, ambient * 2.5)

    segments, cur, quiet = [], [], 0
    for i, loud in enumerate(rms > gate):
        if loud:
            cur.append(i)
            quiet = 0
        elif cur:
            quiet += 1
            if quiet * 0.08 >= 0.45:
                segments.append(cur)
                cur, quiet = [], 0
    if cur:
        segments.append(cur)

    from .stt import Transcriber
    transcriber = Transcriber(voice_cfg["stt_model"])
    transcriber.warm()
    rows = []
    for indices in segments:
        seg = np.concatenate(pcm)[indices[0] * 1280:(indices[-1] + 1) * 1280]
        if len(seg) < 6400:
            continue
        tmp = Path(tempfile.mkstemp(suffix=".wav")[1])
        sf.write(tmp, seg, 16000, subtype="PCM_16")
        text = transcriber.transcribe(tmp).strip()
        tmp.unlink(missing_ok=True)
        rows.append({"sec": round(len(seg) / 16000, 1),
                     "peak_rms": round(float(rms[indices].max()), 4),
                     "peak_score": round(float(scores[indices].max()), 3),
                     "phrase": text,
                     "regex": bool(matches_wake(text, True))})

    if not rows:
        print("Heard nothing usable. Check `jarvis doctor` (mic gain) and try again.")
        return 1

    print(f"\nambient {ambient:.4f} | loudest {rms.max():.4f} | best wake score {scores.max():.2f}")
    for n, row in enumerate(rows, 1):
        print(f"  {n}. {row['sec']:>4}s  rms {row['peak_rms']:.4f}  score {row['peak_score']:.2f}"
              f"  regex-wake={row['regex']}  :: {row['phrase']}")

    best = float(scores.max())
    if best >= 0.5:
        threshold = round(max(0.5, min(0.9, best - 0.12)), 2)
        advice = "acoustic wake word fitted to your voice"
    else:
        threshold = 0.9
        advice = ("your wake phrase scored low; the speech fallback will carry it — "
                  "say it a little louder/clearer")
    speech_peaks = [r["peak_rms"] for r in rows]
    rms_threshold = round(max(0.004, min(ambient * 2.5, min(speech_peaks) * 0.5)), 4)

    cfg["voice"]["wake_word"]["threshold"] = threshold
    cfg["voice"]["wake_word"]["rms_threshold"] = rms_threshold
    save_config(cfg)
    print(f"\nsaved: wake threshold {threshold}, rms_threshold {rms_threshold} -> {CONFIG_PATH}")
    print(f"       {advice}")

    if running:
        subprocess.Popen([str(Path(__file__).resolve().parents[1] / "bin" / "jarvis"), "run"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        print("daemon restarted")
    return 0


def cmd_wake(args) -> int:
    """Live wake-word meter: shows what the detector hears, for tuning."""
    from .audio import MicStream
    from .wake import WakeWord
    cfg = load_config()
    wc = cfg["voice"].get("wake_word", {}) or {}
    detector = WakeWord(wc.get("model", "hey_jarvis"), float(wc.get("threshold", 0.6)),
                        int(wc.get("patience", 2)))
    if not detector.available:
        print("openWakeWord model missing; run ./install.sh")
        return 1
    stream = MicStream()
    print(f"Listening for '{wc.get('model', 'hey_jarvis')}' for {args.seconds}s "
          "(threshold " + str(wc.get('threshold', 0.6)) + "). Speak normally.")
    import time
    end = time.time() + args.seconds
    peak = 0.0
    hits = 0
    try:
        while time.time() < end:
            frame = stream.read()
            if frame is None:
                print("microphone stream ended")
                break
            score = detector.score(frame)
            peak = max(peak, score)
            if score > 0:
                hits += 1
                print(f"  WAKE  score={score:.2f}")
    except KeyboardInterrupt:
        pass
    finally:
        stream.close()
    print(f"peak score {peak:.2f}, {hits} detection frame(s)")
    if peak < 0.2:
        print("Almost nothing heard — check mic gain: amixer -c 0 sset Capture 80%")
    elif peak < float(wc.get("threshold", 0.6)):
        print(f"Heard you, but under threshold {wc.get('threshold', 0.6)}. "
              "Lower voice.wake_word.threshold in ~/.config/jarvis/config.json.")
    return 0


def _unit_text() -> str:
    repo = Path(__file__).resolve().parents[1]
    return (
        "[Unit]\n"
        "Description=Jarvis - AI buddy that wanders your desktop\n"
        "StartLimitIntervalSec=0\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        # --wait lets it sit through boot until X exists, so the cat is there the
        # moment the desktop is, not one login later.
        f'ExecStart="{_launcher()}" run --wait 900\n'
        f"WorkingDirectory={repo}\n"
        "Environment=PYTHONUNBUFFERED=1\n"
        "Restart=always\n"
        "RestartSec=3\n"
        f"RestartPreventExitStatus={EXIT_ALREADY_RUNNING}\n"
        f"SuccessExitStatus={EXIT_ALREADY_RUNNING}\n"
        "KillMode=mixed\n"
        "TimeoutStopSec=20\n"
        "StandardOutput=journal\n"
        "StandardError=journal\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _desktop_text() -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Jarvis\n"
        "Comment=AI buddy that wanders your desktop\n"
        f"Exec={_launcher()} run\n"
        "X-GNOME-Autostart-enabled=true\n"
        "Terminal=false\n"
    )


def _systemctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True,
                          text=True)


def cmd_autostart(args) -> int:
    unit, desktop = _unit_path(), _desktop_path()
    has_systemd = shutil.which("systemctl") is not None

    if args.status:
        if has_systemd:
            enabled = _systemctl("is-enabled", SYSTEMD_UNIT).stdout.strip()
            active = _systemctl("is-active", SYSTEMD_UNIT).stdout.strip()
            print(f"  service     {SYSTEMD_UNIT}: {enabled or 'not installed'}, "
                  f"{active or 'inactive'}")
        else:
            print("  service     no systemd here")
        linger = subprocess.run(
            ["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger"],
            capture_output=True, text=True).stdout.strip()
        print(f"  linger      {linger or 'unknown'}  (yes = starts at boot, "
              "before login)")
        print(f"  unit        {unit if unit.exists() else 'missing'}")
        print("  desktop     "
              + ("present (legacy, remove it)" if desktop.exists() else "absent"))
        return 0

    if args.remove:
        if has_systemd and unit.exists():
            _systemctl("disable", "--now", SYSTEMD_UNIT)
            unit.unlink(missing_ok=True)
            _systemctl("daemon-reload")
        desktop.unlink(missing_ok=True)
        print("jarvis: autostart removed")
        return 0

    if not has_systemd:
        # No systemd: fall back to the desktop session, which still starts it
        # on every login.
        desktop.parent.mkdir(parents=True, exist_ok=True)
        desktop.write_text(_desktop_text())
        print(f"wrote {desktop} (no systemd here, so this is login-only)")
        return 0

    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(_unit_text())
    # The desktop entry would start a second daemon at login; the unit already
    # covers login. The file lock makes that harmless, but two processes still
    # race for the mic, so remove it.
    if desktop.exists():
        desktop.unlink()
        print(f"removed legacy {desktop}")
    _systemctl("daemon-reload")
    enabled = _systemctl("enable", SYSTEMD_UNIT)
    print(f"wrote {unit}")
    print(f"enabled {SYSTEMD_UNIT}" if enabled.returncode == 0
          else f"!! could not enable: {enabled.stderr.strip()[:200]}")

    linger = subprocess.run(["loginctl", "enable-linger", os.environ.get("USER", "")],
                            capture_output=True, text=True)
    if linger.returncode != 0:
        print("!! could not enable linger — run: sudo loginctl enable-linger $USER")
        print("   without it Jarvis starts at login, not when the OS boots")
    else:
        print("linger on: the user manager (and Jarvis) start at boot, "
              "not just at login")

    if _systemctl("is-active", SYSTEMD_UNIT).stdout.strip() != "active":
        started = _systemctl("start", SYSTEMD_UNIT)
        print("started now" if started.returncode == 0
              else f"!! start failed: {started.stderr.strip()[:200]}")
    return 0


def cmd_memory(args) -> int:
    from .memory import Memory
    cfg = load_config()
    mcfg = cfg.get("memory", {}) or {}
    memory = Memory(MEMORY_PATH, int(mcfg.get("max_facts", 40)),
                    bool(mcfg.get("enabled", True)))

    if args.clear:
        memory.clear()
        print(f"cleared {MEMORY_PATH}")
        return 0
    if args.forget:
        removed = memory.forget(args.forget)
        print(f"forgot: {', '.join(removed)}" if removed else "nothing matched")
        return 0
    if args.add:
        key = memory.remember(args.add[0], " ".join(args.add[1:]))
        print(f"remembered {key}" if key else "nothing to add")
        return 0

    rows = memory.items()
    if not rows:
        print(f"nothing remembered yet -> {MEMORY_PATH}")
        return 0
    for key, text, uses in rows:
        print(f"  {key:<22} {text}  (used {uses}x)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="jarvis", description="Cursor AI buddy for Linux")
    sub = parser.add_subparsers(dest="cmd")

    run = sub.add_parser("run", help="run the always-on buddy (default)")
    run.add_argument("--wait", type=float, default=20,
                     help="seconds to wait for the X display (boot start uses 900)")
    sub.add_parser("doctor", help="check gateway, mic, voice, screen")

    autostart = sub.add_parser("autostart",
                               help="start at boot via systemd (or login without it)")
    autostart.add_argument("--remove", action="store_true", help="stop starting it")
    autostart.add_argument("--status", action="store_true", help="show what is installed")

    memory = sub.add_parser("memory", help="what Jarvis remembers about you")
    memory.add_argument("--add", nargs="+", metavar=("KEY", "TEXT"),
                        help="remember a fact: --add work_email me@work.com")
    memory.add_argument("--forget", metavar="KEY", help="forget a key or matching text")
    memory.add_argument("--clear", action="store_true", help="forget everything")

    wake = sub.add_parser("wake", help="live wake-word meter, for tuning")
    wake.add_argument("--seconds", type=int, default=15)

    calibrate = sub.add_parser("calibrate", help="fit the wake thresholds to your voice")
    calibrate.add_argument("--seconds", type=int, default=40)
    calibrate.add_argument("--force", action="store_true", help="stop the daemon while recording")

    ask = sub.add_parser("ask", help="one-shot question, no microphone")
    ask.add_argument("text", nargs="?", default="What is on my screen?")
    ask.add_argument("--autofill", action="store_true", help="fill the visible form")
    ask.add_argument("--dry-run", action="store_true", help="only print the plan")
    ask.add_argument("--tts", action="store_true", help="speak the answer")
    ask.add_argument("--move", action="store_true", help="move the cursor to the point")

    hermes = sub.add_parser("hermes", help="delegate a prompt to the local Hermes agent")
    hermes.add_argument("text", nargs="+", help="prompt for Hermes")
    hermes.add_argument("--timeout", type=float, help="seconds before giving up")

    serve_cmd = sub.add_parser("serve", help="run only the hub the phone talks to")
    serve_cmd.add_argument("--bind", help="address to listen on (default from config)")
    serve_cmd.add_argument("--port", type=int, help="port (default from config)")

    phone = sub.add_parser("phone", help="status, tasks and setup for the paired phone")
    phone.add_argument("what", nargs="?", default="status",
                       choices=["status", "read", "task", "ask", "token"])
    phone.add_argument("value", nargs="*", help="action JSON for task, words for ask")
    phone.add_argument("--device", help="which paired device (default from config)")

    args = parser.parse_args(argv)
    if args.cmd in (None, "run"):
        return cmd_run(args)
    if args.cmd == "doctor":
        return cmd_doctor(args)
    if args.cmd == "autostart":
        return cmd_autostart(args)
    if args.cmd == "memory":
        return cmd_memory(args)
    if args.cmd == "wake":
        return cmd_wake(args)
    if args.cmd == "calibrate":
        return cmd_calibrate(args)
    if args.cmd == "ask":
        return cmd_ask(args)
    if args.cmd == "hermes":
        return cmd_hermes(args)
    if args.cmd == "serve":
        return cmd_serve(args)
    if args.cmd == "phone":
        return cmd_phone(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
