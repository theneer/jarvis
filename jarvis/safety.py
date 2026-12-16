"""Safety gate: allow, ask first, or refuse an action before it runs.

The gate does not rely on the model to police itself. Risky shell commands,
send/delete shortcuts, typed line breaks, and secret-storing actions stop and
ask the user. Clearly destructive shell commands are refused outright.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable

_BUILTIN_DENY = [
    r"\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+(/|~|\$HOME|\*)(\s|$)",
    r"\bdd\s+.*\bof=/dev/",
    r"\bmkfs(\.\w+)?\b",
    r":\s*\(\s*\)\s*\{",
    r">\s*/dev/sd[a-z]",
]

_CONFIRM_SHELL = [
    r"\brm\b", r"\brmdir\b", r"\bunlink\b", r"\bshred\b", r"\btruncate\b",
    r"\bfind\b[^\n]*\s-delete\b",
    r"\b(curl|wget)\b[^\n]*\|\s*(sudo\s+)?(ba|z|k)?sh\b",
    r"\b(curl|wget)\b[^\n]*\|\s*python3?\b",
    r"\bsudo\b",
    r"\bchmod\s+-R\b", r"\bchown\s+-R\b",
    r"\b(apt|apt-get|dnf|pacman|yum)\s+(remove|purge|autoremove)\b",
    r"\bpip3?\s+uninstall\b", r"\bnpm\s+uninstall\b",
    r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f|push\s+--force|push\s+-f)\b",
    r"\b(systemctl|service)\s+(stop|disable|mask)\b",
    r"\bkill(all)?\b", r"\bpkill\b",
    r"\b(npm|yarn|pnpm)\s+publish\b",
    r"\bdocker\s+(rm|rmi|system\s+prune)\b",
    r"\b(mv)\b[^\n]*\s(/|~|\$HOME)(\s|$)",
]

_SECRET_WORDS = re.compile(
    r"pass(word|code|wd)?|passcode|otp|cvv|cvc|\bpin\b|card\s*(number|no)|"
    r"credit\s*card|debit\s*card|iban|aadhaar|aadhar|\bssn\b|social\s+security|"
    r"secret|recovery\s+phrase|seed\s+phrase|private\s+key|api[\s_-]*key|"
    r"access\s+token|bank\s+account|upi\s*(id|pin)?|\bpan\s*(number|no)\b",
    re.I,
)

_SENSITIVE_FIELD = re.compile(
    r"pass(word|code|wd)?|passcode|\bpin\b|otp|cvv|cvc|"
    r"card\s*(number|no)?|credit|debit|iban|aadhaar|aadhar|\bssn\b|"
    r"secret|recovery|seed|private\s+key|api[\s_-]*key|access\s+token|"
    r"bank\s+account|upi\s*(id|pin)?|\bpan\s*(number|no)\b",
    re.I,
)

_LINE_BREAKS = {"\n", "\r", "\x03", "\x0b", "\x0c", "\u2028", "\u2029"}
_SEND_COMBOS = (
    {"ctrl", "return"}, {"alt", "s"}, {"super", "return"},
)
_DELETE_COMBOS = (
    {"ctrl", "delete"}, {"shift", "delete"}, {"alt", "delete"},
)


@dataclass(frozen=True)
class Verdict:
    action: str       # allow | confirm | deny
    reason: str = ""


def is_sensitive_field(field: Dict[str, Any]) -> bool:
    label = " ".join(str(field.get(k, "")) for k in ("label", "name", "placeholder", "id"))
    return bool(_SECRET_WORDS.search(label) or _SENSITIVE_FIELD.search(label))


class SafetyGate:
    def __init__(self, config: Dict[str, Any]):
        actions = (config or {}).get("actions", {}) or {}
        self.allow_shell = bool(actions.get("allow_shell", True))
        self.confirm_risky = bool(actions.get("confirm_risky", True))
        patterns = list(actions.get("deny_patterns", []) or []) + _BUILTIN_DENY
        self.deny = [re.compile(p, re.I) for p in patterns]
        self.confirm_shell = [re.compile(p, re.I) for p in _CONFIRM_SHELL]

    def _ask(self, reason: str) -> Verdict:
        return Verdict("confirm" if self.confirm_risky else "allow", reason)

    def check(self, action: Dict[str, Any]) -> Verdict:
        if not isinstance(action, dict):
            return Verdict("allow")
        kind = str(action.get("type", "")).lower()

        if kind in ("shell", "terminal"):
            cmd = str(action.get("cmd", "")).strip()
            if not self.allow_shell:
                return Verdict("deny", "shell actions are disabled in config")
            if any(p.search(cmd) for p in self.deny):
                return Verdict("deny", "this command looks destructive")
            if any(p.search(cmd) for p in self.confirm_shell):
                return self._ask("this command can delete or change the system")
            return Verdict("allow")

        if kind == "type":
            text = str(action.get("text", ""))
            if any(ch in _LINE_BREAKS for ch in text):
                # A line break can press Send or Submit in the middle of text.
                return self._ask("the text contains Enter and may send it")
            return Verdict("allow")

        if kind == "key":
            combo = str(action.get("keys") or action.get("key") or "").lower()
            parts = {p.strip() for p in combo.split("+") if p.strip()}
            if "enter" in parts:
                parts.discard("enter")
                parts.add("return")
            if any(c <= parts for c in _DELETE_COMBOS):
                return self._ask("this shortcut can delete something")
            if any(c <= parts for c in _SEND_COMBOS):
                return self._ask("this shortcut may send a message or email")
            return Verdict("allow")

        if kind == "remember":
            text = f"{action.get('key', '')} {action.get('text', '')}"
            if _SECRET_WORDS.search(text):
                return Verdict("deny", "I do not save passwords or secret numbers")
            return Verdict("allow")

        if kind == "open_url":
            url = str(action.get("url", "")).strip().lower()
            if not url.startswith(("http://", "https://")):
                return Verdict("deny", "only http and https links are allowed")
            return Verdict("allow")

        return Verdict("allow")


def iter_actions(actions: Iterable[Any]) -> Iterable[Dict[str, Any]]:
    for action in actions or []:
        if isinstance(action, dict):
            yield action
