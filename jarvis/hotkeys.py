"""Global hotkeys on X11 via pynput (no root, no xbindkeys)."""

from __future__ import annotations

from typing import Callable, Dict

from pynput import keyboard

ALIASES = {
    "ctrl_l": "ctrl", "ctrl_r": "ctrl", "alt_l": "alt", "alt_r": "alt",
    "alt_gr": "alt", "shift_l": "shift", "shift_r": "shift",
    "cmd": "super", "cmd_l": "super", "cmd_r": "super",
}


def _token(name: str) -> str:
    return name.strip().lower().strip("<>")


def _normalise(key) -> str | None:
    if isinstance(key, keyboard.KeyCode):
        if key.char:
            return key.char.lower()
        if key.vk:
            return f"vk{key.vk}"
        return None
    name = getattr(key, "name", "")
    return ALIASES.get(name, name)


def parse_combo(combo: str) -> frozenset[str]:
    return frozenset(_token(part) for part in str(combo).split("+") if _token(part))


class Hotkeys:
    def __init__(self, talk_combo: str, extra: Dict[str, Callable[[], None]],
                 on_talk_press: Callable[[], None],
                 on_talk_release: Callable[[], None]):
        self.talk = parse_combo(talk_combo)
        self.extra = {parse_combo(k): v for k, v in (extra or {}).items()}
        self.on_talk_press = on_talk_press
        self.on_talk_release = on_talk_release
        self.pressed: set[str] = set()
        self._talk_active = False
        self._fired: set[frozenset[str]] = set()
        self._listener: keyboard.Listener | None = None

    def _satisfied(self, combo: frozenset[str]) -> bool:
        return combo.issubset(self.pressed)

    def _on_press(self, key):
        name = _normalise(key)
        if name is None:
            return
        self.pressed.add(name)
        if not self._talk_active and self._satisfied(self.talk):
            self._talk_active = True
            self.on_talk_press()
        for combo, callback in self.extra.items():
            if combo in self._fired:
                continue
            if self._satisfied(combo):
                self._fired.add(combo)
                try:
                    callback()
                except Exception as exc:  # noqa: BLE001
                    print(f"jarvis: hotkey handler failed: {exc}")

    def _on_release(self, key):
        name = _normalise(key)
        if name is None:
            return
        self.pressed.discard(name)
        if self._talk_active and not self._satisfied(self.talk):
            self._talk_active = False
            self.on_talk_release()
        for combo in list(self._fired):
            if not self._satisfied(combo):
                self._fired.discard(combo)

    def start(self):
        self._listener = keyboard.Listener(on_press=self._on_press,
                                           on_release=self._on_release)
        self._listener.daemon = True
        self._listener.start()
        return self._listener

    def stop(self):
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
