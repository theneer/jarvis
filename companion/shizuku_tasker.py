"""Shizuku (rish) task runner + OpenAI-format tool definitions.

Every phone action goes through run_shell(). On the phone itself
that calls `rish -c "<cmd>"` (Shizuku shell user, no root). From a
PC it falls back to `adb -s <serial> shell`, which is the path
already proven on this phone (taps, text, dumps).
"""

import json
import re
import subprocess

import config


def _allowed(cmd: str) -> bool:
    return any(cmd.startswith(prefix) for prefix in config.RISH_WHITELIST)


def _adb_devices():
    try:
        proc = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for line in (proc.stdout or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[-1] == "device":
            out.append(parts[0])
    return out


def _adb_serial():
    """Prefer the configured serial if live, else any live device."""
    live = _adb_devices()
    if config.ADB_SERIAL in live:
        return config.ADB_SERIAL
    return live[0] if live else config.ADB_SERIAL


def run_shell(cmd: str, timeout=25) -> dict:
    """Run one whitelisted shell line on the phone. Never raises."""
    cmd = (cmd or "").strip()
    if not _allowed(cmd):
        return {"ok": False, "error": f"Blocked by safety list: {cmd[:80]}"}
    if config.RISH:
        argv = [config.RISH, "-c", cmd]
    else:
        argv = ["adb", "-s", _adb_serial(), "shell", cmd]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        return {"ok": proc.returncode == 0, "output": out[:4000]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": f"Phone shell not reachable: {exc}"}


def shizuku_status() -> dict:
    if config.RISH:
        res = run_shell("getprop ro.product.model", timeout=10)
        res["via"] = "rish"
        return res
    serial = _adb_serial()
    proc = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=15)
    online = serial in (proc.stdout or "")
    return {"ok": online, "via": "adb", "serial": serial,
            "output": "test from PC with: python3 phone/connect_shizuku.py --check"}


# ------------------------------------------------------------- app control
def installed_packages() -> list:
    res = run_shell("pm list packages")
    if not res.get("ok"):
        return []
    return [line.replace("package:", "").strip()
            for line in res["output"].splitlines() if line.strip()]


def resolve_package(name_or_package: str):
    """Return a package name for a spoken name or a raw package id."""
    key = (name_or_package or "").strip().lower()
    if key in config.APP_ALIASES:
        return config.APP_ALIASES[key]
    if "." in key and " " not in key:
        return key
    for pkg in installed_packages():
        if key.replace(" ", "") in pkg.replace(".", "").replace("_", ""):
            return pkg
    return None


def launch_app(package_or_name: str) -> dict:
    pkg = resolve_package(package_or_name)
    if not pkg:
        return {"ok": False, "error": f"No app found for: {package_or_name}"}
    res = run_shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
    res["package"] = pkg
    return res


# --------------------------------------------------------------- UI reading
def dump_screen_ui() -> dict:
    """uiautomator dump parsed into tappable labels with centers."""
    run_shell("uiautomator dump /sdcard/window_dump.xml")
    res = run_shell("cat /sdcard/window_dump.xml")
    if not res.get("ok"):
        return {"ok": False, "error": "Could not read the screen. Open an app first."}
    xml = res["output"]
    items = []
    for node in re.findall(r"<node[^>]*>", xml):
        def g(k):
            m = re.search(k + r'="([^"]*)"', node)
            return m.group(1) if m else ""
        label = (g("text") or g("content-desc")).strip()
        bounds = g("bounds")
        nums = [int(n) for n in re.findall(r"\d+", bounds)]
        if label and len(nums) == 4:
            items.append({
                "label": label,
                "center": [(nums[0] + nums[2]) // 2, (nums[1] + nums[3]) // 2],
                "bounds": bounds,
            })
    return {"ok": True, "items": items[:80]}


def tap_label(label: str) -> dict:
    """Tap the first screen element whose label matches (forgiving)."""
    dump = dump_screen_ui()
    if not dump.get("ok"):
        return dump
    want = label.strip().lower()
    for item in dump["items"]:
        if want in item["label"].lower():
            x, y = item["center"]
            res = run_shell(f"input tap {x} {y}")
            res["tapped"] = item["label"]
            return res
    labels = ", ".join(i["label"] for i in dump["items"][:12])
    return {"ok": False, "error": f"No button like '{label}'. On screen: {labels}"}


# ------------------------------------------------------------ device tools
def toggle_system_setting(setting: str, state: str) -> dict:
    on = str(state).lower() in ("on", "enable", "enabled", "true", "1")
    s = (setting or "").lower()
    if s == "wifi":
        cmd = "svc wifi " + ("enable" if on else "disable")
    elif s == "bluetooth":
        cmd = "cmd bluetooth_manager " + ("enable" if on else "disable")
    elif s in ("dnd", "do not disturb"):
        cmd = "cmd notification set_dnd " + ("on" if on else "off")
    elif s.startswith("brightness"):
        try:
            level = max(0, min(255, int(str(state))))
        except ValueError:
            return {"ok": False, "error": "Brightness needs a number 0 to 255."}
        return run_shell(f"settings put system screen_brightness {level}")
    else:
        return {"ok": False, "error": f"Unknown setting: {setting}"}
    return run_shell(cmd)


MEDIA_KEYS = {"play_pause": 85, "play": 85, "pause": 85,
              "next": 87, "previous": 88, "prev": 88,
              "volume_up": 24, "volume_down": 25, "mute": 164}


def media_control(action: str) -> dict:
    code = MEDIA_KEYS.get((action or "").strip().lower())
    if code is None:
        return {"ok": False, "error": f"Unknown media action: {action}"}
    return run_shell(f"input keyevent {code}")


def ui_interact(action: str, x=None, y=None, text=None, x2=None, y2=None) -> dict:
    a = (action or "").strip().lower()
    if a == "tap" and x is not None and y is not None:
        return run_shell(f"input tap {int(x)} {int(y)}")
    if a == "swipe" and None not in (x, y, x2, y2):
        return run_shell(f"input swipe {int(x)} {int(y)} {int(x2)} {int(y2)} 300")
    if a == "type" and text:
        return run_shell(f"input text '{str(text).replace(chr(39), '')}'")
    if a == "tap_label" and text:
        return tap_label(str(text))
    return {"ok": False, "error": "ui_interact needs tap/swipe x y, or type/tap_label with text."}


def set_timer_or_alarm(seconds: int, label: str = "Timer") -> dict:
    secs = max(1, int(seconds))
    safe_label = re.sub(r"[^A-Za-z0-9 _-]", "", str(label))[:40]
    cmd = ("am start -a android.intent.action.SET_TIMER "
           f"--ei android.intent.extra.alarm.LENGTH {secs} "
           f"--es android.intent.extra.alarm.MESSAGE '{safe_label}'")
    return run_shell(cmd)


def check_device_status() -> dict:
    res = run_shell("termux-battery-status", timeout=12)
    if res.get("ok") and res["output"]:
        try:
            return {"ok": True, "battery": json.loads(res["output"])}
        except ValueError:
            pass
    res = run_shell("dumpsys battery")
    return {"ok": res.get("ok", False), "output": (res.get("output") or "")[:1500]}


# ------------------------------------------------------- tool definitions
TOOLS = [
    {"type": "function", "function": {
        "name": "launch_app",
        "description": "Open an app by spoken name (YouTube, YouTube Create, WhatsApp, Chrome, Camera, Settings) or package name.",
        "parameters": {"type": "object", "properties": {
            "package_or_name": {"type": "string"}}, "required": ["package_or_name"]}}},
    {"type": "function", "function": {
        "name": "toggle_system_setting",
        "description": "Turn wifi, bluetooth, or do-not-disturb on/off. Brightness takes a number 0-255 as state.",
        "parameters": {"type": "object", "properties": {
            "setting": {"type": "string", "enum": ["wifi", "bluetooth", "dnd", "brightness"]},
            "state": {"type": "string"}}, "required": ["setting", "state"]}}},
    {"type": "function", "function": {
        "name": "media_control",
        "description": "Play/pause, next, previous, volume up or down.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["play_pause", "next", "previous", "volume_up", "volume_down"]}},
            "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "ui_interact",
        "description": "Tap by label or coordinates, swipe, or type text on the current screen.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["tap", "swipe", "type", "tap_label"]},
            "x": {"type": "integer"}, "y": {"type": "integer"},
            "x2": {"type": "integer"}, "y2": {"type": "integer"},
            "text": {"type": "string"}}, "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "dump_screen_ui",
        "description": "Read what is on the phone screen now: labels and tap centers.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "set_timer_or_alarm",
        "description": "Set a timer for N seconds with a short label.",
        "parameters": {"type": "object", "properties": {
            "seconds": {"type": "integer"}, "label": {"type": "string"}},
            "required": ["seconds"]}}},
    {"type": "function", "function": {
        "name": "check_device_status",
        "description": "Battery level, charging state, and device info.",
        "parameters": {"type": "object", "properties": {}}}},
]

_DISPATCH = {
    "launch_app": launch_app,
    "toggle_system_setting": toggle_system_setting,
    "media_control": media_control,
    "ui_interact": ui_interact,
    "dump_screen_ui": dump_screen_ui,
    "set_timer_or_alarm": set_timer_or_alarm,
    "check_device_status": lambda: check_device_status(),
}


def call_tool(name: str, args: dict) -> dict:
    fn = _DISPATCH.get(name)
    if fn is None:
        return {"ok": False, "error": f"Unknown tool: {name}"}
    try:
        return fn(**{k: v for k, v in (args or {}).items()
                     if k in fn.__code__.co_varnames})
    except TypeError as exc:
        return {"ok": False, "error": str(exc)}
