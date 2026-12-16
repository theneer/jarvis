"""Speech cleanup, stop phrases, and energy helpers shared by the voice loop."""

from __future__ import annotations

import math
import re
import unicodedata

# Non-speech tags that speech-to-text can emit for noise.
_NOISE_TAG = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]+")
_HAS_WORD = re.compile(r"[^\W_]", re.UNICODE)

_STOP_PHRASES = {
    "stop", "stop it", "stop now", "stop that", "stop stop",
    "cancel", "cancel it", "cancel that", "never mind", "nevermind",
    "abort", "halt", "freeze", "quiet", "shut up", "enough",
    # Hindi / Hinglish
    "ruko", "ruk jao", "band karo", "band kardo", "chup", "bas",
    "rehne do", "mat karo", "cancel karo",
}


def clean_transcript(text: str | None) -> str:
    """Return only spoken words; drop noise tags and empty results."""
    text = text or ""
    cleaned = _NOISE_TAG.sub(" ", text)
    if not _HAS_WORD.search(cleaned):
        return ""
    return " ".join(cleaned.split())


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", (text or "").replace("’", "'").lower())
    chars = []
    for ch in text:
        if unicodedata.category(ch) == "Mn":
            continue
        if unicodedata.category(ch).startswith("P") and ch not in "'-":
            chars.append(" ")
        else:
            chars.append(ch)
    return " ".join("".join(chars).split())


def _strip_polite(text: str) -> str:
    words = _plain(text).split()
    lead = {"hey", "hi", "ok", "okay", "please", "jarvis"}
    tail = {"please", "jarvis"}
    while words and words[0] in lead:
        words.pop(0)
    while words and words[-1] in tail:
        words.pop()
    return " ".join(words)


def is_stop(text: str | None) -> bool:
    """True when the whole utterance is a stop phrase, not a task.

    "stop the timer" is a task and stays false.
    """
    cleaned = _strip_polite(clean_transcript(text))
    if not cleaned:
        return False
    if cleaned in _STOP_PHRASES:
        return True
    parts = cleaned.split()
    return len(parts) in (2, 3) and len(set(parts)) == 1 and parts[0] in _STOP_PHRASES


def rms_db(rms: float) -> float:
    """Linear RMS (0..1) to dBFS, with a quiet floor."""
    if rms <= 1e-6:
        return -120.0
    return 20.0 * math.log10(rms)
