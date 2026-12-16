#!/usr/bin/env python3
"""jarvis on the phone: a small autonomous peer, no brain of its own.

Copy this file to Termux, run it once with `setup`, then leave `agent` running
under a wake lock. It does four things and nothing else:

  * keeps a heartbeat so the laptop knows the phone is there;
  * long-polls the laptop's mailbox for a task;
  * executes that task against the phone (screen tree, taps, text, TTS);
  * reports what happened, with the evidence, and stops.

The phone does not reason. The laptop decides; this decides how to reach a
button, and refuses anything irreversible without an approval it was given.
That split is why a phone with no model is still useful.

Stdlib only, because Termux + pip is where afternoons go to die.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

CONFIG_PATH = Path(os.environ.get("JARVIS_PHONE_CONFIG") or Path.home() / ".jarvis-phone.json")
DRY = False
MAX_TREE = 4200          # chars of screen description we will send back
MAX_NODES = 60           # interactive nodes worth mentioning

# The phone will not do these without an explicit answer first.
NEEDS_APPROVAL = {"send_message", "uninstall", "call", "delete", "pay"}


# --------------------------------------------------------------------- plumbing
def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass


def sh(cmd: list, timeout: float = 20.0, check_binary: bool = True) -> tuple:
    """Run a command; return (rc, stdout). Missing binaries are rc 127."""
    binary = cmd[0]
    if check_binary and shutil.which(binary) is None:
        return 127, f"{binary}: not installed"
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, f"{binary}: timed out after {timeout}s"
    except OSError as exc:
        return 126, f"{binary}: {exc}"


def have(binary: str) -> bool:
    return shutil.which(binary) is not None


def api(cfg: dict, method: str, path: str, body: dict = None, timeout: float = 40.0) -> tuple:
    """(status, payload). Network failure -> (0, {"error": ...})."""
    url = cfg["server"].rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {
        "Authorization": "Bearer " + cfg["token"],
        "X-Jarvis-Device": cfg.get("device", "phone"),
        "Content-Type": "application/json",
    }
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return resp.status, {}
            try:
                return resp.status, json.loads(raw)
            except ValueError:
                return resp.status, {"raw": raw.decode("utf-8", "replace")}
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except ValueError:
            return exc.code, {"error": str(exc)}
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return 0, {"error": f"{type(exc).__name__}: {exc}"}


# ------------------------------------------------------------------- screen tree
def screen_size() -> tuple:
    rc, out = sh(["wm", "size"])
    match = re.search(r"(\d+)x(\d+)", out or "")
    if rc == 0 and match:
        return int(match.group(1)), int(match.group(2))
    return 1080, 2400


def dump_ui() -> str:
    """Raw uiautomator XML, or an empty string."""
    if DRY:
        return DRY_TREE
    for cmd in (["uiautomator", "dump", "--compressed", "/sdcard/jarvis-ui.xml"],
                ["uiautomator", "dump", "/sdcard/jarvis-ui.xml"]):
        rc, out = sh(cmd, timeout=15)
        if rc == 0:
            rc2, xml = sh(["cat", "/sdcard/jarvis-ui.xml"], timeout=10)
            if rc2 == 0 and "<hierarchy" in (xml or ""):
                return xml
    return ""


def bounds_of(node: ET.Element) -> tuple:
    match = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds") or "")
    if not match:
        return (0, 0, 0, 0)
    return tuple(int(v) for v in match.groups())  # type: ignore[return-value]


def nodes(tree_xml: str) -> list:
    """Interactive or labelled nodes, in screen order, capped."""
    if not tree_xml:
        return []
    try:
        root = ET.fromstring(tree_xml)
    except ET.ParseError:
        return []
    found = []
    for node in root.iter("node"):
        text = (node.get("text") or "").strip()
        desc = (node.get("content-desc") or "").strip()
        clickable = node.get("clickable") == "true"
        if not (text or desc or clickable):
            continue
        left, top, right, bottom = bounds_of(node)
        if right <= left or bottom <= top:
            continue
        cls = (node.get("class") or "").split(".")[-1]
        found.append({
            "text": text[:80],
            "desc": desc[:80],
            "class": cls[:24],
            "click": clickable,
            "enabled": node.get("enabled") != "false",
            "center": ((left + right) // 2, (top + bottom) // 2),
        })
        if len(found) >= MAX_NODES:
            break
    return found


def describe(tree_xml: str) -> str:
    """One line per node: index, label, kind, where. This is the phone's eyes."""
    items = nodes(tree_xml)
    if not items:
        return "(no readable screen: uiautomator returned nothing)"
    lines = [f"screen {screen_size()[0]}x{screen_size()[1]}"]
    for i, item in enumerate(items):
        bits = [f"{i})"]
        if item["text"]:
            bits.append(f'"{item["text"]}"')
        if item["desc"] and item["desc"] != item["text"]:
            bits.append(f'desc={item["desc"]!r}')
        bits.append(f'[{item["class"]}]')
        if item["click"]:
            bits.append("click")
        if not item["enabled"]:
            bits.append("disabled")
        bits.append(f'@{item["center"][0]},{item["center"][1]}')
        lines.append(" ".join(bits))
    return "\n".join(lines)


