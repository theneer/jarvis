"""What Jarvis remembers about you, kept across restarts.

Facts are short ``key -> sentence`` pairs written to
``~/.config/jarvis/memory.json``. The store is deliberately small: only the
facts that are relevant to what was just said are rendered into the prompt, so
remembering something costs a few dozen tokens per turn instead of a growing
transcript.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

MAX_TEXT = 200

# "remember my office wifi is ...", "note that I use zsh", "yaad rakhna ..."
_REMEMBER = re.compile(
    r"^\W*(?:please\s+)?(?:remember|note|keep\s+in\s+mind|don'?t\s+forget|"
    r"yaad\s+rakh(?:o|na|iye)?|yad\s+rakh(?:o|na)?)\b[\s,:;-]*(.+)$",
    re.I,
)
# "forget my old address", "forget about that", "forget it". Only "forget" is
# taken literally: "delete this file" is a screen command, not a memory edit.
_FORGET = re.compile(
    r"^\W*(?:please\s+)?forget\b(?:\s+(?:that|this|the\s+fact|about))?[\s,:;-]*(.*)$",
    re.I,
)
_STOP = {"my", "the", "a", "an", "i", "im", "that", "this", "to", "is", "are",
         "it", "of", "in", "on", "for", "and", "me", "please", "just"}


# Function words would make every fact "relevant" to every sentence.
_NOISE = {"the", "and", "for", "with", "that", "this", "from", "have", "has",
          "you", "your", "can", "could", "would", "should", "will", "just",
          "about", "into", "not", "but", "all", "any", "how", "what", "when",
          "where", "who", "why", "does", "did", "been", "being", "they", "them",
          "then", "than", "there", "here", "also", "very", "more", "some", "only"}


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{3,}", (text or "").lower())
            if w not in _NOISE}


class Memory:
    def __init__(self, path: Path, max_facts: int = 40, enabled: bool = True):
        self.path = Path(path)
        self.max_facts = max(1, int(max_facts))
        self.enabled = bool(enabled)
        self.data: Dict[str, Dict[str, Any]] = {}
        self._mtime = 0.0
        self.load()

    # ----------------------------------------------------------------- loading
    def load(self) -> None:
        try:
            self._mtime = self.path.stat().st_mtime
            raw = json.loads(self.path.read_text())
        except Exception:  # no file yet, or someone broke it by hand
            return
        facts = raw.get("facts") if isinstance(raw, dict) else None
        if isinstance(facts, dict):
            self.data = {str(k): dict(v) for k, v in facts.items()
                         if isinstance(v, dict) and str(v.get("text") or "").strip()}

    def reload_if_changed(self) -> None:
        """The user may edit the file while the daemon runs; pick that up."""
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return
        if mtime != self._mtime:
            self.load()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"facts": self.data}, indent=2, sort_keys=True) + "\n")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass
        try:
            self._mtime = self.path.stat().st_mtime
        except OSError:
            self._mtime = 0.0

    # ------------------------------------------------------------------- writes
    @staticmethod
    def slug(text: str) -> str:
        words = [w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
                 if w not in _STOP][:2]
        return "_".join(words) or "fact"

    def remember(self, key: str, text: str) -> str:
        if not self.enabled:
            return ""
        text = " ".join(str(text or "").split())[:MAX_TEXT]
        if not text:
            return ""
        key = re.sub(r"[^a-z0-9_]+", "_", str(key or "").strip().lower()).strip("_")[:48]
        key = key or self.slug(text)
        # Re-stating the same thing under a new key moves it instead of growing
        # the store: identical text, or a key that contains the other one
        # ("editor" vs "favourite_editor") is the same fact said differently.
        for existing, fact in list(self.data.items()):
            if existing == key:
                continue
            same_text = str(fact.get("text", "")).lower() == text.lower()
            same_key = (min(len(existing), len(key)) >= 4
                        and (existing in key or key in existing))
            if same_text or same_key:
                del self.data[existing]
        previous = self.data.get(key, {})
        self.data[key] = {"text": text, "uses": int(previous.get("uses", 0)),
                          "at": time.time()}
        self._prune()
        self.save()
        return key

    def forget(self, key: str) -> List[str]:
        """Drop a key, or every fact whose key/text contains the words given."""
        needle = str(key or "").strip().lower()
        if not needle:
            return []
        removed = [k for k, fact in self.data.items()
                   if needle in k.lower() or needle in str(fact.get("text", "")).lower()]
        for k in removed:
            del self.data[k]
        if removed:
            self.save()
        return removed

    def clear(self) -> None:
        self.data = {}
        self.save()

    def _prune(self) -> None:
        if len(self.data) <= self.max_facts:
            return
        keep = sorted(self.data.items(),
                      key=lambda kv: (int(kv[1].get("uses", 0)), float(kv[1].get("at", 0))),
                      reverse=True)[: self.max_facts]
        self.data = dict(keep)

    # ------------------------------------------------------------------- reads
    def recall(self, query: str = "", limit_items: int = 6,
               limit_chars: int = 320) -> List[str]:
        """Facts relevant to ``query``, cheapest-first; [] when nothing fits."""
        if not self.data or not self.enabled:
            return []
        now = time.time()
        wanted = _words(query)
        scored = []
        for key, fact in self.data.items():
            text = str(fact.get("text", ""))
            overlap = len(wanted & _words(f"{key} {text}"))
            score = 3.0 * overlap
            score += min(1.5, int(fact.get("uses", 0)) * 0.15)
            score += 0.5 / (1 + (now - float(fact.get("at", now))) / 604800.0)
            scored.append((score, overlap, text))
        matched = [row for row in scored if row[1] > 0]
        if matched:
            # Only what the sentence was about: no unrelated facts, no bloat.
            pool = sorted(matched, key=lambda row: -row[0])
        elif len(scored) <= 5:
            # A tiny memory is cheap enough to carry; a grown one stays quiet
            # until a fact is actually relevant.
            pool = sorted(scored, key=lambda row: -row[0])[:2]
        else:
            pool = []
        out: List[str] = []
        used = 0
        for _score, _overlap, text in pool[:limit_items]:
            if used + len(text) + 2 > limit_chars:
                break
            out.append(text)
            used += len(text) + 2
        return out

    def render(self, query: str = "", limit_items: int = 6,
               limit_chars: int = 320) -> str:
        return "; ".join(self.recall(query, limit_items, limit_chars))

    def items(self) -> List[tuple]:
        rows = sorted(self.data.items(),
                      key=lambda kv: -float(kv[1].get("at", 0)))
        return [(k, str(v.get("text", "")), int(v.get("uses", 0))) for k, v in rows]

    # ------------------------------------------------------- automatic capture
    def from_utterance(self, text: str) -> Optional[str]:
        """Store an explicit "remember ..." said in passing. Returns the key."""
        match = _REMEMBER.match((text or "").strip())
        if not match:
            return None
        sentence = match.group(1).strip(" .!?")
        if len(sentence) < 3:
            return None
        # Empty key: derive a short slug from the sentence itself.
        return self.remember("", sentence)

    def forget_from_utterance(self, text: str) -> List[str]:
        match = _FORGET.match((text or "").strip())
        if not match:
            return []
        needle = match.group(1).strip(" .!?")
        if not needle:
            keys = list(self.data)
            self.clear()
            return keys or ["*"]
        return self.forget(needle)
