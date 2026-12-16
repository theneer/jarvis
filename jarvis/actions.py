"""PC control on X11: type, click, scroll, keys, launch apps, open URLs, run commands."""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from Xlib import X, XK, display, protocol
from Xlib.ext import xtest

from .screen import Shot, save_screenshot
from .safety import SafetyGate, is_sensitive_field
from .tools import find_desktop_app, resolve_command

SPECIAL_KEYS = {
    "return": "Return", "enter": "Return", "tab": "Tab", "escape": "Escape",
    "esc": "Escape", "space": "space", "backspace": "BackSpace",
    "delete": "Delete", "del": "Delete", "insert": "Insert",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
}

MODIFIERS = {
    "ctrl": "Control_L", "control": "Control_L", "alt": "Alt_L",
    "shift": "Shift_L", "super": "Super_L", "meta": "Super_L", "cmd": "Super_L",
}

TERMINALS = [
    ("gnome-terminal", ["--", "bash", "-lic"]),
    ("kgx", ["--", "bash", "-lic"]),
    ("xfce4-terminal", ["-x", "bash", "-lic"]),
    ("konsole", ["-e", "bash", "-lic"]),
    ("alacritty", ["-e", "bash", "-lic"]),
    ("kitty", ["bash", "-lic"]),
    ("xterm", ["-e", "bash", "-lic"]),
]


