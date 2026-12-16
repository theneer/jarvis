"""Instant commands: small, strict voice phrases that skip the cloud model.

Every match becomes ordinary Jarvis actions, so it passes the same safety gate
and executor as model-planned actions. Anything ambiguous returns None and
goes to the brain as before.
"""

from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .speech import clean_transcript
from .tools import resolve_command

REPEAT_WINDOW_S = 15.0
NOTCH_PX = 120
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
TYPE_MAX_CHARS = 240

_TASKY = re.compile(
    r"\b(and|then|to|into|onto|with|for|from|about|after|before|until|so|that|which|if)\b|[,;!?]",
    re.I,
)
_POLITE_LEAD = re.compile(
    r"^(?:(?:hey|hi|ok|okay|please)\s+)+(?:jarvis[\s,]+)?|^(?:jarvis[\s,]+)",
    re.I,
)
_POLITE_TAIL = re.compile(r"[\s,.!]+please[.!]*$", re.I)

_SCROLL = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(\d{1,2})\s*(?:times|notches|steps)?"
    r"|(?:\s+(?:a\s+little(?:\s+bit)?|a\s+lot|more)))?$",
    re.I,
)
_SCROLL_PAGE = re.compile(
    r"^(?:scroll|go|move)\s+(up|down)\s+(?:by\s+|one\s+|a\s+)?(?:full\s+|whole\s+)?(?:page|screen)$",
    re.I,
)
_PAGE_KEY = re.compile(r"^page\s+(up|down)$", re.I)
_ANOTHER_PAGE = re.compile(r"^(?:another|one\s+more|next)\s+(?:full\s+)?(?:page|screen)$|^another\s+one$", re.I)
_SCROLL_AGAIN = re.compile(r"^(?:again|do\s+it\s+again|repeat(?:\s+that)?)$", re.I)
_SCROLL_MORE = re.compile(r"^a\s+little\s+more$", re.I)
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.I)
_CLICK = re.compile(r"^(?:(double|right)[\s-]+)?click(?:\s+(?:here|there|it|that))?$", re.I)
_OPEN = re.compile(r"^open\s+(.+)$", re.I)
_SIDE_KEEP = re.compile(
    r"^(?:open|launch|start)\s+(?P<first>.+?)\s+and\s+(?:keep|leave|show)\s+"
    r"(?:the\s+)?(?P<keep>.+?)\s+(?:also\s+)?(?:visible|open|on\s+screen|in\s+view|showing)$",
    re.I,
)
_SIDE_BY = re.compile(
    r"^(?:open|launch|start)\s+(?P<first>.+?)\s+(?:side\s+by\s+side|next\s+to)\s+"
    r"(?:with\s+)?(?:the\s+)?(?P<keep>.+?)$",
    re.I,
)
_TILE = re.compile(
    r"^(?:tile|arrange)\s+(?:the\s+)?(?P<first>.+?)\s+and\s+(?:the\s+)?"
    r"(?P<keep>.+?)(?:\s+(?:side\s+by\s+side|next\s+to\s+each\s+other))?$",
    re.I,
)
_TYPE = re.compile(r"^type\s+(.+)$", re.I)
_PRESS = re.compile(r"^press\s+(.+)$", re.I)
_ZOOM = re.compile(r"^zoom\s+(in|out|reset)$", re.I)
_SCREENSHOT = re.compile(
    r"^(?:(?:take|capture|grab)\s+(?:(?:a|the)\s+)?(?:screenshot|screen|display)|screenshot)"
    r"(?:\s+of\s+(?:(?:the|my)\s+)?(?:screen|display))?"
    r"(?:\s+and\s+(?:show|open)(?:\s+me)?"
    r"(?:\s+(?:it|that|this|the\s+screen|the\s+screenshot|that\s+screen|this\s+screen|that\s+screenshot|this\s+screenshot))?)?$",
    re.I,
)

_SHORTCUTS: Dict[str, tuple[str, str]] = {
    "new tab": ("ctrl+t", "Opened a new tab."),
    "close tab": ("ctrl+w", "Closed the tab."),
    "reopen tab": ("ctrl+shift+t", "Reopened the tab."),
    "reopen closed tab": ("ctrl+shift+t", "Reopened the tab."),
    "go back": ("alt+left", "Went back."),
    "back": ("alt+left", "Went back."),
    "go forward": ("alt+right", "Went forward."),
    "forward": ("alt+right", "Went forward."),
    "reload": ("ctrl+r", "Reloaded."),
    "refresh": ("ctrl+r", "Reloaded."),
    "undo": ("ctrl+z", "Undid that."),
    "redo": ("ctrl+shift+z", "Redid that."),
    "copy": ("ctrl+c", "Copied."),
    "paste": ("ctrl+v", "Pasted."),
    "cut": ("ctrl+x", "Cut."),
    "select all": ("ctrl+a", "Selected all."),
    "find": ("ctrl+f", "Opened find."),
    "open find": ("ctrl+f", "Opened find."),
    "find on page": ("ctrl+f", "Opened find."),
    "open find bar": ("ctrl+f", "Opened find."),
}

