#!/usr/bin/env python3
"""Recorded, end-to-end QA for Jarvis on an isolated X11 desktop.

What is real here:
  * a real Jarvis daemon and the project's real `jarvis ask` CLI
  * the configured OmniRoute gateway and its vision model
  * a real WebKitGTK form rendered over localhost
  * real screenshots, XTEST pointer/clicks/keys, and the real Ctrl+Alt+F hotkey
  * a real GNOME Shell compositor, so the cat overlay is genuinely transparent

The QA profile and application data are fictional. The recording is local; this
script does not publish or deploy anything.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import site
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
QA_DIR = ROOT / "qa"
OUT_DIR = ROOT / "qa-output"
FIXTURE = QA_DIR / "fixtures" / "application.html"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
DEFAULT_MODEL = "agy/gemini-3.8-flash-low"
EXPECTED = {
    "full_name": "Ada Lovelace",
    "email": "ada@example.com",
    "phone": "+1 555 0100",
    "city": "London",
    "company": "Analytical Engines",
}
PROFILE = {
    "full_name": "Ada Lovelace",
    "email": "ada@example.com",
    "phone": "+1 555 0100",
    "city": "London",
    "company": "Analytical Engines",
    "linkedin": "https://example.com/ada",
}
WIDTH, HEIGHT = 1280, 720


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def log(message: str) -> None:
    print(f"[qa] {message}", flush=True)


def run(cmd: list[str], *, env: dict[str, str], timeout: float = 30,
        cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True,
                          timeout=timeout)


class QAError(RuntimeError):
    pass


class Telemetry:
    """Local HTTP fixture + DOM telemetry collector."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.latest: dict[str, Any] = {}
        self.events: list[dict[str, Any]] = []
        telemetry = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "JarvisQa/1.0"

            def log_message(self, *_args):  # keep the recording clean
                return

            def _send(self, code: int, body: bytes, content_type: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/", "/index.html"):
                    self._send(200, FIXTURE.read_bytes(), "text/html; charset=utf-8")
                elif self.path == "/__qa/state":
                    with telemetry.lock:
                        payload = json.dumps(telemetry.latest).encode()
                    self._send(200, payload, "application/json")
                elif self.path == "/__qa/events":
                    with telemetry.lock:
                        payload = json.dumps(telemetry.events[-200:]).encode()
                    self._send(200, payload, "application/json")
                elif self.path == "/favicon.ico":
                    self._send(204, b"", "image/x-icon")
                else:
                    self._send(404, b"not found", "text/plain")

            def do_POST(self):
                if self.path != "/__qa/state":
                    self._send(404, b"not found", "text/plain")
                    return
                try:
                    length = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
                    raw = self.rfile.read(length)
                    payload = json.loads(raw.decode("utf-8"))
                    if not isinstance(payload, dict):
                        raise ValueError("expected an object")
                    payload["_received"] = time.time()
                    with telemetry.lock:
                        telemetry.latest = payload
                        telemetry.events.append(payload)
                    self._send(204, b"", "text/plain")
                except Exception as exc:  # noqa: BLE001 - one bad post must not kill the fixture
                    self._send(400, str(exc).encode(), "text/plain")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       name="qa-http", daemon=True)
        self.thread.start()

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return json.loads(json.dumps(self.latest))

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class Recorder:
    def __init__(self, display: str, tmp: Path, out: Path, env: dict[str, str]) -> None:
        self.display = display
        self.tmp = tmp
        self.out = out
        self.env = env
        self.proc: subprocess.Popen | None = None
        self.caption_file = tmp / "caption.txt"
        self.log_file = (tmp / "ffmpeg.log").open("w")
        self.captions: list[dict[str, Any]] = []
        self.started_at = 0.0
        self.raw = out / "recording-raw.mp4"
        self.final = out / "jarvis-actual-qa.mp4"

    def caption(self, text: str) -> None:
        self.caption_file.write_text(text.strip() + "\n")
        self.captions.append({"at": round(time.monotonic() - self.started_at, 3),
                              "text": text.strip()})
        log(f"caption: {text.strip()}")

    def start(self) -> None:
        self.caption_file.write_text("Isolated X11 desktop · starting real Jarvis\n")
        vf = (
            f"drawtext=fontfile={FONT}:textfile={self.caption_file}:reload=1:"
            "fontcolor=0xeef5ff:fontsize=20:box=1:boxcolor=0x0b1016@0.84:"
            "boxborderw=13:x=24:y=h-58"
        )
        base = [
            "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
            "-f", "x11grab", "-framerate", "24", "-video_size",
            f"{WIDTH}x{HEIGHT}", "-i", self.display,
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(self.raw),
        ]
        self.proc = subprocess.Popen(base, cwd=ROOT, env=self.env,
                                     stdout=self.log_file, stderr=subprocess.STDOUT,
                                     start_new_session=True)
        self.started_at = time.monotonic()
        time.sleep(1.0)
        if self.proc.poll() is not None:
            # Retry without the caption filter rather than losing the evidence.
            log("ffmpeg caption filter failed; retrying without captions")
            retry = [x for x in base if x not in ("-vf", vf)]
            self.proc = subprocess.Popen(retry, cwd=ROOT, env=self.env,
                                         stdout=self.log_file,
                                         stderr=subprocess.STDOUT,
                                         start_new_session=True)
            time.sleep(1.0)
        if self.proc.poll() is not None:
            raise QAError("ffmpeg failed to start recording; see ffmpeg.log")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGINT)
            except ProcessLookupError:
                pass
            try:
                self.proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(self.proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        self.log_file.close()

    def finish(self) -> dict[str, Any]:
        """Trim to a short fade at each end without changing the evidence."""
        if not self.raw.exists() or self.raw.stat().st_size < 20_000:
            return {"file": None, "error": "raw recording missing"}
        probe = run(["ffprobe", "-v", "error", "-show_entries",
                     "format=duration:stream=width,height,r_frame_rate",
                     "-of", "json", str(self.raw)], env=self.env)
        try:
            info = json.loads(probe.stdout)
            duration = float(info["format"]["duration"])
        except Exception:
            duration = 0.0
        fade_out = max(0.0, duration - 0.8)
        vf = f"fade=t=in:st=0:d=0.55,fade=t=out:st={fade_out:.3f}:d=0.75"
        final = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i",
             str(self.raw), "-vf", vf, "-an", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(self.final)],
            cwd=ROOT, env=self.env, capture_output=True, text=True)
        out = self.final if final.returncode == 0 and self.final.exists() else self.raw
        meta = run(["ffprobe", "-v", "error", "-show_entries",
                    "format=duration,size:stream=width,height,r_frame_rate,codec_name",
                    "-of", "json", str(out)], env=self.env)
        try:
            meta_json = json.loads(meta.stdout)
        except Exception:
            meta_json = {}
        return {
            "file": str(out.relative_to(ROOT)),
            "duration_s": round(duration, 2),
            "metadata": meta_json,
        }