class X11:
    def __init__(self):
        self.d = display.Display()
        self._shift = self.d.keysym_to_keycode(XK.string_to_keysym("Shift_L"))

    # ------------------------------------------------------------------ lookup
    def _resolve(self, keysym: int):
        keycode = self.d.keysym_to_keycode(keysym)
        if not keycode:
            return None, False
        mapping = self.d.get_keyboard_mapping(keycode, 1)[0]
        shift = len(mapping) > 1 and mapping[0] != keysym and mapping[1] == keysym
        return keycode, shift

    def _tap(self, keycode: int, shift: bool = False) -> None:
        if shift:
            xtest.fake_input(self.d, X.KeyPress, self._shift)
        xtest.fake_input(self.d, X.KeyPress, keycode)
        xtest.fake_input(self.d, X.KeyRelease, keycode)
        if shift:
            xtest.fake_input(self.d, X.KeyRelease, self._shift)
        self.d.sync()

    # ------------------------------------------------------------------ typing
    def type_char(self, ch: str) -> bool:
        code = ord(ch)
        if ch == "\n":
            keysym = XK.XK_Return
        elif ch == "\t":
            keysym = XK.XK_Tab
        elif 32 <= code < 127:
            keysym = code
        else:
            return False
        keycode, shift = self._resolve(keysym)
        if not keycode:
            return False
        self._tap(keycode, shift)
        return True

    def type_text(self, text: str, delay_ms: float = 6.0) -> bool:
        """Type ASCII directly; returns False if anything needs the clipboard."""
        if any(ord(c) < 32 and c not in "\n\t" or ord(c) > 126 for c in text):
            return False
        for ch in text:
            if not self.type_char(ch):
                return False
            if delay_ms:
                time.sleep(delay_ms / 1000.0)
        return True

    # ------------------------------------------------------------------- combos
    def press_combo(self, combo: str) -> bool:
        parts = [p.strip() for p in str(combo).split("+") if p.strip()]
        if not parts:
            return False
        mods, key = parts[:-1], parts[-1]
        keycodes: List[int] = []
        for m in mods:
            name = MODIFIERS.get(m.lower())
            if not name:
                continue
            keysym = XK.string_to_keysym(name)
            keycode, _ = self._resolve(keysym)
            if keycode:
                keycodes.append(keycode)
        lower = key.lower()
        if lower in SPECIAL_KEYS:
            keysym = XK.string_to_keysym(SPECIAL_KEYS[lower])
        elif len(key) == 1:
            keysym = ord(key) if 32 <= ord(key) < 127 else 0
        else:
            keysym = XK.string_to_keysym(key)
        keycode, shift = self._resolve(keysym) if keysym else (None, False)
        if not keycode:
            return False
        for code in keycodes:
            xtest.fake_input(self.d, X.KeyPress, code)
        if shift:
            xtest.fake_input(self.d, X.KeyPress, self._shift)
        xtest.fake_input(self.d, X.KeyPress, keycode)
        xtest.fake_input(self.d, X.KeyRelease, keycode)
        if shift:
            xtest.fake_input(self.d, X.KeyRelease, self._shift)
        for code in reversed(keycodes):
            xtest.fake_input(self.d, X.KeyRelease, code)
        self.d.sync()
        return True

    # ------------------------------------------------------------------- pointer
    def pointer(self):
        p = self.d.screen().root.query_pointer()
        return p.root_x, p.root_y

    def move(self, x: int, y: int, glide: bool = True) -> None:
        if not glide:
            self.d.screen().root.warp_pointer(int(x), int(y))
            self.d.sync()
            return
        sx, sy = self.pointer()
        steps = 12
        for i in range(1, steps + 1):
            t = i / steps
            self.d.screen().root.warp_pointer(
                int(sx + (x - sx) * t), int(sy + (y - sy) * t))
            self.d.sync()
            time.sleep(0.012)

    def click(self, x: int | None = None, y: int | None = None,
              button: int = 1, count: int = 1) -> None:
        if x is not None and y is not None:
            self.move(x, y)
            time.sleep(0.06)
        for index in range(max(1, int(count))):
            if index:
                time.sleep(0.09)
            xtest.fake_input(self.d, X.ButtonPress, button)
            xtest.fake_input(self.d, X.ButtonRelease, button)
        self.d.sync()

    def scroll(self, amount: int) -> None:
        button = 4 if amount > 0 else 5
        for _ in range(min(10, max(1, abs(int(amount)) // 100 or 1))):
            xtest.fake_input(self.d, X.ButtonPress, button)
            xtest.fake_input(self.d, X.ButtonRelease, button)
            self.d.sync()
            time.sleep(0.02)

    def drag(self, x1: int, y1: int, x2: int, y2: int,
             button: int = 1, steps: int = 18) -> None:
        self.move(x1, y1, glide=False)
        time.sleep(0.06)
        xtest.fake_input(self.d, X.ButtonPress, button)
        self.d.sync()
        for i in range(1, max(2, int(steps)) + 1):
            t = i / max(2, int(steps))
            self.d.screen().root.warp_pointer(
                int(x1 + (x2 - x1) * t), int(y1 + (y2 - y1) * t))
            self.d.sync()
            time.sleep(0.012)
        time.sleep(0.04)
        xtest.fake_input(self.d, X.ButtonRelease, button)
        self.d.sync()

    # --------------------------------------------------------------- window info
    def _active_window(self):
        """The focused client window, or None.

        When nothing holds focus the root property points at the desktop window
        (name `@!0,0;BDHF`, size of the whole screen). Reporting that as "the
        window you are looking at" made autofill think it was on a dashboard, so
        desktop windows count as no window at all.
        """
        try:
            root = self.d.screen().root
            prop = root.get_full_property(self.d.intern_atom("_NET_ACTIVE_WINDOW"),
                                          X.AnyPropertyType)
            if not prop or not prop.value:
                return None
            window = self.d.create_resource_object("window", prop.value[0])
            types = window.get_full_property(self.d.intern_atom("_NET_WM_WINDOW_TYPE"),
                                             X.AnyPropertyType)
            if types and self.d.intern_atom("_NET_WM_WINDOW_TYPE_DESKTOP") in types.value:
                return None
            return window
        except Exception:
            return None

    def active_window_center(self):
        """Centre of the focused window, or None.

        Used to pick the monitor to screenshot: the form people ask Jarvis to
        fill is in the focused window, which is not always where the cursor is.
        """
        try:
            root = self.d.screen().root
            window = self._active_window()
            if window is None:
                return None
            geom = window.get_geometry()
            origin = window.translate_coords(root, 0, 0)
            return (int(origin.x) + geom.width // 2,
                    int(origin.y) + geom.height // 2)
        except Exception:
            return None

    def active_window_title(self) -> str:
        try:
            window = self._active_window()
            if window is None:
                return ""
            name = window.get_full_property(self.d.intern_atom("_NET_WM_NAME"),
                                            self.d.intern_atom("UTF8_STRING"))
            if name and name.value:
                return bytes(name.value).decode("utf-8", "replace")
            legacy = window.get_wm_name()
            return legacy if isinstance(legacy, str) else ""
        except Exception:
            return ""

    # --------------------------------------------------------------- windows
    _ALIASES = {
        "terminal": ("gnome-terminal", "terminal", "kgx", "konsole", "xterm",
                     "alacritty", "kitty", "tilix"),
        "browser": ("firefox", "navigator", "chromium", "chrome", "brave"),
        "files": ("nautilus", "file manager"),
        "file manager": ("nautilus", "org.gnome.nautilus"),
        "editor": ("code_code", "code", "visual studio"),
        "text editor": ("gnome-text-editor", "gedit"),
    }

    def active_window_id(self) -> int:
        try:
            root = self.d.screen().root
            prop = root.get_full_property(self.d.intern_atom("_NET_ACTIVE_WINDOW"),
                                          X.AnyPropertyType)
            return int(prop.value[0]) if prop and prop.value else 0
        except Exception:
            return 0

    def workarea(self):
        try:
            root = self.d.screen().root
            screen = self.d.screen()
            area = root.get_full_property(self.d.intern_atom("_NET_WORKAREA"),
                                          X.AnyPropertyType)
            desk_prop = root.get_full_property(self.d.intern_atom("_NET_CURRENT_DESKTOP"),
                                               X.AnyPropertyType)
            desk = int(desk_prop.value[0]) if desk_prop and desk_prop.value else 0
            if area and len(area.value) >= (desk + 1) * 4:
                base = desk * 4
                return (int(area.value[base]), int(area.value[base + 1]),
                        int(area.value[base + 2]), int(area.value[base + 3]))
            return (0, 0, int(screen.width_in_pixels), int(screen.height_in_pixels))
        except Exception:
            screen = self.d.screen()
            return (0, 0, int(screen.width_in_pixels), int(screen.height_in_pixels))

    def window_list(self) -> List[dict]:
        """Normal on-screen client windows in stacking order (bottom to top)."""
        try:
            root = self.d.screen().root
            prop = root.get_full_property(self.d.intern_atom("_NET_CLIENT_LIST_STACKING"),
                                          X.AnyPropertyType)
            if not prop or not prop.value:
                prop = root.get_full_property(self.d.intern_atom("_NET_CLIENT_LIST"),
                                              X.AnyPropertyType)
            if not prop or not prop.value:
                return []
            skip = {self.d.intern_atom(n) for n in (
                "_NET_WM_STATE_SKIP_TASKBAR", "_NET_WM_STATE_SKIP_PAGER",
                "_NET_WM_STATE_HIDDEN")}
            bad_types = {self.d.intern_atom(n) for n in (
                "_NET_WM_WINDOW_TYPE_DESKTOP", "_NET_WM_WINDOW_TYPE_DOCK",
                "_NET_WM_WINDOW_TYPE_NOTIFICATION")}
            out: List[dict] = []
            for wid in prop.value:
                try:
                    win = self.d.create_resource_object("window", int(wid))
                    if win.get_attributes().map_state != X.IsViewable:
                        continue
                    wtype = win.get_full_property(self.d.intern_atom("_NET_WM_WINDOW_TYPE"),
                                                  X.AnyPropertyType)
                    if wtype and any(a in bad_types for a in wtype.value):
                        continue
                    state = win.get_full_property(self.d.intern_atom("_NET_WM_STATE"),
                                                  X.AnyPropertyType)
                    if state and any(a in skip for a in state.value):
                        continue
                    geom = win.get_geometry()
                    if geom.width < 200 or geom.height < 150:
                        continue
                    coords = root.translate_coords(win, 0, 0)
                    name = win.get_full_property(self.d.intern_atom("_NET_WM_NAME"),
                                                 self.d.intern_atom("UTF8_STRING"))
                    title = bytes(name.value).decode("utf-8", "replace") if name and name.value else ""
                    if not title:
                        legacy = win.get_wm_name()
                        title = legacy if isinstance(legacy, str) else ""
                    wm = win.get_wm_class() or ()
                    wm_class = " ".join(str(part) for part in wm if part)
                    if "ffplay" in wm_class.lower():
                        continue
                    out.append({
                        "wid": int(wid), "title": title.strip(), "wm_class": wm_class,
                        "x": int(coords.x), "y": int(coords.y),
                        "width": int(geom.width), "height": int(geom.height),
                    })
                except Exception:
                    continue
            return out
        except Exception:
            return []

    def window_for(self, app: str) -> Optional[dict]:
        """Topmost visible window whose app class or title matches ``app``."""
        key = (app or "").strip().lower()
        if not key:
            return None
        if key in ("active", "current", "focused", "this"):
            wid = self.active_window_id()
            for win in self.window_list():
                if win["wid"] == wid:
                    return win
            return None
        needles = self._ALIASES.get(key, (key,))
        for win in reversed(self.window_list()):
            hay = f"{win['wm_class']} {win['title']}".lower()
            if any(needle in hay for needle in needles):
                return win
        return None

    def window_summary(self, limit: int = 6) -> str:
        wins = self.window_list()
        seen = set()
        parts: List[str] = []
        for win in reversed(wins):
            cls = win["wm_class"].split()[-1] if win["wm_class"] else "app"
            title = win["title"][:42]
            label = f"{cls}: {title}" if title else cls
            if label in seen:
                continue
            seen.add(label)
            parts.append(label)
            if len(parts) >= limit:
                break
        return "; ".join(parts)

    def _client_message(self, wid: int, kind: str, values: List[int]) -> None:
        root = self.d.screen().root
        window = self.d.create_resource_object("window", int(wid))
        event = protocol.event.ClientMessage(
            window=window,
            client_type=self.d.intern_atom(kind),
            data=(32, [int(v) for v in values]),
        )
        root.send_event(event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        self.d.sync()

    def unmaximize(self, wid: int) -> None:
        self._client_message(wid, "_NET_WM_STATE", [
            0,
            self.d.intern_atom("_NET_WM_STATE_MAXIMIZED_HORZ"),
            self.d.intern_atom("_NET_WM_STATE_MAXIMIZED_VERT"),
            1, 0,
        ])

    def move_resize(self, wid: int, x: int, y: int, width: int, height: int) -> None:
        # gravity 1 = NorthWestGravity, then flags that x/y/width/height follow.
        flags = 1 | (1 << 8) | (1 << 9) | (1 << 10) | (1 << 11)
        self._client_message(wid, "_NET_MOVERESIZE_WINDOW",
                             [flags, x, y, width, height])

    def activate(self, wid: int) -> None:
        self._client_message(wid, "_NET_ACTIVE_WINDOW", [2, X.CurrentTime, 0, 0, 0])

    def arrange(self, apps: List[str], layout: str = "side_by_side",
                focus: Optional[str] = None, gap: int = 8) -> str:
        if not apps:
            return "failed: arrange needs app names"
        chosen: List[tuple] = []
        missing: List[str] = []
        for app in apps:
            win = self.window_for(str(app))
            if win is None:
                missing.append(str(app))
            else:
                chosen.append((str(app), win))
        if missing:
            return "failed: no open window for " + ", ".join(missing)
        if len(chosen) == 1:
            layout = "maximize"
        ax, ay, aw, ah = self.workarea()
        gap = max(0, min(40, int(gap)))
        rects: List[tuple] = []
        if layout == "maximize":
            rects = [(ax, ay, aw, ah)]
        elif layout in ("stacked", "top_bottom", "rows"):
            n = len(chosen)
            each = max(120, (ah - gap * (n - 1)) // n)
            y = ay
            for i in range(n):
                h = ah - (y - ay) if i == n - 1 else each
                rects.append((ax, y, aw, h))
                y += each + gap
        else:
            n = len(chosen)
            each = max(160, (aw - gap * (n - 1)) // n)
            x = ax
            for i in range(n):
                w = aw - (x - ax) if i == n - 1 else each
                rects.append((x, ay, w, ah))
                x += each + gap
        for (_, win), (x, y, w, h) in zip(chosen, rects):
            self.unmaximize(win["wid"])
            time.sleep(0.12)
            self.move_resize(win["wid"], x, y, w, h)
            time.sleep(0.08)
        time.sleep(0.28)
        target = focus or chosen[0][0]
        focus_win = self.window_for(str(target))
        if focus_win is None:
            focus_win = chosen[0][1]
        self.activate(focus_win["wid"])
        names = " and ".join(str(a) for a in apps)
        return f"arranged {names} {layout}"


class Executor:
    """Turns the model's action list into real input, with a small safety net."""

    def __init__(self, config: Dict[str, Any], x11: X11 | None = None,
                 clipboard: Optional[Callable[[str], None]] = None,
                 memory: Any = None, link: Any = None):
        self.cfg = config.get("actions", {})
        self.x = x11 or X11()
        self.clipboard = clipboard
        self.memory = memory
        self.link = link          # DeviceLink, when a phone is paired
        self.deny = [re.compile(p, re.I) for p in self.cfg.get("deny_patterns", [])]
        self.gate = SafetyGate(config)
        self.last_confirmation: Optional[Dict[str, Any]] = None

    def take_confirmation(self) -> Optional[Dict[str, Any]]:
        """Return and clear the action that is waiting for a spoken yes."""
        pending = self.last_confirmation
        self.last_confirmation = None
        return pending

    def run(self, actions: List[Dict[str, Any]], shot: Shot | None,
            on_status: Optional[Callable[[str], None]] = None,
            assume_confirmed: bool = False) -> List[str]:
        self.last_confirmation = None
        results: List[str] = []
        flat = list(actions or [])
        for index, action in enumerate(flat):
            if not isinstance(action, dict):
                continue
            kind = str(action.get("type", "")).lower()
            verdict = self.gate.check(action)
            if verdict.action == "deny":
                detail = f"refused: {verdict.reason}"
                results.append(detail)
                if on_status:
                    on_status(detail)
                continue
            if verdict.action == "confirm" and not (assume_confirmed and index == 0):
                self.last_confirmation = {
                    "action": action,
                    "remaining": flat[index + 1:],
                    "reason": verdict.reason,
                }
                detail = f"needs confirmation: {verdict.reason}"
                results.append(detail)
                if on_status:
                    on_status(detail)
                return results
            device = str(action.get("device") or "desktop").strip().lower()
            if device not in ("", "desktop", "laptop", "this"):
                # Another body. Send the whole action; it is the phone that
                # knows how to find a button, this machine only knows why.
                detail = self._remote(device, action, kind)
                if detail:
                    results.append(detail)
                    if on_status:
                        on_status(detail)
                continue
            try:
                detail = self._one(kind, action, shot)
            except Exception as exc:  # noqa: BLE001 - one bad action must not stop the rest
                detail = f"failed: {kind}: {type(exc).__name__}: {exc}"
            if detail:
                results.append(detail)
                if on_status:
                    on_status(detail)
        return results

    # ------------------------------------------------------------------ helpers
    def _coords(self, action: Dict[str, Any], shot: Shot | None):
        if shot is None:
            return None, None
        if "x" in action and "y" in action:
            return shot.norm_to_screen(action["x"], action["y"])
        return None, None

    def _type(self, text: str) -> str:
        text = str(text)
        if self.x.type_text(text, float(self.cfg.get("typing_delay_ms", 6))):
            return f'typed "{text[:60]}"'
        if self.clipboard:
            self.clipboard(text)
            time.sleep(0.2)
            self.x.press_combo("ctrl+v")
            return f'pasted "{text[:60]}"'
        self.x.type_text(text, 6)
        return f'typed "{text[:60]}"'

    def _denied(self, cmd: str) -> bool:
        return any(p.search(cmd) for p in self.deny)

    def _remote(self, device: str, action: Dict[str, Any], kind: str) -> str:
        """Hand one action to a paired device and wait for what actually happened."""
        if self.link is None:
            return f"no link to {device} (start the hub with `jarvis run`)"
        if not self.link.has(device):
            known = ", ".join(d.id for d in self.link.registry.all()) or "none"
            return f"no device named {device} (known: {known})"
        return self.link.run(device, action, kind=kind)

    # ------------------------------------------------------------------ actions
    def _one(self, kind: str, action: Dict[str, Any], shot: Shot | None) -> str:
        if kind in ("click", "double_click", "right_click"):
            x, y = self._coords(action, shot)
            button = 3 if kind == "right_click" else 1
            count = 2 if kind == "double_click" else 1
            if x is None and ("x" in action or "y" in action):
                return f"{kind} needs both x and y"
            self.x.click(x, y, button=button, count=count)
            where = f"({x},{y})" if x is not None else "at the pointer"
            return f"{kind.replace('_', ' ')} {where}"

        if kind == "move":
            x, y = self._coords(action, shot)
            self.x.move(x, y)
            return f"moved to ({x},{y})"

        if kind == "drag":
            if shot is None:
                return "failed: drag needs a screenshot"
            try:
                x1, y1 = shot.norm_to_screen(action["x1"], action["y1"])
                x2, y2 = shot.norm_to_screen(action["x2"], action["y2"])
            except Exception:
                return "failed: drag needs x1, y1, x2 and y2"
            self.x.drag(int(x1), int(y1), int(x2), int(y2))
            return f"dragged ({int(x1)},{int(y1)}) to ({int(x2)},{int(y2)})"

        if kind == "type":
            return self._type(action.get("text", ""))

        if kind == "key":
            combo = action.get("keys") or action.get("key") or ""
            self.x.press_combo(combo)
            return f"pressed {combo}"

        if kind == "screenshot":
            path = save_screenshot()
            if action.get("open", True):
                subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return f"saved screenshot and opened it: {path}"
            return f"saved screenshot: {path}"

        if kind == "wait":
            time.sleep(max(0.0, min(8.0, float(action.get("ms", 300)) / 1000.0)))
            return ""

        if kind == "scroll":
            self.x.scroll(int(action.get("dy", -300)))
            return "scrolled"

        if kind == "open_url":
            url = str(action.get("url", "")).strip()
            if not url.startswith(("http://", "https://")):
                return "refused non-http url"
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return f"opened {url[:60]}"

        if kind == "terminal":
            return self._terminal(str(action.get("cmd", "")).strip())

        if kind == "launch":
            cmd = str(action.get("cmd") or action.get("app") or "").strip()
            args = [str(a) for a in (action.get("args") or [])]
            if not cmd:
                return "failed: launch with no command"
            background = bool(action.get("background", False))
            previous = self.x.active_window_id() if background else 0
            if resolve_command(cmd):
                subprocess.Popen([cmd, *args], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                if background and previous:
                    time.sleep(0.8)
                    self.x.activate(previous)
                return f"launched {cmd}"
            if not args:
                path = Path(cmd).expanduser()
                if path.exists() and resolve_command("xdg-open"):
                    subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
                    return f"opened path {path.name}"
                found = find_desktop_app(cmd)
                if found is not None:
                    argv, label = found
                    subprocess.Popen([*argv], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
                    if background and previous:
                        time.sleep(0.8)
                        self.x.activate(previous)
                    return f"launched {label}"
            return f"failed: app not found: {cmd}"

        if kind == "focus":
            app = str(action.get("app") or action.get("cmd") or action.get("title") or "").strip()
            win = self.x.window_for(app)
            if win is None:
                return f"failed: no open window for {app}"
            self.x.activate(win["wid"])
            return f"focused {app}"

        if kind == "arrange":
            apps = action.get("apps") or action.get("windows") or []
            if isinstance(apps, str):
                apps = [apps]
            layout = str(action.get("layout") or "side_by_side")
            gap = int(action.get("gap", 8) or 8)
            return self.x.arrange([str(a) for a in apps], layout,
                                  action.get("focus"), gap)

        if kind == "shell":
            return self._shell(str(action.get("cmd", "")).strip())

        if kind == "fill_form":
            return self._fill_form(action, shot)

        if kind == "remember":
            if self.memory is None:
                return "memory is off in config"
            text = str(action.get("text") or "").strip()
            key = self.memory.remember(str(action.get("key") or ""), text)
            return f"remembered {key}: {text[:60]}" if key else "nothing to remember"

        if kind == "forget":
            if self.memory is None:
                return "memory is off in config"
            removed = self.memory.forget(str(action.get("key") or ""))
            return (f"forgot {', '.join(removed)}" if removed
                    else "nothing matched that memory")

        return f"failed: unknown action {kind!r}"

    def _terminal(self, cmd: str) -> str:
        if not cmd:
            return "failed: terminal with no command"
        if self._denied(cmd):
            return f"refused: {cmd[:60]} looks destructive"
        if not self.cfg.get("allow_shell", True):
            return "failed: shell actions are disabled in config"
        # Check a plain command before opening a window, so a missing tool is
        # reported honestly instead of flashing a terminal and claiming success.
        first = cmd.strip().split()[0] if cmd.strip() else ""
        if re.fullmatch(r"[A-Za-z0-9_./~+-]+", first):
            builtin = first in {"cd", "echo", "printf", "sleep", "exec", "env",
                                "export", "source", ".", "true", "false", "command"}
            if not builtin and resolve_command(first) is None:
                return f"failed: command not found: {first}"
        # Interactive login shell: it loads the user's normal PATH (fnm/npm,
        # local tools) which the systemd service PATH does not have. Keep the
        # window open after the command exits, so errors stay visible instead
        # of the terminal closing in a flash.
        wrapped = f"{cmd}; rc=$?; [ $rc -ne 0 ] && echo \"[command exited: $rc]\"; exec bash"
        for binary, prefix in TERMINALS:
            if shutil.which(binary):
                subprocess.Popen([binary, *prefix, wrapped],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
                return f"opened terminal: {cmd[:60]}"
        return "failed: no terminal emulator found"

    def _shell(self, cmd: str) -> str:
        if not cmd:
            return "failed: empty shell command"
        if self._denied(cmd):
            return f"refused: {cmd[:80]} looks destructive"
        if not self.cfg.get("allow_shell", True):
            return "failed: shell actions are disabled in config"
        try:
            proc = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                                  timeout=float(self.cfg.get("action_timeout_s", 12)))
            out = ((proc.stderr or "") if proc.returncode else (proc.stdout or proc.stderr or ""))
            out = out.strip().replace("\n", " ")[:120]
            if proc.returncode != 0:
                return f"failed: `{cmd[:50]}` -> {out or f'exit {proc.returncode}'}"
            return f"ran `{cmd[:50]}` -> {out or 'ok'}"
        except subprocess.TimeoutExpired:
            return f"failed: `{cmd[:40]}` timed out"

    def _fill_form(self, action: Dict[str, Any], shot: Shot) -> str:
        fields = action.get("fields") or []
        filled = 0
        skipped = 0
        for field in fields:
            if not isinstance(field, dict) or "text" not in field:
                continue
            if is_sensitive_field(field):
                # Passwords, OTPs, card and bank fields are never filled.
                skipped += 1
                continue
            x, y = self._coords(field, shot)
            if x is not None:
                # Browsers pop an autocomplete dropdown as soon as a field gets
                # focus or a keystroke. It covers the next input, swallows its
                # click and the value lands in the wrong field (seen on the
                # test form: the company went into City). Escape closes it.
                self.x.press_combo("Escape")
                time.sleep(0.06)
                self.x.click(x, y)
                time.sleep(0.18)
                self.x.press_combo("ctrl+a")   # replace whatever is already there
                time.sleep(0.04)
            self._type(field["text"])
            time.sleep(0.05)
            self.x.press_combo("Escape")
            time.sleep(0.04)
            filled += 1
        note = f", skipped {skipped} sensitive field(s)" if skipped else ""
        return f"filled {filled} field(s){note}"