_APPS: Dict[str, tuple[str, str]] = {
    "chrome": ("google-chrome", "google-chrome"),
    "google chrome": ("google-chrome", "google-chrome"),
    "chromium": ("chromium", "chromium"),
    "firefox": ("firefox", "firefox"),
    "terminal": ("gnome-terminal", "gnome-terminal"),
    "console": ("gnome-terminal", "gnome-terminal"),
    "files": ("nautilus", "nautilus"),
    "file manager": ("nautilus", "nautilus"),
    "calculator": ("gnome-calculator", "gnome-calculator"),
    "settings": ("gnome-control-center", "gnome-control-center"),
    "text editor": ("gedit", "gedit"),
    "editor": ("gedit", "gedit"),
    "code": ("code", "code"),
    "vs code": ("code", "code"),
    "vscode": ("code", "code"),
    "vlc": ("vlc", "vlc"),
    "spotify": ("spotify", "spotify"),
    "slack": ("slack", "slack"),
    "discord": ("discord", "discord"),
    "telegram": ("telegram-desktop", "telegram-desktop"),
    "whatsapp": ("whatsapp", "whatsapp"),
}

_SPECIAL_KEYS = {
    "return", "enter", "escape", "esc", "tab", "space", "backspace",
    "delete", "del", "insert", "up", "down", "left", "right", "home",
    "end", "pageup", "pagedown", "prior", "next", "equal", "minus",
    "comma", "period", "slash",
} | {f"f{i}" for i in range(1, 13)}

_MODIFIERS = {
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift",
    "super": "super", "meta": "super", "cmd": "super",
}
_KEY_ALIASES = {"enter": "return", "del": "delete", "esc": "escape"}

_MAX_OPEN_CHARS = 60


@dataclass
class Instant:
    actions: List[Dict[str, Any]]
    say: str
    kind: str = "command"


def _strip_polite(text: str) -> str:
    out = clean_transcript(text)
    for _ in range(3):
        newer = _POLITE_LEAD.sub("", out)
        newer = _POLITE_TAIL.sub("", newer).strip()
        if newer == out:
            break
        out = newer
    return out.strip()


def normalize_combo(raw: str) -> Optional[str]:
    """Validate a key chord and normalize aliases; None when unsafe to parse."""
    parts = [p.strip().lower() for p in raw.replace(" ", "+").split("+") if p.strip()]
    if not parts or len(parts) > 5:
        return None
    *mods, key = parts
    out_mods: List[str] = []
    for mod in mods:
        if mod not in _MODIFIERS:
            return None
        norm = _MODIFIERS[mod]
        if norm not in out_mods:
            out_mods.append(norm)
    key = _KEY_ALIASES.get(key, key)
    if len(key) == 1:
        if not key.isalnum():
            if key not in {"=", "-", ",", ".", "/"}:
                return None
    elif key not in _SPECIAL_KEYS:
        return None
    return "+".join(out_mods + [key])


