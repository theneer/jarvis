"""Find memory-heavy desktop windows that have really been idle.

X11 exposes windows, not browser tabs. A browser window is therefore one
target: Jarvis can ask about the whole window, but it cannot know which tab
inside it was last used. That distinction is deliberate. Closing a process or
guessing a tab from its window title is how people lose work.

The watcher is conservative:

* only normal application windows with a ``_NET_WM_PID``;
* only windows that have not been active for ``idle_minutes``;
* only process trees above ``min_memory_mb``;
* never Jarvis, Hermes, OmniRoute, or a terminal running a job;
* never a document whose title says it is modified;
* close with ``_NET_CLOSE_WINDOW`` (the same graceful request as the window
  manager's close button), never with a signal or ``kill``.
"""

from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from Xlib import X, display, protocol

PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")
MB = 1024 * 1024

# Processes that must never be sacrificed to a desktop cleanup pass. The
# strings are matched against the whole process tree, because a terminal's own
# RSS is tiny; its child is the real memory user.
PROTECT_TERMS = (
    "jarvis",
    "omniroute",
    "hermes",
    "freebuff",
    "codebuff",
    "codex",
    "claude",
)

SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh", "tcsh", "csh"}
TERMINAL_HELPERS = {
    "gnome-terminal-", "gnome-terminal-server", "kgx", "konsole", "xterm",
    "alacritty", "kitty", "wezterm", "terminator", "tilix", "xfce4-terminal",
}
SKIP_CLASSES = {
    "gnome-shell", "gjs", "xdg-desktop-portal-gnome", "xdg-desktop-portal",
    "systemd", "xorg", "xwayland",
}
BROWSER_TERMS = ("firefox", "navigator", "chrome", "chromium", "brave", "edge", "opera")
TERMINAL_TERMS = ("terminal", "konsole", "xterm", "alacritty", "kitty", "wezterm", "tilix")
DOCUMENT_TERMS = ("libreoffice", "soffice", "onlyoffice", "evince", "okular", "zathura")


