"""Find the tools and apps that are really installed on this PC.

The systemd service PATH is smaller than a normal terminal PATH (for example
fnm/npm tools live outside it), so lookups run through the user's login shell.
"""

from __future__ import annotations

import functools
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_DESKTOP_DIRS = [
    Path.home() / ".local/share/applications",
    Path("/usr/local/share/applications"),
    Path("/usr/share/applications"),
    Path("/var/lib/snapd/desktop/applications"),
    Path.home() / ".local/share/flatpak/exports/share/applications",
    Path("/var/lib/flatpak/exports/share/applications"),
]


def _clean_path(value: str) -> str:
    parts: List[str] = []
    for part in value.split(":"):
        part = part.strip()
        if part and part not in parts:
            parts.append(part)
    return ":".join(parts)


@functools.lru_cache(maxsize=1)
def user_path() -> str:
    """The PATH a normal terminal gets, including tools loaded by .bashrc."""
    base = os.environ.get("PATH", "")
    login = ""
    env = dict(os.environ)
    env.setdefault("TERM", "xterm")
    try:
        proc = subprocess.run(
            ["bash", "-lic", 'printf "%s" "$PATH"'],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=4, env=env,
        )
        login = proc.stdout.strip()
    except Exception:
        login = ""
    return _clean_path(f"{login}:{base}")


def resolve_command(name: str) -> Optional[str]:
    """Return the full path of an installed command, or None."""
    name = (name or "").strip()
    if not name:
        return None
    if "/" in name or name.startswith("~"):
        path = Path(name).expanduser()
        return str(path) if path.is_file() and os.access(path, os.X_OK) else None
    return shutil.which(name, path=user_path())


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


@functools.lru_cache(maxsize=128)
def find_desktop_app(name: str) -> Optional[Tuple[List[str], str]]:
    """Find an installed GUI app by its .desktop entry. Returns (argv, label)."""
    query = _norm(name)
    if not query:
        return None
    best_score = 0
    best: Optional[Tuple[List[str], str]] = None
    for folder in _DESKTOP_DIRS:
        if not folder.is_dir():
            continue
        for path in folder.glob("*.desktop"):
            try:
                lines = path.read_text(errors="ignore").splitlines()
            except OSError:
                continue
            in_entry = False
            values: Dict[str, str] = {}
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("["):
                    in_entry = stripped == "[Desktop Entry]"
                    continue
                if not in_entry or "=" not in stripped or stripped.startswith("#"):
                    continue
                key, _, value = stripped.partition("=")
                values[key.strip()] = value.strip()
            if values.get("Type", "Application") != "Application":
                continue
            if values.get("NoDisplay", "false").lower() == "true":
                continue
            candidates = [_norm(values.get("Name", "")), _norm(path.stem)]
            score = 0
            for candidate in candidates:
                if not candidate:
                    continue
                if query == candidate:
                    score = max(score, 100)
                elif query in candidate or candidate in query:
                    score = max(score, 60)
                elif all(word in candidate.split() for word in query.split()):
                    score = max(score, 40)
            if score <= best_score:
                continue
            try:
                argv = shlex.split(values.get("Exec", ""))
            except ValueError:
                continue
            argv = [part for part in argv if not (part.startswith("%") and len(part) == 2)]
            while argv and "=" in argv[0] and not argv[0].startswith("/"):
                argv.pop(0)
            if not argv:
                continue
            binary = resolve_command(argv[0]) if not argv[0].startswith("/") else argv[0]
            if not binary or not Path(binary).exists():
                continue
            best_score = score
            best = ([binary] + argv[1:], values.get("Name") or path.stem)
    return best


def capability_summary() -> str:
    """One compact line for the prompt: what this PC can actually use."""
    parts = ["screenshot=built-in action (always works)"]
    browsers = [n for n in ("firefox", "google-chrome", "chromium",
                            "chromium-browser", "brave-browser") if resolve_command(n)]
    if browsers:
        parts.append("browser=" + ",".join(browsers[:3]))
    terminals = [n for n in ("gnome-terminal", "kgx", "xfce4-terminal",
                             "konsole", "kitty", "alacritty", "xterm") if resolve_command(n)]
    if terminals:
        parts.append("terminal=" + terminals[0])
    recorders = [n for n in ("kooha", "obs", "simplescreenrecorder",
                             "green-recorder", "peek", "recordmydesktop") if resolve_command(n)]
    if recorders:
        parts.append("screen_recorder=" + ",".join(recorders[:2]))
    elif resolve_command("ffmpeg"):
        parts.append("screen_recorder=none installed; ffmpeg CLI is available")
    else:
        parts.append("screen_recorder=none installed")
    if resolve_command("xdg-open"):
        parts.append("open_files=xdg-open")
    groups = (
        ("editor", ("code", "gedit", "kate", "gnome-text-editor", "nano")),
        ("file_manager", ("nautilus", "dolphin", "thunar", "nemo")),
        ("archive", ("file-roller", "ark")),
    )
    for label, names in groups:
        found = [n for n in names if resolve_command(n)]
        if found:
            parts.append(f"{label}={found[0]}")
    return "; ".join(parts)
