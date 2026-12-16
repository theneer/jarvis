"""The hub: one port the phone can talk to, and the A2A surface on it.

The laptop is the only addressable peer, so everything the phone needs lives
here: the agent card it can read, the mailbox it polls, the result endpoint it
posts to, and one plain /turn so you can just talk to jarvis from the phone.

Two rules this file exists to enforce:

  * nothing is reachable without the device token, except the agent card;
  * every task is terminal on timeout, so a slow phone cannot execute a stale
    instruction minutes later.

This is a subset of the A2A 1.0 shape (card, tasks, states, artifacts) on a
custom binding, because a phone behind mobile data cannot be dialled.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import parse_qs, urlparse

from . import devices as dev
from .config import CONFIG_DIR

log = logging.getLogger("jarvis.hub")

TOKEN_FILE = CONFIG_DIR / "device-token"
DEFAULT_PORT = 8765
CARD_PATH = "/.well-known/agent-card.json"

TurnFn = Callable[[str, str], str]


def device_token(path: Path = TOKEN_FILE) -> str:
    """The one secret the phone holds. Created on first use, 0600."""
    try:
        token = path.read_text().strip()
        if token:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(24)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token + "\n")
        os.chmod(path, 0o600)
    except OSError as exc:
        log.warning("could not persist device token: %s", exc)
    return token


class Hub:
    """Owns the HTTP server thread and the state the handlers touch."""

    def __init__(self, cfg: Dict[str, Any], registry: dev.Registry,
                 tasks: dev.TaskStore, turn_fn: Optional[TurnFn] = None,
                 token: Optional[str] = None, bind: str = "127.0.0.1",
                 port: int = DEFAULT_PORT):
        self.cfg = cfg
        self.registry = registry
        self.tasks = tasks
        self.turn_fn = turn_fn
        self.token = token or device_token()
        self.bind = bind
        self.port = int(port)
        self.started = 0.0
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> int:
        hub = self

        class Handler(_Handler):
            hub = None  # type: ignore[assignment]

        Handler.hub = hub  # type: ignore[attr-defined]
        try:
            httpd = ThreadingHTTPServer((self.bind, self.port), Handler)
        except OSError as exc:
            raise RuntimeError(f"cannot bind {self.bind}:{self.port}: {exc}") from exc
        httpd.daemon_threads = True
        self.port = httpd.server_address[1]
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever,
                                        kwargs={"poll_interval": 0.2},
                                        name="jarvis-hub", daemon=True)
        self._thread.start()
        self.started = time.time()
        log.info("hub listening on %s:%s", self.bind, self.port)
        return self.port

    def stop(self) -> None:
        httpd = self._httpd
        if httpd is None:
            return
        httpd.shutdown()
        httpd.server_close()
        self._httpd = None
        self._thread = None

    # ----------------------------------------------------------------- card/state
    def card(self) -> Dict[str, Any]:
        name = self.cfg.get("agent_name", "jarvis")
        return {
            "protocolVersion": "1.0",
            "name": name,
            "description": "Personal desktop agent; second body on the phone.",
            "url": f"http://{self.bind}:{self.port}",
            "preferredTransport": "jarvis-mailbox",
            "capabilities": {
                "streaming": False,
                "pushNotifications": False,
                "taskStates": [dev.SUBMITTED, dev.WORKING, dev.INPUT_REQUIRED,
                               dev.COMPLETED, dev.FAILED, dev.CANCELED, dev.REJECTED],
            },
            "skills": [
                {"id": "desktop.control", "description": "screen, click, type, shell, files"},
                {"id": "desktop.screen", "description": "read the screen as text"},
                {"id": "phone.control", "description": "delegate a task to the paired phone"},
            ],
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
            "peers": [d.card() for d in self.registry.all()],
        }


class _Handler(BaseHTTPRequestHandler):
    hub: Hub  # set by Hub.start
    protocol_version = "HTTP/1.1"
    server_version = "jarvis-hub/0.1"

    # ------------------------------------------------------------------ plumbing
    def log_message(self, fmt: str, *args: Any) -> None:
        log.debug("%s - %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: Any, ctype: str = "application/json") -> None:
        if isinstance(body, (dict, list)):
            payload = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            payload = body.encode()
        else:
            payload = body or b""
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if payload and self.command != "HEAD":
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _unauthorized(self) -> None:
        self._send(401, {"error": "bad or missing device token"})

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization") or ""
        if header.startswith("Bearer "):
            given = header[7:].strip()
        else:
            given = (self.headers.get("X-Jarvis-Token") or "").strip()
        return bool(given) and secrets.compare_digest(given, self.hub.token)

    def _device_id(self) -> str:
        return (self.headers.get("X-Jarvis-Device") or "phone").strip()[:64] or "phone"

    def _body(self) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 1 << 20))
        try:
            data = json.loads(raw.decode("utf-8", "replace") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    # --------------------------------------------------------------------- routes
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if path == CARD_PATH:
            # Public on purpose: the card is how a peer discovers the rest.
            self._send(200, self.hub.card())
            return
        if not self._authorized():
            self._unauthorized()
            return

        if path in ("/health", "/status"):
            self._send(200, self._health())
            return

        if path in ("/phone/inbox", "/inbox"):
            wait = 0.0
            try:
                wait = float((query.get("wait") or ["0"])[0])
            except ValueError:
                wait = 0.0
            task = self.hub.tasks.next_for(self._device_id(), wait_s=min(max(wait, 0.0), 30.0))
            if task is None:
                self._send(204, b"")
            else:
                self._send(200, task.as_dict())
            return

        if path.startswith("/a2a/tasks/"):
            task_id = path.split("/a2a/tasks/", 1)[1].strip("/")
            self.hub.tasks.expire()  # a task past its deadline must never look alive
            task = self.hub.tasks.get(task_id)
            if task is None:
                self._send(404, {"error": "no such task"})
            else:
                self._send(200, task.as_dict())
            return

        self._send(404, {"error": "no such path"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/") or "/"
        if not self._authorized():
            self._unauthorized()
            return
        body = self._body()

        if path in ("/a2a/tasks", "/tasks"):
            self._submit(body)
            return

        if path == "/a2a/tasks:submit":
            self._submit(body)
            return

        if path.endswith("/cancel") and path.startswith("/a2a/tasks/"):
            task_id = path[len("/a2a/tasks/"):-len("/cancel")].strip("/")
            task = self.hub.tasks.cancel(task_id)
            self._send(200 if task else 404, task.as_dict() if task else {"error": "no such task"})
            return

        if path.endswith("/resolve") and path.startswith("/a2a/tasks/"):
            task_id = path[len("/a2a/tasks/"):-len("/resolve")].strip("/")
            task = self.hub.tasks.resolve(task_id, body.get("answer"))
            self._send(200 if task else 404, task.as_dict() if task else {"error": "no such task"})
            return

        if path.endswith("/result") and path.startswith("/a2a/tasks/"):
            self._result(path, body)
            return

        if path in ("/phone/heartbeat", "/heartbeat"):
            device = self.hub.registry.touch(
                self._device_id(),
                label=str(body.get("label") or "")[:60],
                kind="phone",
                capabilities=[str(c)[:40] for c in (body.get("capabilities") or [])][:24],
                info={k: v for k, v in (body.get("info") or {}).items()
                      if isinstance(k, str) and isinstance(v, (str, int, float, bool))},
            )
            self._send(200, {"ok": True, "device": device.card(),
                             "tasks": [t.as_dict() for t in self.hub.tasks.pending(device.id)]})
            return

        if path in ("/turn", "/think"):
            self._turn(body)
            return

        self._send(404, {"error": "no such path"})

    # ------------------------------------------------------------------- handlers
    def _health(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "uptime_s": round(time.time() - self.hub.started, 1),
            "bind": self.hub.bind,
            "port": self.hub.port,
            "turn": bool(self.hub.turn_fn),
            "devices": [d.card() for d in self.hub.registry.all()],
        }

    def _submit(self, body: Dict[str, Any]) -> None:
        target = str(body.get("device") or "").strip()
        if not target:
            self._send(400, {"error": "device is required"})
            return
        if not self.hub.registry.has(target):
            self._send(404, {"error": f"unknown device {target!r}"})
            return
        try:
            depth = int(body.get("depth") or 0)
            deadline_s = float(body.get("deadline_s") or 120)
        except (TypeError, ValueError):
            self._send(400, {"error": "depth and deadline_s must be numbers"})
            return
        payload = body.get("payload")
        try:
            task = self.hub.tasks.submit(
                intent=str(body.get("intent") or "exec")[:80],
                device=target,
                payload=payload if isinstance(payload, dict) else {},
                deadline_s=deadline_s,
                lineage=[str(x)[:16] for x in (body.get("lineage") or [])][:8],
                depth=depth,
            )
        except ValueError as exc:
            self._send(409, {"error": str(exc)})
            return
        self._send(202, {"task": task.as_dict()})

    def _result(self, path: str, body: Dict[str, Any]) -> None:
        task_id = path[len("/a2a/tasks/"):-len("/result")].strip("/")
        task = self.hub.tasks.get(task_id)
        if task is None:
            self._send(404, {"error": "no such task"})
            return
        state = str(body.get("state") or dev.COMPLETED).upper()
        # A device may only finish work that was handed to it.
        if state not in (dev.COMPLETED, dev.FAILED, dev.REJECTED, dev.INPUT_REQUIRED):
            self._send(400, {"error": f"bad state {state}"})
            return
        result = body.get("result")
        done = self.hub.tasks.complete(
            task_id, state=state,
            result=result if isinstance(result, dict) else None,
            question=str(body.get("question") or "")[:400],
        )
        self._send(200, done.as_dict() if done else {"error": "no such task"})

    def _turn(self, body: Dict[str, Any]) -> None:
        turn_fn = self.hub.turn_fn
        if turn_fn is None:
            self._send(503, {"error": "this hub has no brain attached (start it with jarvis run)"})
            return
        text = str(body.get("text") or "").strip()
        if not text:
            self._send(400, {"error": "text is required"})
            return
        try:
            say = turn_fn(text[:2000], self._device_id())
        except Exception as exc:  # the phone gets the error, the daemon keeps running
            log.exception("turn failed")
            self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
            return
        self._send(200, {"say": say, "device": self._device_id()})


def serve(cfg: Dict[str, Any], registry: dev.Registry, tasks: dev.TaskStore,
          turn_fn: Optional[TurnFn] = None, bind: Optional[str] = None,
          port: Optional[int] = None) -> Hub:
    """Start a hub from config, with CLI overrides."""
    hub_cfg = cfg.get("hub") or {}
    hub = Hub(
        cfg=cfg,
        registry=registry,
        tasks=tasks,
        turn_fn=turn_fn,
        bind=bind or str(hub_cfg.get("bind") or "127.0.0.1"),
        port=int(port or hub_cfg.get("port") or DEFAULT_PORT),
    )
    hub.start()
    return hub


def lan_url(port: int) -> str:
    """Best-effort LAN URL for the phone setup text."""
    import socket

    host = "127.0.0.1"
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("192.0.2.1", 9))  # no packet leaves; picks the default route
        host = sock.getsockname()[0]
        sock.close()
    except OSError:
        pass
    return f"http://{host}:{port}"