@dataclass(frozen=True)
class Target:
    wid: int
    pid: int
    title: str
    app: str
    kind: str
    rss_mb: int
    idle_s: float
    last_active: float
    center: Tuple[int, int]

    @property
    def key(self) -> Tuple[int, str]:
        return self.pid, self.app

    @property
    def idle_minutes(self) -> int:
        return max(1, int(self.idle_s // 60))

    @property
    def label(self) -> str:
        if self.kind == "terminal":
            return "Terminal"
        if self.kind == "browser":
            return f"{self.app} window"
        if self.kind == "document":
            return f"{self.app} document"
        return f"{self.app} window"


@dataclass(frozen=True)
class PendingCleanup:
    target: Target
    asked_at: float
    deadline: float


@dataclass
class _Proc:
    pid: int
    ppid: int
    rss_kb: int
    comm: str
    cmdline: str


class IdleWatcher:
    """Scan the current X11 session for idle memory hogs."""

    def __init__(self, options: Optional[dict] = None):
        opts = options or {}
        self.min_memory_mb = max(50, int(opts.get("min_memory_mb", 500)))
        self.idle_seconds = max(60, int(opts.get("idle_minutes", 10)) * 60)
        self.confirm_seconds = max(30, int(opts.get("confirm_minutes", 5)) * 60)
        self.graceful_timeout_s = max(1.0, float(opts.get("graceful_timeout_s", 8)))
        self.allow_terminals = bool(opts.get("allow_terminals", True))
        self.allow_browsers = bool(opts.get("allow_browsers", False))
        self._display = None
        self._lock = threading.RLock()
        self._atoms: Dict[str, int] = {}
        self._last_active: Dict[int, float] = {}
        self._last_seen: Dict[int, float] = {}

    # ----------------------------------------------------------------- display
    def _d(self):
        if self._display is None:
            self._display = display.Display()
        return self._display

    def _atom(self, name: str) -> int:
        if name not in self._atoms:
            self._atoms[name] = self._d().intern_atom(name)
        return self._atoms[name]

    def _active_window(self) -> int:
        root = self._d().screen().root
        prop = root.get_full_property(self._atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType)
        try:
            return int(prop.value[0]) if prop and prop.value else 0
        except (TypeError, ValueError, IndexError):
            return 0

    def _windows(self) -> List[dict]:
        d = self._d()
        root = d.screen().root
        prop = root.get_full_property(self._atom("_NET_CLIENT_LIST"), X.AnyPropertyType)
        if not prop:
            return []
        normal = self._atom("_NET_WM_WINDOW_TYPE_NORMAL")
        out: List[dict] = []
        for wid in prop.value:
            try:
                win = d.create_resource_object("window", wid)
                wtype = win.get_full_property(self._atom("_NET_WM_WINDOW_TYPE"),
                                              X.AnyPropertyType)
                if not wtype or normal not in wtype.value:
                    continue
                pid_prop = win.get_full_property(self._atom("_NET_WM_PID"),
                                                 X.AnyPropertyType)
                if not pid_prop or not pid_prop.value:
                    continue
                pid = int(pid_prop.value[0])
                if pid <= 0:
                    continue
                title_prop = win.get_full_property(self._atom("_NET_WM_NAME"),
                                                   X.AnyPropertyType)
                title = ""
                if title_prop and title_prop.value:
                    value = title_prop.value
                    title = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
                if not title:
                    try:
                        title = win.get_wm_name() or ""
                    except Exception:
                        title = ""
                class_prop = win.get_full_property(self._atom("WM_CLASS"), X.AnyPropertyType)
                wm_class = ""
                if class_prop and class_prop.value:
                    raw = class_prop.value
                    if isinstance(raw, bytes):
                        wm_class = " ".join(part.decode("utf-8", "replace")
                                            for part in raw.split(b"\0") if part)
                    else:
                        wm_class = str(raw)
                geom = win.get_geometry()
                coords = root.translate_coords(win, 0, 0)
                cx = int(coords.x + geom.width / 2)
                cy = int(coords.y + geom.height / 2)
                out.append({
                    "wid": int(wid), "pid": pid, "title": title.strip(),
                    "wm_class": wm_class.strip(), "width": int(geom.width),
                    "height": int(geom.height), "center": (cx, cy),
                })
            except Exception:
                continue
        return out

    # ---------------------------------------------------------------- processes
    @staticmethod
    def _read_procs() -> Dict[int, _Proc]:
        procs: Dict[int, _Proc] = {}
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            pid = int(name)
            try:
                stat = open(f"/proc/{pid}/stat", "r", encoding="utf-8",
                            errors="replace").read()
                left, right = stat.find("("), stat.rfind(")")
                if left < 0 or right <= left:
                    continue
                comm = stat[left + 1:right]
                fields = stat[right + 2:].split()
                ppid = int(fields[1])
                rss_pages = int(fields[21])
                try:
                    raw = open(f"/proc/{pid}/cmdline", "rb").read()
                    cmdline = raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()
                except OSError:
                    cmdline = ""
                procs[pid] = _Proc(pid, ppid, max(0, rss_pages) * PAGE_SIZE // 1024,
                                   comm, cmdline)
            except (OSError, ValueError, IndexError):
                continue
        return procs

    @staticmethod
    def _tree(pid: int, procs: Dict[int, _Proc]) -> List[_Proc]:
        children: Dict[int, List[int]] = {}
        for p in procs.values():
            children.setdefault(p.ppid, []).append(p.pid)
        out: List[_Proc] = []
        stack, seen = [pid], set()
        while stack:
            current = stack.pop()
            if current in seen or current not in procs:
                continue
            seen.add(current)
            out.append(procs[current])
            stack.extend(children.get(current, ()))
        return out

    @staticmethod
    def _protected(pid: int, procs: Dict[int, _Proc]) -> bool:
        for p in IdleWatcher._tree(pid, procs):
            text = f"{p.comm} {p.cmdline}".lower()
            if any(term in text for term in PROTECT_TERMS):
                return True
        return False

    @staticmethod
    def _terminal_busy(pid: int, procs: Dict[int, _Proc]) -> bool:
        """A terminal is safe only when its tree is just terminal + shell."""
        for p in IdleWatcher._tree(pid, procs):
            if p.pid == pid:
                continue
            comm = p.comm.lower().strip()
            if comm in SHELLS or comm in TERMINAL_HELPERS:
                continue
            if comm.startswith("gnome-terminal"):
                continue
            return True
        return False

    @staticmethod
    def _unsaved(title: str) -> bool:
        return bool(re.search(r"(^|\s)\*|\[modified\]|\(modified\)|unsaved",
                              title or "", re.IGNORECASE))

    @staticmethod
    def _kind(wm_class: str, title: str, comm: str) -> str:
        text = f"{wm_class} {title} {comm}".lower()
        if any(term in text for term in BROWSER_TERMS):
            return "browser"
        if any(term in text for term in TERMINAL_TERMS):
            return "terminal"
        if any(term in text for term in DOCUMENT_TERMS):
            return "document"
        return "app"

    @staticmethod
    def _app_name(wm_class: str, title: str, comm: str, kind: str) -> str:
        text = f"{wm_class} {title} {comm}".lower()
        if kind == "browser":
            for name, label in (("firefox", "Firefox"), ("chrome", "Chrome"),
                                ("chromium", "Chromium"), ("brave", "Brave"),
                                ("edge", "Edge"), ("opera", "Opera")):
                if name in text:
                    return label
            return "Browser"
        if kind == "terminal":
            return "Terminal"
        if kind == "document":
            for name, label in (("libreoffice", "LibreOffice"), ("soffice", "LibreOffice"),
                                ("onlyoffice", "OnlyOffice"), ("evince", "Evince"),
                                ("okular", "Okular"), ("zathura", "Zathura")):
                if name in text:
                    return label
            return "Document"
        first = (wm_class.split() or [comm or "Application"])[0]
        return first.replace("_", " ").replace("-", " ").strip().title() or "Application"

    # --------------------------------------------------------------------- scan
    def scan(self) -> List[Target]:
        with self._lock:
            now = time.time()
            active = self._active_window()
            procs = self._read_procs()
            windows = self._windows()
            alive = {w["wid"] for w in windows}
            for wid in list(self._last_active):
                if wid not in alive:
                    del self._last_active[wid]
            for w in windows:
                wid = w["wid"]
                if wid == active:
                    self._last_active[wid] = now
                elif wid not in self._last_active:
                    # We only know what happened while Jarvis was watching. A
                    # window found for the first time starts its idle clock now,
                    # so a restart never causes an immediate close.
                    self._last_active[wid] = now

            candidates: List[Target] = []
            own = os.getpid()
            for w in windows:
                wid, pid = w["wid"], w["pid"]
                if wid == active or pid == own:
                    continue
                if not w["title"] or w["width"] < 180 or w["height"] < 100:
                    continue
                proc = procs.get(pid)
                if proc is None:
                    continue
                wm_class = w["wm_class"].lower()
                if any(skip in wm_class for skip in SKIP_CLASSES):
                    continue
                kind = self._kind(wm_class, w["title"], proc.comm)
                if kind == "browser" and not self.allow_browsers:
                    continue
                if kind == "terminal" and not self.allow_terminals:
                    continue
                if self._protected(pid, procs):
                    continue
                if kind == "terminal" and self._terminal_busy(pid, procs):
                    continue
                if self._unsaved(w["title"]):
                    continue
                tree = self._tree(pid, procs)
                rss_mb = sum(p.rss_kb for p in tree) // 1024
                if rss_mb < self.min_memory_mb:
                    continue
                last_active = self._last_active.get(wid, now)
                idle_s = now - last_active
                if idle_s < self.idle_seconds:
                    continue
                candidates.append(Target(
                    wid=wid, pid=pid, title=w["title"],
                    app=self._app_name(wm_class, w["title"], proc.comm, kind),
                    kind=kind, rss_mb=rss_mb, idle_s=idle_s,
                    last_active=last_active, center=w["center"],
                ))
            candidates.sort(key=lambda t: (-t.rss_mb, -t.idle_s))
            return candidates

    # ------------------------------------------------------------------ checks
    def window_exists(self, wid: int) -> bool:
        with self._lock:
            try:
                win = self._d().create_resource_object("window", wid)
                win.get_attributes()
                return True
            except Exception:
                return False

    def active_window(self) -> int:
        with self._lock:
            return self._active_window()

    def last_active(self, wid: int) -> float:
        with self._lock:
            return self._last_active.get(wid, 0.0)

    def center_of(self, wid: int) -> Optional[Tuple[int, int]]:
        with self._lock:
            for w in self._windows():
                if w["wid"] == wid:
                    return w["center"]
        return None

    def title_of(self, wid: int) -> str:
        with self._lock:
            for w in self._windows():
                if w["wid"] == wid:
                    return w["title"]
        return ""

    def still_safe(self, target: Target) -> Tuple[bool, str]:
        """Re-check just before closing; the world may have changed."""
        with self._lock:
            if not self.window_exists(target.wid):
                return False, "it already closed"
            if self._active_window() == target.wid:
                return False, "you're using it"
            if self.last_active(target.wid) > target.last_active + 1.0:
                return False, "you used it again"
            procs = self._read_procs()
            if self._protected(target.pid, procs):
                return False, "it is running protected work"
            if target.kind == "terminal" and self._terminal_busy(target.pid, procs):
                return False, "a job is running in it"
            # Read the title again: an editor often adds "*" only when the
            # first edit happens, after the prompt was shown.
            title = self.title_of(target.wid) or target.title
            if self._unsaved(title):
                return False, "it has unsaved changes"
            return True, ""

    # ------------------------------------------------------------------- close
    def close_window(self, wid: int) -> bool:
        """Ask the window manager to close a window gracefully.

        This is the same client message a title-bar close button sends. Apps
        that need to save can still show their prompt; nothing is SIGKILLed.
        """
        with self._lock:
            try:
                d = self._d()
                root = d.screen().root
                win = d.create_resource_object("window", wid)
                protocols = win.get_wm_protocols() or []
                wm_delete = self._atom("WM_DELETE_WINDOW")
                if wm_delete in protocols:
                    event = protocol.event.ClientMessage(
                        window=win,
                        client_type=self._atom("WM_PROTOCOLS"),
                        data=(32, [wm_delete, X.CurrentTime, 0, 0, 0]),
                    )
                    win.send_event(event)
                else:
                    event = protocol.event.ClientMessage(
                        window=root,
                        client_type=self._atom("_NET_CLOSE_WINDOW"),
                        data=(32, [wid, 2, X.CurrentTime, 0, 0]),
                    )
                    root.send_event(event, event_mask=X.SubstructureRedirectMask |
                                    X.SubstructureNotifyMask)
                d.flush()
                return True
            except Exception:
                return False

    def wait_closed(self, wid: int, timeout: Optional[float] = None) -> bool:
        deadline = time.time() + (self.graceful_timeout_s if timeout is None else timeout)
        while time.time() < deadline:
            if not self.window_exists(wid):
                return True
            time.sleep(0.25)
        return not self.window_exists(wid)


def format_size(mb: int) -> str:
    if mb >= 1024:
        return f"{mb / 1024:.1f} GB"
    return f"{int(mb)} MB"