DRY_TREE = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node class="android.widget.FrameLayout" text="" content-desc="" clickable="false" enabled="true" bounds="[0,0][1080,2400]">
    <node class="android.widget.TextView" text="System update" content-desc="" clickable="false" enabled="true" bounds="[48,320][700,380]" />
    <node class="android.widget.TextView" text="Android 16 is ready to install" content-desc="" clickable="false" enabled="true" bounds="[48,400][1000,460]" />
    <node class="android.widget.Button" text="Install now" content-desc="" clickable="true" enabled="true" bounds="[820,1900][1030,1990]" />
    <node class="android.widget.Button" text="Later" content-desc="" clickable="true" enabled="true" bounds="[520,1900][800,1990]" />
    <node class="android.widget.TextView" text="" content-desc="Battery 23 percent" clickable="false" enabled="true" bounds="[60,60][300,120]" />
  </node>
</hierarchy>"""


# ----------------------------------------------------------------------- actions
def find_node(label: str) -> dict:
    """First node whose text or description mentions the label. Label, not pixel."""
    needle = label.strip().lower()
    if not needle:
        return {}
    for item in nodes(dump_ui()):
        haystacks = (item["text"].lower(), item["desc"].lower())
        if any(needle == h for h in haystacks):
            return item
    for item in nodes(dump_ui()):
        haystacks = (item["text"].lower(), item["desc"].lower())
        if any(needle in h for h in haystacks if h):
            return item
    return {}


def tap_at(point: tuple) -> tuple:
    if DRY:
        return True, f"dry-run: tap {point[0]},{point[1]}"
    rc, out = sh(["input", "tap", str(point[0]), str(point[1])])
    return rc == 0, (out.strip() or f"tapped {point[0]},{point[1]}")


def type_text(text: str) -> tuple:
    """Clipboard for anything real. `input text` mangles spaces, quotes and emoji."""
    if DRY:
        return True, f"dry-run: type {text[:40]!r}"
    ascii_only = all(ord(c) < 128 for c in text) and "\n" not in text and len(text) <= 80
    if ascii_only:
        # `input text` only needs %s for spaces; subprocess handles the quoting.
        rc, _ = sh(["input", "text", text.replace(" ", "%s")])
        if rc == 0:
            return True, "typed"
    if have("termux-clipboard-set"):
        rc, _ = sh(["termux-clipboard-set", text])
        if rc == 0:
            sh(["input", "keyevent", "279"])  # KEYCODE_PASTE
            return True, "pasted from clipboard"
    return False, "cannot type: no clipboard helper (install termux-api)"


def speak(text: str) -> tuple:
    if DRY or not have("termux-tts-speak"):
        return True, f"would say: {text[:80]}"
    rc, out = sh(["termux-tts-speak", text])
    return rc == 0, out.strip() or "spoke"


def notify(message: str) -> tuple:
    if DRY or not have("termux-notification"):
        return True, f"would notify: {message[:80]}"
    rc, out = sh(["termux-notification", "--title", "jarvis", "--content", message])
    return rc == 0, out.strip() or "notified"


def battery() -> dict:
    if DRY:
        return {"percent": 23, "charging": False}
    rc, out = sh(["termux-battery-status"])
    if rc == 0 and out.strip().startswith("{"):
        try:
            data = json.loads(out)
            return {"percent": data.get("percentage"), "charging": data.get("plugged") != "UNPLUGGED"}
        except ValueError:
            pass
    rc, out = sh(["dumpsys", "battery"])
    level = re.search(r"level:\s*(\d+)", out or "")
    plugged = re.search(r"AC powered:\s*(true|false)", out or "")
    return {"percent": int(level.group(1)) if level else None,
            "charging": bool(plugged and plugged.group(1) == "true")}


def run_action(action: dict, payload: dict) -> tuple:
    """One action -> (state, result, question). Never raises to the caller."""
    kind = str(action.get("type") or "").strip()
    if kind in NEEDS_APPROVAL and payload.get("approved") is not True:
        return ("INPUT_REQUIRED", None,
                f"approve {kind}? it cannot be undone (reply yes or no)")

    if kind == "read_screen":
        return "COMPLETED", {"ok": True, "detail": describe(dump_ui())[:MAX_TREE]}, ""

    if kind == "battery":
        state = battery()
        return "COMPLETED", {"ok": True, "data": state,
                             "detail": f"battery {state['percent']}%"
                                       f"{' charging' if state['charging'] else ''}"}, ""

    if kind in ("tap_text", "click_text"):
        label = str(action.get("label") or action.get("text") or "").strip()
        if not label:
            return "FAILED", {"ok": False, "error": "tap_text needs a label"}, ""
        found = find_node(label)
        if not found:
            return "FAILED", {"ok": False,
                              "error": f"no node matching {label!r}",
                              "detail": describe(dump_ui())[:MAX_TREE]}, ""
        ok, detail = tap_at(found["center"])
        return ("COMPLETED", {"ok": True, "detail": f"tapped {label!r} {detail}"}, "") if ok \
            else ("FAILED", {"ok": False, "error": detail}, "")

    if kind == "tap":
        try:
            point = (int(action.get("x")), int(action.get("y")))
        except (TypeError, ValueError):
            return "FAILED", {"ok": False, "error": "tap needs integer x and y"}, ""
        ok, detail = tap_at(point)
        return ("COMPLETED", {"ok": True, "detail": detail}, "") if ok \
            else ("FAILED", {"ok": False, "error": detail}, "")

    if kind == "type":
        text = str(action.get("text") or "")
        ok, detail = type_text(text)
        return ("COMPLETED", {"ok": True, "detail": detail}, "") if ok \
            else ("FAILED", {"ok": False, "error": detail}, "")

    if kind == "key":
        key = str(action.get("key") or "").upper()
        mapping = {"BACK": "4", "HOME": "3", "ENTER": "66", "TAB": "61",
                   "DELETE": "67", "WAKEUP": "224", "POWER": "26"}
        code = mapping.get(key)
        if code is None:
            return "FAILED", {"ok": False, "error": f"unknown key {key!r}"}, ""
        if DRY:
            return "COMPLETED", {"ok": True, "detail": f"dry-run: key {key}"}, ""
        rc, out = sh(["input", "keyevent", code])
        return ("COMPLETED", {"ok": True, "detail": f"key {key}"}, "") if rc == 0 \
            else ("FAILED", {"ok": False, "error": out}, "")

    if kind == "swipe":
        args = [str(int(action.get(k, 0))) for k in ("x1", "y1", "x2", "y2")]
        if DRY:
            return "COMPLETED", {"ok": True, "detail": "dry-run: swipe"}, ""
        rc, out = sh(["input", "swipe"] + args + ["300"])
        return ("COMPLETED", {"ok": True, "detail": "swiped"}, "") if rc == 0 \
            else ("FAILED", {"ok": False, "error": out}, "")

    if kind in ("open_app", "open_url"):
        target = str(action.get("target") or action.get("app") or action.get("url") or "")
        if not target:
            return "FAILED", {"ok": False, "error": f"{kind} needs a target"}, ""
        if DRY:
            return "COMPLETED", {"ok": True, "detail": f"dry-run: {kind} {target}"}, ""
        cmd = ["am", "start", "-a", "android.intent.action.VIEW", "-d", target] \
            if kind == "open_url" else ["monkey", "-p", target, "-c",
                                        "android.intent.category.LAUNCHER", "1"]
        rc, out = sh(cmd, timeout=20)
        return ("COMPLETED", {"ok": True, "detail": f"opened {target}"}, "") if rc == 0 \
            else ("FAILED", {"ok": False, "error": out.strip()[:300]}, "")

    if kind == "speak":
        ok, detail = speak(str(action.get("text") or ""))
        return ("COMPLETED", {"ok": True, "detail": detail}, "") if ok \
            else ("FAILED", {"ok": False, "error": detail}, "")

    if kind == "notify":
        ok, detail = notify(str(action.get("text") or ""))
        return ("COMPLETED", {"ok": True, "detail": detail}, "") if ok \
            else ("FAILED", {"ok": False, "error": detail}, "")

    return "REJECTED", {"ok": False, "error": f"phone cannot do {kind!r}"}, ""


# ------------------------------------------------------------------------ agent
def heartbeat(cfg: dict) -> dict:
    caps = ["screen", "tap", "type", "key", "swipe", "open_app", "speak", "notify", "battery"]
    if have("termux-notification-list"):
        caps.append("notifications")
    info = {"termux": have("termux-info") or have("termux-toast"),
            "uiautomator": have("uiautomator"), "dry_run": DRY}
    status, payload = api(cfg, "POST", "/phone/heartbeat",
                          {"label": cfg.get("label", cfg.get("device", "phone")),
                           "capabilities": caps, "info": info})
    return payload if status == 200 else {}


def handle_task(cfg: dict, task: dict) -> None:
    task_id = task.get("id")
    payload = task.get("payload") or {}
    action = payload.get("action") or {}
    if not isinstance(action, dict) or not action:
        api(cfg, "POST", f"/a2a/tasks/{task_id}/result",
            {"state": "REJECTED", "result": {"ok": False, "error": "no action in payload"}})
        return
    print(f"[{time.strftime('%H:%M:%S')}] task {task_id}: {action.get('type')}", flush=True)
    state, result, question = run_action(action, payload)
    body = {"state": state, "result": result or {}}
    if question:
        body["question"] = question
    api(cfg, "POST", f"/a2a/tasks/{task_id}/result", body)
    print(f"[{time.strftime('%H:%M:%S')}] -> {state} {(result or {}).get('detail', '')[:60]}", flush=True)


def agent(cfg: dict, once: bool = False) -> int:
    print(f"jarvis-phone {cfg.get('device')} -> {cfg.get('server')}"
          f"{' (dry-run)' if DRY else ''}", flush=True)
    backoff = 2.0
    last_beat = 0.0
    while True:
        if time.time() - last_beat > 45:
            beat = heartbeat(cfg)
            if beat:
                last_beat = time.time()
                backoff = 2.0
                for pending in beat.get("tasks") or []:
                    if pending.get("state") == "SUBMITTED":
                        handle_task(cfg, pending)
            else:
                print(f"[{time.strftime('%H:%M:%S')}] no laptop; retrying in {backoff:.0f}s", flush=True)
                time.sleep(backoff)
                backoff = min(backoff * 1.6, 60.0)
                if once and backoff > 10:
                    return 1
                continue
        status, task = api(cfg, "GET", "/phone/inbox?wait=20", timeout=30)
        if status == 0:
            time.sleep(backoff)
            backoff = min(backoff * 1.6, 60.0)
            continue
        backoff = 2.0
        if status == 200 and task.get("id"):
            handle_task(cfg, task)
            if once:
                return 0
        elif once:
            return 0
        time.sleep(0.2)


# -------------------------------------------------------------------------- cli
USAGE = """jarvis-phone — the phone half of jarvis

  setup <server-url> <token> [label]   write ~/.jarvis-phone.json
  status                               what the laptop says about this device
  agent [--once]                       run the loop (start with: termux-wake-lock)
  read                                 print this phone's screen as text
  tap <label>                          tap the node whose text matches
  type <text>                          type into the focused field
  ask <words...>                       send a turn to the laptop, speak the reply
  battery                              battery and charging state

