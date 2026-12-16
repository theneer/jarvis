"""OmniRoute client: one OpenAI-compatible endpoint, several models behind it."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from .config import api_key


def _parse_json(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    raw = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)\s*```", raw, re.S)
    if fence:
        raw = fence.group(1).strip()
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    start, end = raw.find("{"), raw.rfind("}")
    if 0 <= start < end:
        try:
            obj = json.loads(raw[start:end + 1])
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None
    return None


class Brain:
    def __init__(self, config: Dict[str, Any]):
        self.cfg = config["gateway"]
        self.key = api_key(config)
        self.base = self.cfg["base_url"].rstrip("/")
        self._down_until: Dict[str, float] = {}
        self._cooldown_s = 180.0   # skip a route that just timed out
        self.last_error: Optional[str] = None
        self.last_model: Optional[str] = None
        self.last_latency_ms: Optional[int] = None

    @property
    def available(self) -> bool:
        return bool(self.key and self.base)

    def health(self) -> Dict[str, Any]:
        try:
            req = urllib.request.Request(self.base.replace("/v1", "") + "/healthz")
            with urllib.request.urlopen(req, timeout=5) as resp:
                return {"reachable": resp.status == 200, "url": self.base}
        except Exception as exc:  # noqa: BLE001
            return {"reachable": False, "url": self.base, "error": str(exc)[:150]}

    def models(self) -> List[str]:
        req = urllib.request.Request(self.base + "/models",
                                     headers={"Authorization": f"Bearer {self.key}"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
        return [m["id"] for m in data.get("data", [])]

    # ------------------------------------------------------------------ request
    def _post(self, model: str, messages: List[Dict[str, Any]], timeout: float) -> Dict[str, Any]:
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": int(self.cfg.get("max_tokens", 600)),
            "temperature": float(self.cfg.get("temperature", 0.2)),
            "stream": False,
        }
        req = urllib.request.Request(
            self.base + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.key}",
                "Accept": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    @staticmethod
    def _valid(reply: Dict[str, Any]) -> bool:
        """A usable turn says something or does something; blank replies are failures."""
        content = ((reply.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        parsed = _parse_json(content)
        if not parsed:
            return False
        return bool(str(parsed.get("say") or "").strip() or parsed.get("actions"))

    def think(self, system: str, user: str, image_b64: Optional[str]) -> Dict[str, Any]:
        """Walk the model chain; return a normalised decision or an error dict."""
        if not self.available:
            return {"error": "No OmniRoute key. Put it in ~/.config/jarvis/env."}

        text_part = {"type": "text", "text": user}
        content: Any = text_part
        if image_b64:
            content = [text_part, {
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + image_b64},
            }]
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ]

        chain = [m for m in dict.fromkeys(self.cfg.get("models") or []) if m]
        attempt_timeout = float(self.cfg.get("attempt_timeout_s", 15))
        # One attempt per model inside a single overall budget. The old
        # two-passes-per-model walk could hold the assistant deaf for 200 s.
        deadline = time.time() + float(self.cfg.get("timeout_s", 45))
        errors: List[str] = []
        started = time.time()
        now = time.time()
        healthy = [m for m in chain if self._down_until.get(m, 0.0) <= now]
        cooling = [m for m in chain if m not in healthy]
        for model in healthy + cooling:
            remaining = deadline - time.time()
            if remaining < 3:
                break
            try:
                reply = self._post(model, messages, min(attempt_timeout, remaining))
                if not self._valid(reply):
                    # Say why in the log: "ValueError" alone hid truncation and
                    # empty `say` replies that only happen on some screenshots.
                    choice = (reply.get("choices") or [{}])[0]
                    raw = ((choice.get("message") or {}).get("content") or "")
                    reason = choice.get("finish_reason")
                    print(f"jarvis: {model} unusable reply (finish={reason}, "
                          f"{len(raw)} chars): {raw[:80]!r}…{raw[-60:]!r}", flush=True)
                    raise ValueError(f"unusable reply (finish={reason})")
                content_text = (((reply.get("choices") or [{}])[0].get("message") or {})
                                .get("content")) or ""
                parsed = _parse_json(content_text) or {}
                self.last_model = reply.get("model") or model
                self.last_latency_ms = int((time.time() - started) * 1000)
                self.last_error = None
                self._down_until.pop(model, None)
                return {
                    "say": str(parsed.get("say") or "").strip(),
                    "point": parsed.get("point"),
                    "actions": parsed.get("actions") if isinstance(parsed.get("actions"), list) else [],
                    "because": str(parsed.get("because") or "").strip(),
                    "more": bool(parsed.get("more")),
                    "done": parsed.get("done"),
                    "model": self.last_model,
                    "latency_ms": self.last_latency_ms,
                }
            except urllib.error.HTTPError as exc:
                errors.append(f"{model}: HTTP {exc.code}")
                if exc.code in (401, 403):
                    self.last_error = f"{model}: HTTP {exc.code} (bad key)"
                    return {"error": self.last_error}
            except Exception as exc:  # noqa: BLE001 - try the next route
                errors.append(f"{model}: {type(exc).__name__}")
                if not isinstance(exc, urllib.error.HTTPError):
                    # A timeout or dead socket costs a full attempt; move the
                    # route to the end for a while so the next turn stays fast.
                    self._down_until[model] = time.time() + self._cooldown_s
            time.sleep(0.2)

        self.last_error = "; ".join(errors[-4:]) or "no model answered"
        return {"error": self.last_error}
