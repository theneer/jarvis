"""Delegate explicit requests to the local Hermes agent.

Jarvis keeps its own vision/desktop loop. This module only handles requests the
user deliberately addresses to Hermes, so a normal "what is on my screen" turn
never pays the cost of starting a second agent.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Any, Dict, Tuple

from .tools import resolve_command

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

# "ask Hermes to ..." / "tell Hermes ..." / "have Hermes ..." / "get Hermes to ..."
_ASK = re.compile(
    r"\b(?:ask|tell|have|let|get)\s+hermes\b(?:\s+to)?\s*[:,]?\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_USE = re.compile(
    r"\buse\s+hermes\b(?:\s+(?:to|for))?\s*[:,]?\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_DELEGATE = re.compile(
    r"\bdelegate\s+(?:this|that|it)?\s*(?:to\s+)?hermes\s*[:,]?\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_HEY = re.compile(
    r"^\s*(?:hey|hi|okay|ok)\s+hermes\s*[:,]?\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_HERMES_COMMA = re.compile(r"^\s*hermes\s*[:,]\s*(.+)$", re.IGNORECASE | re.DOTALL)


def hermes_binary(cfg: Dict[str, Any]) -> str:
    """The configured Hermes executable, or an empty string if unavailable."""
    hcfg = cfg.get("hermes", {}) or {}
    if not hcfg.get("enabled", True):
        return ""
    return resolve_command(str(hcfg.get("binary") or "hermes")) or ""


def extract_request(text: str) -> str | None:
    """Return the part addressed to Hermes, or None for an ordinary turn.

    Deliberately requires an imperative phrase or a direct address. A question
    such as "is Hermes running?" must stay with Jarvis instead of starting a
    second agent.
    """
    said = (text or "").strip()
    if not said:
        return None
    for pattern in (_ASK, _USE, _DELEGATE, _HEY, _HERMES_COMMA):
        match = pattern.search(said)
        if not match:
            continue
        request = match.group(1).strip().strip('"“”')
        if request:
            return request
    return None


def ask_hermes(prompt: str, cfg: Dict[str, Any], voice: bool = True) -> Tuple[bool, str]:
    """Run Hermes one-shot and return ``(ok, text)``.

    ``hermes -z`` prints only the final response to stdout, which is exactly
    what the overlay and piper need. The process gets its own session so a
    timeout can take down any tool children it started.
    """
    prompt = (prompt or "").strip()
    if not prompt:
        return False, "What should I ask Hermes?"

    hcfg = cfg.get("hermes", {}) or {}
    if not hcfg.get("enabled", True):
        return False, "Hermes delegation is off in config."

    binary = hermes_binary(cfg)
    if not binary:
        return False, "Hermes is not installed or not on PATH."

    cwd = Path(str(hcfg.get("cwd") or "~")).expanduser()
    if not cwd.is_dir():
        return False, f"Hermes working directory is missing: {cwd}"

    timeout = max(5.0, float(hcfg.get("timeout_s", 120)))
    if voice:
        prompt += (
            "\n\n(This is being spoken through Jarvis's voice interface. "
            "Keep the final answer concise and plain; no markdown or code fences "
            "unless the request explicitly needs code.)"
        )

    cmd = [binary, "-z", prompt]
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        return False, f"Could not start Hermes: {exc}"

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.communicate()
        return False, f"Hermes took longer than {int(timeout)} seconds."

    answer = _ANSI.sub("", stdout or "").strip()
    if answer:
        return True, answer

    error = _ANSI.sub("", stderr or "").strip()
    if proc.returncode != 0:
        return False, f"Hermes failed: {error[-240:] or 'no output'}"
    return False, "Hermes returned an empty answer."