Flags: --dry-run pretends to drive the phone (for testing on any machine).
"""


def main(argv: list) -> int:
    global DRY
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    if "--dry-run" in argv:
        DRY = True
        argv = [a for a in argv if a != "--dry-run"]
    cmd, rest = argv[0], argv[1:]
    cfg = load_config()

    if cmd == "setup":
        if len(rest) < 2:
            print("usage: setup <server-url> <token> [label]")
            return 2
        cfg = {
            "server": rest[0].rstrip("/"),
            "token": rest[1],
            "device": (rest[2] if len(rest) > 2 else "phone").lower().replace(" ", "-")[:32],
            "label": rest[2] if len(rest) > 2 else "my phone",
        }
        save_config(cfg)
        print(f"wrote {CONFIG_PATH}")
        return 0

    if not cfg.get("server"):
        print(f"not set up yet; run: setup <server-url> <token>  (config: {CONFIG_PATH})")
        return 2

    if cmd == "status":
        status, payload = api(cfg, "POST", "/phone/heartbeat", {"label": cfg.get("label", "phone")})
        print(json.dumps(payload, indent=2) if payload else f"no answer ({status})")
        status, health = api(cfg, "GET", "/health")
        if status == 200:
            print(f"hub: {health.get('devices')}")
        return 0 if status == 200 else 1

    if cmd == "agent":
        return agent(cfg, once="--once" in rest)

    if cmd == "read":
        print(describe(dump_ui()))
        return 0

    if cmd == "tap":
        if not rest:
            print("usage: tap <label>")
            return 2
        found = find_node(" ".join(rest))
        if not found:
            print(f"no node matching {' '.join(rest)!r}")
            return 1
        ok, detail = tap_at(found["center"])
        print(detail)
        return 0 if ok else 1

    if cmd == "type":
        ok, detail = type_text(" ".join(rest))
        print(detail)
        return 0 if ok else 1

    if cmd == "ask":
        text = " ".join(rest).strip()
        if not text:
            print("usage: ask <words...>")
            return 2
        status, payload = api(cfg, "POST", "/turn", {"text": text}, timeout=90)
        say = (payload or {}).get("say") or (payload or {}).get("error") or f"no answer ({status})"
        print(say)
        speak(say[:300])
        return 0 if status == 200 else 1

    if cmd == "battery":
        print(json.dumps(battery()))
        return 0

    print(f"unknown command {cmd!r}\n")
    print(USAGE)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
        sys.exit(0)