class InstantRouter:
    def __init__(self) -> None:
        self._last_scroll: Optional[tuple[float, Dict[str, Any], str]] = None

    @staticmethod
    def _app_target(raw: str) -> Optional[tuple[str, str]]:
        name = re.sub(r"^(?:the|my)\s+", "", raw.strip(), flags=re.I)
        name = re.sub(r"\s+(?:window|app|application)$", "", name, flags=re.I).strip().lower()
        if name in ("browser", "web browser"):
            for browser in ("firefox", "google-chrome", "chromium", "brave-browser"):
                if resolve_command(browser):
                    return browser, browser
            return None
        if name in _APPS:
            binary, display = _APPS[name]
            if resolve_command(binary) or resolve_command(display):
                return binary, display
        return None

    def match(self, text: str) -> Optional[Instant]:
        raw = _strip_polite(text)
        if not raw:
            return None

        side = _SIDE_KEEP.match(raw) or _SIDE_BY.match(raw) or _TILE.match(raw)
        if side:
            first = self._app_target(side.group("first"))
            keep = self._app_target(side.group("keep"))
            if first and keep:
                actions = [
                    {"type": "launch", "cmd": first[0]},
                    {"type": "wait", "ms": 900},
                    {"type": "arrange", "apps": [keep[0], first[0]],
                     "layout": "side_by_side", "focus": keep[0]},
                ]
                return Instant(actions,
                               f"Opening {first[1]} next to {keep[1]}.", "arrange")

        # Text commands keep their original case and punctuation.
        type_match = _TYPE.match(raw)
        if type_match:
            value = type_match.group(1).strip().strip('"\'')
            if not value or len(value) > TYPE_MAX_CHARS or any(c in value for c in "\r\n\t"):
                return None
            low = value.lower()
            if re.search(r"\b(a|an|the|reply|email|message|letter|paragraph|essay|summary|code|script|document)\b", low):
                return None
            return Instant([{"type": "type", "text": value}], "Typed it.", "type")

        low = raw.lower().strip()
        if _SCREENSHOT.match(low):
            return Instant([{"type": "screenshot", "open": True}],
                           "Took a screenshot and opened it.", "screenshot")
        if _TASKY.search(low):
            return None
        low = re.sub(r"[\s.]+$", "", low) or low

        if _CLICK.match(low):
            kind = (_CLICK.match(low).group(1) or "").lower()
            if kind == "double":
                return Instant([{"type": "double_click"}], "Double clicked.", "click")
            if kind == "right":
                return Instant([{"type": "right_click"}], "Right clicked.", "click")
            return Instant([{"type": "click"}], "Clicked.", "click")

        open_match = _OPEN.match(low)
        if open_match:
            name = open_match.group(1).strip()
            if len(name) > _MAX_OPEN_CHARS:
                return None
            target = self._app_target(name)
            if target:
                binary, display = target
                return Instant([{"type": "launch", "cmd": binary}], f"Opening {display}.", "open")

        page_scroll = _SCROLL_PAGE.match(low)
        if page_scroll:
            direction = page_scroll.group(1).lower()
            key = "pagedown" if direction == "down" else "pageup"
            action = {"type": "key", "keys": key}
            self._remember_scroll(action, "page")
            return Instant([action], f"Scrolled {direction} a page.", "scroll")

        page_key = _PAGE_KEY.match(low)
        if page_key:
            direction = page_key.group(1).lower()
            action = {"type": "key", "keys": "pagedown" if direction == "down" else "pageup"}
            self._remember_scroll(action, "page")
            return Instant([action], f"Scrolled {direction} a page.", "scroll")

        if _SCROLL_AGAIN.match(low) or _SCROLL_MORE.match(low) or _ANOTHER_PAGE.match(low):
            if self._last_scroll and time.time() - self._last_scroll[0] <= REPEAT_WINDOW_S:
                _, action, mode = self._last_scroll
                if _ANOTHER_PAGE.match(low) and mode != "page":
                    new_action = {"type": "key", "keys": "pagedown"}
                    self._remember_scroll(new_action, "page")
                    return Instant([new_action], "Scrolled down a page.", "scroll")
                new_action = dict(action)
                if _SCROLL_MORE.match(low) and new_action.get("type") == "scroll":
                    dy = int(new_action.get("dy", -300))
                    new_action["dy"] = int(dy / 2) if abs(dy) < 200 else (300 if dy > 0 else -300) // 2
                self._remember_scroll(new_action, mode)
                return Instant([new_action], "Scrolled again." if not _SCROLL_MORE.match(low)
                               else "Scrolled a little more.", "scroll")
            return None

        scroll = _SCROLL.match(low)
        if scroll:
            direction = scroll.group(1).lower()
            sign = 1 if direction == "down" else -1
            num = scroll.group(2)
            if num and num.isdigit():
                dy = sign * max(1, min(MAX_NOTCHES, int(num))) * NOTCH_PX
            elif "little" in low:
                dy = sign * 100
            elif "lot" in low:
                dy = sign * 600
            elif "more" in low:
                dy = sign * 300
            else:
                dy = sign * DEFAULT_NOTCHES * NOTCH_PX
            action = {"type": "scroll", "dy": dy}
            self._remember_scroll(action, "scroll")
            return Instant([action], f"Scrolled {direction}.", "scroll")

        if _TAB.match(low):
            which = _TAB.match(low).group(1).lower()
            if which == "next":
                return Instant([{"type": "key", "keys": "ctrl+tab"}], "Next tab.", "shortcut")
            return Instant([{"type": "key", "keys": "ctrl+shift+tab"}], "Previous tab.", "shortcut")

        zoom = _ZOOM.match(low)
        if zoom:
            which = zoom.group(1).lower()
            key = {"in": "ctrl+equal", "out": "ctrl+minus", "reset": "ctrl+0"}[which]
            say = {"in": "Zoomed in.", "out": "Zoomed out.", "reset": "Zoom reset."}[which]
            return Instant([{"type": "key", "keys": key}], say, "shortcut")

        if low in _SHORTCUTS:
            keys, say = _SHORTCUTS[low]
            return Instant([{"type": "key", "keys": keys}], say, "shortcut")

        press = _PRESS.match(low)
        if press:
            combo = normalize_combo(press.group(1))
            if combo:
                return Instant([{"type": "key", "keys": combo}], f"Pressed {combo}.", "shortcut")

        return None

    def _remember_scroll(self, action: Dict[str, Any], mode: str) -> None:
        self._last_scroll = (time.time(), dict(action), mode)