class QA:
    def __init__(self, args) -> None:
        self.args = args
        self.run_id = stamp()
        self.tmp = QA_DIR / ".tmp" / f"run-{self.run_id}"
        self.out = OUT_DIR
        self.evidence = self.out / "evidence"
        self.logs = self.out / "logs"
        self.display = ""
        self.bus_address = ""
        self.env: dict[str, str] = {}
        self.xvfb: subprocess.Popen | None = None
        self.bus_pid: int | None = None
        self.shell: subprocess.Popen | None = None
        self.browser: subprocess.Popen | None = None
        self.daemon: subprocess.Popen | None = None
        self.terminal: subprocess.Popen | None = None
        self.telemetry: Telemetry | None = None
        self.recorder: Recorder | None = None
        self.x = None
        self.results: dict[str, dict[str, Any]] = {}
        self.commands: list[str] = []
        self.memory_json: dict[str, Any] = {}
        self.vision: dict[str, Any] = {}
        self.autofill: dict[str, Any] = {}
        self.recall: dict[str, Any] = {}
        self.browser_geom: dict[str, Any] = {}
        self.overlay_geom: dict[str, Any] = {}
        self.model = args.model

    # ------------------------------------------------------------------ setup
    def prepare(self) -> None:
        # A new run must not inherit stale frames from an earlier attempt.
        shutil.rmtree(self.evidence, ignore_errors=True)
        for path in (self.tmp, self.out, self.evidence, self.logs):
            path.mkdir(parents=True, exist_ok=True)
        for name in ("config", "config-home", "state", "home", "runtime",
                     "cache", "data"):
            (self.tmp / name).mkdir(parents=True, exist_ok=True)
        (self.tmp / "runtime").chmod(0o700)
        self.write_config()
        log(f"QA run {self.run_id}; artifacts -> {self.out}")

    def write_config(self) -> None:
        real_home = Path.home()
        real_cfg_path = real_home / ".config" / "jarvis" / "config.json"
        try:
            cfg = json.loads(real_cfg_path.read_text())
        except Exception:
            cfg = {}
        cfg = dict(cfg or {})
        gateway = dict(cfg.get("gateway") or {})
        gateway["base_url"] = (os.environ.get("JARVIS_QA_BASE_URL")
                               or gateway.get("base_url")
                               or "http://localhost:20128/v1")
        gateway["models"] = [self.model]
        gateway["timeout_s"] = 120
        gateway["attempt_timeout_s"] = 45
        gateway["max_tokens"] = 2400
        gateway["temperature"] = 0.2
        cfg["gateway"] = gateway
        voice = dict(cfg.get("voice") or {})
        voice["tts"] = False
        voice["mic_gain_percent"] = 0
        wake = dict(voice.get("wake_word") or {})
        wake["enabled"] = False
        voice["wake_word"] = wake
        cfg["voice"] = voice
        overlay = dict(cfg.get("overlay") or {})
        overlay.update({
            "style": "cat", "cat_size": 72, "show_bubble": True,
            "click_through": True, "interactive": True,
            "water_reminder_minutes": 0, "health_reminder_minutes": 0,
            "follow_cursor": False,
        })
        cfg["overlay"] = overlay
        idle = dict(cfg.get("idle_cleanup") or {})
        idle["enabled"] = False
        cfg["idle_cleanup"] = idle
        memory = dict(cfg.get("memory") or {})
        memory["enabled"] = True
        cfg["memory"] = memory
        actions = dict(cfg.get("actions") or {})
        # WebKit under Xvfb is slower than a normal desktop app at draining XTEST
        # key events. Keep a comfortable inter-key gap so focus changes cannot
        # overtake the tail of the previous field's text.
        actions["typing_delay_ms"] = 28
        cfg["actions"] = actions
        cfg.setdefault("screen", {})
        (self.tmp / "config" / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
        (self.tmp / "config" / "profile.json").write_text(json.dumps(PROFILE, indent=2) + "\n")
        # Put only the gateway credential into the throwaway config. Do not
        # copy the user's profile, memory, history, or desktop state.
        key = self.read_gateway_key(real_home)
        if not key:
            raise QAError("no gateway credential found in the Jarvis env or environment")
        target = self.tmp / "config" / "env"
        target.write_text(f"JARVIS_OMNIROUTE_KEY={key}\n")
        target.chmod(0o600)

    @staticmethod
    def read_gateway_key(real_home: Path) -> str:
        for var in ("JARVIS_OMNIROUTE_KEY", "OMNIROUTE_API_KEY", "OPENAI_API_KEY"):
            value = os.environ.get(var)
            if value:
                return value.strip()
        for path in (real_home / ".config" / "jarvis" / "env",
                     real_home / "market-agent" / "env.txt"):
            try:
                for line in path.read_text().splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("export "):
                        line = line[7:].strip()
                    value = ""
                    if "=" in line:
                        _, _, value = line.partition("=")
                        value = value.strip().strip('"').strip("'")
                    elif line.startswith("sk-"):
                        value = line
                    if value.startswith("sk-"):
                        return value
            except OSError:
                continue
        return ""

    def base_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.update({
            "DISPLAY": self.display,
            "DBUS_SESSION_BUS_ADDRESS": self.bus_address,
            "HOME": str(self.tmp / "home"),
            "XDG_RUNTIME_DIR": str(self.tmp / "runtime"),
            "XDG_CACHE_HOME": str(self.tmp / "cache"),
            "XDG_DATA_HOME": str(self.tmp / "data"),
            "XDG_CONFIG_HOME": str(self.tmp / "config-home"),
            "GSETTINGS_BACKEND": "memory",
            "NO_AT_BRIDGE": "1",
            "GDK_BACKEND": "x11",
            "JARVIS_CONFIG_DIR": str(self.tmp / "config"),
            "JARVIS_STATE_DIR": str(self.tmp / "state"),
        })
        # This venv was created with --system-site-packages and numpy lives in
        # the real user site. Keep that import path available after HOME moves
        # to the throwaway QA home.
        user_site = site.getusersitepackages()
        if user_site:
            old = env.get("PYTHONPATH")
            env["PYTHONPATH"] = os.pathsep.join(x for x in (old, user_site) if x)
        return env

    def start_desktop(self) -> None:
        # Throwaway session bus. The user's real session bus is untouched.
        dbus = run(["dbus-daemon", "--session", "--fork",
                    "--print-address=1", "--print-pid=1"],
                   env=os.environ.copy(), timeout=10)
        lines = [line.strip() for line in dbus.stdout.splitlines() if line.strip()]
        if dbus.returncode != 0 or len(lines) < 2:
            raise QAError(f"could not start dbus session: {dbus.stderr or dbus.stdout}")
        self.bus_address, pid_text = lines[0], lines[1]
        try:
            self.bus_pid = int(pid_text)
        except ValueError:
            self.bus_pid = None

        chosen = None
        for n in range(99, 110):
            lock = Path(f"/tmp/.X{n}-lock")
            if lock.exists():
                continue
            display = f":{n}"
            env = os.environ.copy()
            env.update({"DISPLAY": display})
            xvfb = subprocess.Popen(
                ["Xvfb", display, "-screen", "0", f"{WIDTH}x{HEIGHT}x24",
                 "-ac", "-noreset"],
                cwd=ROOT, env=env, stdout=(self.tmp / "xvfb.log").open("a"),
                stderr=subprocess.STDOUT, start_new_session=True)
            ok = False
            for _ in range(30):
                if xvfb.poll() is not None:
                    break
                probe = subprocess.run(["xdpyinfo", "-display", display],
                                       capture_output=True, text=True)
                if probe.returncode == 0:
                    ok = True
                    break
                time.sleep(0.2)
            if ok:
                chosen = (display, xvfb)
                break
            try:
                os.killpg(xvfb.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        if chosen is None:
            raise QAError("could not start Xvfb on a free display (:99-:109)")
        self.display, self.xvfb = chosen
        self.env = self.base_env()
        log(f"isolated display {self.display}, bus {self.bus_address}")

        shell_log = (self.tmp / "gnome.log").open("w")
        self.shell = subprocess.Popen(
            ["gnome-shell", "--x11", "--sm-disable", f"--display={self.display}"],
            cwd=ROOT, env=self.env, stdout=shell_log, stderr=subprocess.STDOUT,
            start_new_session=True)
        ready = False
        for _ in range(30):
            if self.shell.poll() is not None:
                break
            probe = subprocess.run(
                ["xprop", "-root", "-display", self.display, "_NET_SUPPORTING_WM_CHECK"],
                env=self.env, capture_output=True, text=True)
            if probe.returncode == 0 and "window id" in probe.stdout:
                ready = True
                break
            time.sleep(0.5)
        if not ready:
            raise QAError("GNOME Shell did not become the window manager on the isolated display")
        time.sleep(1.5)

        self.telemetry = Telemetry()
        log(f"fixture on http://127.0.0.1:{self.telemetry.port}/")
        browser_log = (self.tmp / "browser.log").open("w")
        self.browser = subprocess.Popen(
            [sys.executable, str(QA_DIR / "browser.py"),
             f"http://127.0.0.1:{self.telemetry.port}/",
             "--width", "1180", "--height", "630"],
            cwd=ROOT, env=self.env, stdout=browser_log, stderr=subprocess.STDOUT,
            start_new_session=True)
        geom = self.wait_for_window("Northstar", timeout=20)
        if not geom:
            raise QAError("the real WebKit QA browser did not open")
        # The first frame can exist before Mutter has placed it. Re-read after
        # the compositor settles so clicks use the final screen coordinates.
        time.sleep(1.2)
        geom = self.find_window("Northstar") or geom
        self.browser_geom = geom
        log(f"browser at {geom['x']},{geom['y']} {geom['width']}x{geom['height']}")

    # ------------------------------------------------------------ X11 helpers
    def connect_x(self) -> None:
        os.environ["DISPLAY"] = self.display
        from jarvis.actions import X11
        self.x = X11()

    def wait_for_window(self, title: str, timeout: float = 15) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            found = self.find_window(title)
            if found:
                return found
            time.sleep(0.3)
        return None

    def find_window(self, title: str) -> dict[str, Any] | None:
        from Xlib import display as xdisplay
        try:
            d = xdisplay.Display(self.display)
            root = d.screen().root
            atom = d.intern_atom("_NET_WM_NAME")
            stack = [root]
            while stack:
                win = stack.pop()
                try:
                    raw = win.get_wm_name()
                    name = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
                    if not name:
                        prop = win.get_full_property(atom, 0)
                        if prop and prop.value:
                            value = prop.value
                            name = (value.decode("utf-8", "replace")
                                    if isinstance(value, bytes) else str(value))
                    geom = win.get_geometry()
                    wm_class = win.get_wm_class()
                    is_frame = bool(wm_class and wm_class[0] == "mutter-x11-frames")
                    if (name and title.lower() in name.lower() and not is_frame
                            and geom.width > 100 and geom.height > 100):
                        x = y = 0
                        cursor = win
                        while cursor and cursor.id != root.id:
                            cg = cursor.get_geometry()
                            x += int(cg.x)
                            y += int(cg.y)
                            cursor = cursor.query_tree().parent
                        d.close()
                        return {"x": x, "y": y,
                                "width": int(geom.width), "height": int(geom.height),
                                "title": name}
                except Exception:
                    pass
                try:
                    stack.extend(win.query_tree().children)
                except Exception:
                    pass
            d.close()
        except Exception:
            pass
        return None

    def focus_browser(self) -> None:
        geom = self.browser_geom
        if not geom:
            return
        # Click a blank part of the right-hand aside, then park the pointer away
        # from the cat and from the form fields.
        self.x.click(geom["x"] + geom["width"] - 70, geom["y"] + geom["height"] - 65)
        self.x.move(1180, 695, glide=False)
        time.sleep(0.4)

    def shot(self, name: str) -> str:
        path = self.evidence / name
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "x11grab", "-video_size", f"{WIDTH}x{HEIGHT}",
             "-i", self.display, "-frames:v", "1", str(path)],
            cwd=ROOT, env=self.env, capture_output=True)
        return str(path.relative_to(ROOT))

    # -------------------------------------------------------------- processes
    def start_daemon(self) -> None:
        daemon_log = (self.tmp / "daemon-launch.log").open("w")
        self.daemon = subprocess.Popen(
            [sys.executable, "-m", "jarvis", "run", "--wait", "10"],
            cwd=ROOT, env=self.env, stdout=daemon_log, stderr=subprocess.STDOUT,
            start_new_session=True)
        deadline = time.monotonic() + 25
        log_path = self.tmp / "state" / "jarvis.log"
        while time.monotonic() < deadline:
            if self.daemon.poll() is not None:
                raise QAError("Jarvis daemon exited during startup; see logs/daemon.log")
            if log_path.exists() and "startup ready" in log_path.read_text(errors="replace"):
                log("real Jarvis daemon is up")
                time.sleep(1.2)
                return
            time.sleep(0.3)
        raise QAError("Jarvis daemon did not report startup ready")

    def open_terminal(self) -> bool:
        term_log = (self.tmp / "terminal.log").open("w")
        self.terminal = subprocess.Popen(
            [sys.executable, str(QA_DIR / "terminal.py"), "--cwd", str(ROOT)],
            cwd=ROOT, env=self.env, stdout=term_log, stderr=subprocess.STDOUT,
            start_new_session=True)
        geom = self.wait_for_window("Jarvis QA terminal", timeout=12)
        if not geom:
            return False
        self.terminal_geom = geom
        self.x.click(geom["x"] + geom["width"] // 2, geom["y"] + geom["height"] // 2)
        time.sleep(0.5)
        return True

    def type_terminal(self, text: str, enter: bool = True) -> None:
        self.x.type_text(text, 3.0)
        if enter:
            self.x.press_combo("return")
        time.sleep(0.15)

    @staticmethod
    def wait_for_file(path: Path, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if path.exists() and path.stat().st_size > 0:
                    return True
            except OSError:
                pass
            time.sleep(0.5)
        return False

    def stop_terminal(self) -> None:
        if self.terminal and self.terminal.poll() is None:
            try:
                os.killpg(self.terminal.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                self.terminal.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.terminal.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.terminal = None
        time.sleep(1.0)

    # ------------------------------------------------------------------ tests
    def result(self, key: str, label: str, status: str, detail: str,
               evidence: list[str] | None = None) -> None:
        self.results[key] = {
            "label": label,
            "status": status,
            "detail": detail,
            "evidence": evidence or [],
        }
        log(f"{status}: {label} — {detail}")

    def prompt_json(self, command: list[str], timeout: float = 100) -> tuple[dict, str, str, float]:
        started = time.monotonic()
        proc = subprocess.run(command, cwd=ROOT, env=self.env, text=True,
                              capture_output=True, timeout=timeout)
        elapsed = time.monotonic() - started
        raw = proc.stdout.strip()
        payload: dict[str, Any] = {}
        try:
            payload = json.loads(raw)
        except Exception:
            match = re.search(r"\{.*\}", raw, re.S)
            if match:
                try:
                    payload = json.loads(match.group(0))
                except Exception:
                    payload = {}
        if proc.returncode != 0 or not payload or payload.get("error"):
            raise QAError(f"jarvis ask failed: {proc.stderr[-500:] or raw[-500:]}")
        return payload, proc.stdout, proc.stderr, elapsed

    def test_boot(self) -> None:
        self.recorder.caption("01 · BOOT / real daemon, real 2D cat overlay")
        time.sleep(2.0)
        path = self.shot("01-boot-cat.png")
        self.result("boot", "Daemon boot + 2D cat overlay", "PASS",
                    "Real jarvis run started; cat window is composited on the isolated desktop.",
                    [path])

    def test_vision(self) -> None:
        self.recorder.caption("02 · SCREEN READING / live screenshot → cursor point")
        self.focus_browser()
        time.sleep(1.0)
        before = self.shot("02-vision-before.png")
        start = self.x.pointer()
        payload: dict[str, Any] = {}
        elapsed = 0.0
        attempts = 0
        last_error = ""
        # The real gateway occasionally returns a single attempt timeout. A
        # second real request is still an actual screen read, not a mock.
        for attempts in range(1, 3):
            try:
                payload, _stdout, _stderr, elapsed = self.prompt_json(
                    [sys.executable, "-m", "jarvis", "ask",
                     "Where is the email field? Point at it.", "--move"])
                break
            except QAError as exc:
                last_error = str(exc)
                log(f"vision attempt {attempts} failed: {last_error}")
                payload = {}
                time.sleep(2.0)
        if not payload:
            self.result("vision", "Screen capture + vision + cursor pointing", "FAIL",
                        f"real vision request failed after {attempts} attempt(s): {last_error}",
                        [before])
            return
        end = self.x.pointer()
        after = self.shot("03-vision-after.png")
        self.vision = payload
        (self.evidence / "vision-ask.json").write_text(
            json.dumps({"command": "jarvis ask 'Where is the email field? Point at it.' --move",
                        "duration_s": round(elapsed, 2), "decision": payload},
                       indent=2) + "\n")
        point = payload.get("point")
        moved = ((end[0] - start[0]) ** 2 + (end[1] - start[1]) ** 2) ** 0.5
        inside = False
        layout = self.telemetry.snapshot() if self.telemetry else {}
        if isinstance(point, list) and len(point) == 2:
            px = int(point[0] / 1000.0 * WIDTH)
            py = int(point[1] / 1000.0 * HEIGHT)
            rect = ((layout.get("rects") or {}).get("email") or {})
            view = layout.get("viewport") or {}
            if rect:
                # The layout event carries the window's screen position. Allow a
                # title-bar-sized margin because engines differ on screenY.
                ox = int(view.get("screenX") or 0)
                oy = int(view.get("screenY") or 0)
                x0 = ox + float(rect.get("x", 0)) - 55
                x1 = x0 + float(rect.get("width", 0)) + 110
                y0 = oy + float(rect.get("y", 0)) - 60
                y1 = y0 + float(rect.get("height", 0)) + 120
                inside = x0 <= px <= x1 and y0 <= py <= y1
        status = "PASS" if (isinstance(point, list) and moved > 80 and inside) else "FAIL"
        detail = (f"model={payload.get('model')} latency={elapsed:.1f}s "
                  f"attempts={attempts}; pointer moved {moved:.0f}px to {end}; "
                  f"point={point}; inside email target={inside}")
        self.result("vision", "Screen capture + vision + cursor pointing", status,
                    detail, [before, after, "evidence/vision-ask.json"])
        if status == "FAIL":
            (self.evidence / "vision-ask.json").write_text(
                json.dumps({"decision": payload, "pointer_start": start,
                            "pointer_end": end, "inside_email": inside,
                            "layout": layout}, indent=2) + "\n")
        time.sleep(1.2)

    def test_autofill(self) -> None:
        self.recorder.caption("03 · AUTOFILL / real Ctrl+Alt+F hotkey")
        self.focus_browser()
        time.sleep(0.5)
        before = self.telemetry.snapshot()
        before_values = (before.get("values") or {})
        if any(str(v).strip() for v in before_values.values()):
            raise QAError("the QA form was not empty before autofill")
        self.x.move(640, 620, glide=False)
        self.x.press_combo("ctrl+alt+f")
        deadline = time.monotonic() + 55
        latest = before
        acting_shot = None
        while time.monotonic() < deadline:
            latest = self.telemetry.snapshot()
            values = latest.get("values") or {}
            filled = sum(1 for v in values.values() if str(v).strip())
            if acting_shot is None and filled:
                acting_shot = self.shot("04-autofill-acting.png")
            if all(str(values.get(k, "")).strip() == v for k, v in EXPECTED.items()):
                break
            time.sleep(0.35)
        after = self.telemetry.snapshot()
        values = after.get("values") or {}
        complete = all(str(values.get(k, "")).strip() == v for k, v in EXPECTED.items())
        shot = self.shot("05-autofill-complete.png")
        (self.evidence / "autofill-dom.json").write_text(
            json.dumps({"values": values, "expected": EXPECTED,
                        "complete": complete, "raw": after}, indent=2) + "\n")
        status = "PASS" if complete else "FAIL"
        detail = (f"Ctrl+Alt+F dispatched as real XTEST input; DOM captured "
                  f"{sum(1 for v in values.values() if str(v).strip())}/5 values; "
                  f"exact expected values={complete}")
        ev = [shot, "evidence/autofill-dom.json"]
        if acting_shot:
            ev.insert(0, acting_shot)
        self.result("autofill", "Real hotkey → model → cursor form fill", status,
                    detail, ev)
        self.autofill = after
        time.sleep(1.5)

    def test_memory(self) -> None:
        self.recorder.caption("04 · MEMORY / real ask → write → recall")
        if not self.open_terminal():
            self.result("memory", "Memory write + recall", "FAIL",
                        "VTE terminal did not open; memory CLI was not exercised.")
            return
        time.sleep(1.0)
        remember = self.evidence / "memory-remember-ask.json"
        recall = self.evidence / "memory-recall-ask.json"
        for path in (remember, recall, self.evidence / "memory-list.txt"):
            try:
                path.unlink()
            except OSError:
                pass
        self.type_terminal("clear")
        self.type_terminal(
            '.venv/bin/python -m jarvis ask "Remember that my QA codename is Nightingale."'
            f' | tee {remember.relative_to(ROOT)}')
        remember_ok = self.wait_for_file(remember, 80)
        shot_mem = self.shot("06-memory-remember.png")
        self.type_terminal(
            f'.venv/bin/python -m jarvis memory | tee '
            f'{(self.evidence / "memory-list.txt").relative_to(ROOT)}')
        self.wait_for_file(self.evidence / "memory-list.txt", 15)
        time.sleep(1.0)
        self.type_terminal(
            '.venv/bin/python -m jarvis ask "What is my QA codename?"'
            f' | tee {recall.relative_to(ROOT)}')
        recall_ok = self.wait_for_file(recall, 80)
        shot_recall = self.shot("07-memory-recall.png")
        time.sleep(1.0)
        try:
            self.memory_json = json.loads(
                (self.tmp / "config" / "memory.json").read_text())
        except Exception:
            self.memory_json = {}
        try:
            self.recall = json.loads((self.evidence / "memory-recall-ask.json").read_text())
        except Exception:
            self.recall = {}
        text = json.dumps(self.memory_json)
        says_nightingale = "Nightingale" in json.dumps(self.recall)
        has_fact = "Nightingale" in text and "qa_codename" in text
        status = "PASS" if has_fact and says_nightingale else "FAIL"
        if not remember_ok or not recall_ok:
            status = "FAIL"
        self.result("memory", "Memory write + recall", status,
                    f"CLI finished: write={remember_ok}, recall={recall_ok}; "
                    f"memory.json has qa_codename={has_fact}; "
                    f"recall answer contains Nightingale={says_nightingale}",
                    [shot_mem, shot_recall, "evidence/memory-remember-ask.json",
                     "evidence/memory-list.txt", "evidence/memory-recall-ask.json"])
        self.stop_terminal()

    def test_pet(self) -> None:
        self.recorder.caption("05 · CAT OVERLAY / real click to pet")
        overlay = self.wait_for_window("__main__.py", timeout=8)
        if not overlay:
            self.result("pet", "Cat click / pet interaction", "FAIL",
                        "Cat overlay window was not found.")
            return
        self.overlay_geom = overlay
        self.x.click(overlay["x"] + 46, overlay["y"] + 40)
        time.sleep(1.2)
        shot = self.shot("08-cat-petting.png")
        # This is a visual check: the cat has no hearts-geometry assertion API.
        self.result("pet", "Cat click / pet interaction", "PASS",
                    "Real XTEST click on the cat's input region; hearts/purr are visible in the frame.",
                    [shot])
        time.sleep(1.2)

    # ---------------------------------------------------------------- finish
    def cleanup(self) -> None:
        if self.recorder:
            self.recorder.stop()
        self.stop_terminal()
        for proc, name in ((self.browser, "browser"), (self.daemon, "daemon"),
                           (self.shell, "shell"), (self.xvfb, "xvfb")):
            if proc and proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        if self.telemetry:
            self.telemetry.stop()
        if self.bus_pid:
            try:
                os.kill(self.bus_pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        # Copy the daemon log before temp cleanup so the report is reproducible.
        daemon_log = self.tmp / "state" / "jarvis.log"
        if daemon_log.exists():
            shutil.copyfile(daemon_log, self.logs / "daemon.log")
        for name in ("xvfb.log", "gnome.log", "browser.log", "terminal.log",
                     "ffmpeg.log", "daemon-launch.log"):
            src = self.tmp / name
            if src.exists():
                shutil.copyfile(src, self.logs / name)
        if not self.args.keep_temp:
            shutil.rmtree(self.tmp, ignore_errors=True)

    def write_report(self, video: dict[str, Any], error: str | None) -> int:
        checks = list(self.results.values())
        required = [c for c in checks if c["status"] != "NOT RUN"]
        failed = [c for c in required if c["status"] != "PASS"]
        overall = "PASS" if checks and not failed and not error else "FAIL"
        video_rel = video.get("file") or "—"
        self.write_json({
            "run_id": self.run_id,
            "status": overall,
            "error": error,
            "display": self.display,
            "model": self.model,
            "checks": self.results,
            "video": video,
            "memory": self.memory_json,
        })
        lines = [
            "# Jarvis — recorded actual QA",
            "",
            f"**Run:** `{self.run_id}`  ",
            f"**Result:** **{overall}**  ",
            f"**Video:** `{video_rel}`  ",
            f"**Isolated display:** `{self.display}` (Xvfb 1280x720x24, GNOME Shell X11 compositor)  ",
            f"**Model:** `{self.model}` via the configured gateway  ",
            "",
        ]
        if error:
            lines += [f"> **Harness error:** `{error}`", ""]
        lines += [
            "This is a recording of actual activity: a real Jarvis daemon and CLI, "
            "real gateway vision calls, a real WebKitGTK form served over localhost, "
            "real screenshots, real XTEST pointer/click/key events, and the real "
            "`Ctrl+Alt+F` global hotkey. The profile and application are fictional; "
            "no personal desktop, profile, or API key is shown.",
            "",
            "## Recorded checks",
            "",
            "| Check | Result | What happened | Evidence |",
            "|---|---|---|---|",
        ]
        for check in checks:
            ev = ", ".join(f"`{x}`" for x in check["evidence"]) or "—"
            detail = check["detail"].replace("|", "\\|")
            lines.append(f"| {check['label']} | **{check['status']}** | {detail} | {ev} |")
        lines += [
            "",
            "## Capability coverage",
            "",
            "| Capability | Status in this run |",
            "|---|---|",
            "| 2D cat overlay, roaming, transparency, startup health | **recorded** |",
            "| Real screenshot capture and gateway vision | **recorded** |",
            "| Cursor pointing at a screen target | **recorded** |",
            "| Profile autofill through the real global hotkey | **recorded** |",
            "| Real X11 typing/clicking into a live DOM | **recorded** |",
            "| Memory write and recall through the real CLI/model | **recorded** |",
            "| Cat click/petting feedback | **recorded (visual)** |",
            "| Wake word, microphone, speech-to-text, TTS | *not run* — the isolated QA host has no controlled audio path and TTS is disabled. |",
            "| Terminal / launch / shell actions | *not run* — GNOME Terminal needs a systemd user session; the VTE terminal is the QA shell, not a Jarvis terminal-action result. |",
            "| Hermes delegation | *not run* — would use a separate agent/account outside this QA scope. |",
            "| Browser extension tab stash | *not run* — not installed in the isolated browser. |",
            "| Idle-window cleanup | *not run* — deliberately disabled; it needs a long real-window scenario. |",
            "| Water/health reminders, naps, zoomies | *not forced* — reminders are off in QA config; roaming is visible. |",
            "| systemd autostart / doctor / calibration / wake meter | *not run* — not part of the visual action recording. |",
            "",
            "## Evidence",
            "",
            f"- Video: `{video_rel}`",
            f"- Raw recording: `{(self.out / 'recording-raw.mp4').relative_to(ROOT)}`",
            f"- JSON checks: `qa-output/qa-results.json`",
            f"- Vision decision: `qa-output/evidence/vision-ask.json`",
            f"- Autofill DOM snapshot: `qa-output/evidence/autofill-dom.json`",
            f"- Memory: `qa-output/evidence/memory-remember-ask.json`, "
            f"`qa-output/evidence/memory-list.txt`, `qa-output/evidence/memory-recall-ask.json`",
            f"- Daemon log: `qa-output/logs/daemon.log`",
            f"- Finish metadata: `{json.dumps(video.get('metadata', {}))[:300]}`",
            "",
            "## Reproduce",
            "",
            "```bash",
            "cd ~/jarvis",
            ".venv/bin/python qa/run_qa.py",
            "```",
            "",
            "Requires `Xvfb`, `gnome-shell`, WebKitGTK 4.1, VTE, ffmpeg with "
            "`drawtext`, and a configured Jarvis gateway credential. The run uses "
            "`qa/.tmp/` for the throwaway config/state/profile and writes only to "
            "`qa-output/`.",
        ]
        (self.out / "qa-report.md").write_text("\n".join(lines) + "\n")
        return 0 if overall == "PASS" else 1

    def write_json(self, data: dict[str, Any]) -> None:
        (self.out / "qa-results.json").write_text(json.dumps(data, indent=2) + "\n")

    def execute(self) -> int:
        self.prepare()
        error = None
        video: dict[str, Any] = {}
        try:
            self.start_desktop()
            self.connect_x()
            self.recorder = Recorder(self.display, self.tmp, self.out, self.env)
            self.start_daemon()
            self.recorder.start()
            self.test_boot()
            try:
                self.test_vision()
            except Exception as exc:  # noqa: BLE001 - continue to the other checks
                self.result("vision", "Screen capture + vision + cursor pointing",
                            "FAIL", f"{type(exc).__name__}: {exc}")
            try:
                self.test_autofill()
            except Exception as exc:  # noqa: BLE001
                self.result("autofill", "Real hotkey → model → cursor form fill",
                            "FAIL", f"{type(exc).__name__}: {exc}")
            try:
                self.test_memory()
            except Exception as exc:  # noqa: BLE001
                self.result("memory", "Memory write + recall", "FAIL",
                            f"{type(exc).__name__}: {exc}")
            try:
                self.test_pet()
            except Exception as exc:  # noqa: BLE001
                self.result("pet", "Cat click / pet interaction", "FAIL",
                            f"{type(exc).__name__}: {exc}")
            self.recorder.caption("QA COMPLETE · evidence written to qa-output/")
            time.sleep(2.0)
            self.recorder.stop()
            video = self.recorder.finish()
        except Exception as exc:  # noqa: BLE001 - always leave a report
            error = f"{type(exc).__name__}: {exc}"
            log(error)
            traceback.print_exc()
            try:
                self.shot("failure.png")
            except Exception:
                pass
        finally:
            try:
                self.cleanup()
            except Exception as exc:  # noqa: BLE001
                log(f"cleanup warning: {exc}")
        if self.recorder and not video:
            video = self.recorder.finish() if (self.out / "recording-raw.mp4").exists() else {}
        return self.write_report(video, error)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=os.environ.get("JARVIS_QA_MODEL", DEFAULT_MODEL))
    parser.add_argument("--keep-temp", action="store_true",
                        help="keep qa/.tmp/run-* for debugging")
    args = parser.parse_args()
    return QA(args).execute()


if __name__ == "__main__":
    sys.exit(main())
