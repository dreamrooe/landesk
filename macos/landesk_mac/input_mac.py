"""macOS input injection using Quartz CGEvent."""
from __future__ import annotations

import threading
import time
from typing import Iterable, Optional

from . import macapi


def _quartz():
    try:
        import Quartz
        return Quartz
    except Exception:
        return None


_KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26,
    "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35,
    "enter": 36, "return": 36, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42,
    ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "tab": 48, "space": 49, "grave": 50,
    "backspace": 51, "esc": 53, "escape": 53,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98,
    "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
    "home": 115, "pageup": 116, "delete": 117, "end": 119, "pagedown": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "ctrl": 59, "lctrl": 59, "rctrl": 62, "alt": 58, "lalt": 58, "ralt": 61,
    "shift": 56, "lshift": 56, "rshift": 60, "win": 55, "lwin": 55, "rwin": 54,
    "caps": 57, "plus": 24, "equals": 24, "minus": 27, "printscreen": 105,
    "insert": 114, "pause": 113, "numlock": 71, "scrolllock": 107, "apps": 110,
}


class InputInjector:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rect = macapi.get_virtual_screen_rect()
        self._pressed_buttons: set[str] = set()
        self._pressed_keys: set[str] = set()
        self._last_pos: Optional[tuple[float, float]] = None

    def set_monitor_rect(self, rect) -> None:
        try:
            x, y, w, h = rect
            if w > 0 and h > 0:
                self._rect = (int(x), int(y), int(w), int(h))
        except Exception:
            pass

    def _point(self, nx: float, ny: float) -> tuple[float, float]:
        x, y, w, h = self._rect
        nx = max(0.0, min(1.0, float(nx)))
        ny = max(0.0, min(1.0, float(ny)))
        return (x + nx * w, y + ny * h)

    def move(self, nx: float, ny: float) -> None:
        Q = _quartz()
        if Q is None:
            return
        point = self._point(nx, ny)
        self._last_pos = point
        with self._lock:
            if self._pressed_buttons:
                for name in self._pressed_buttons:
                    self._post_mouse(Q, "move", name, point, down=True)
            else:
                event = Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, point, Q.kCGMouseButtonLeft)
                Q.CGEventPost(Q.kCGHIDEventTap, event)

    def move_relative(self, dx: float, dy: float) -> None:
        if self._last_pos is None:
            x, y = macapi.get_cursor_pos()
            self._last_pos = (float(x), float(y))
        x, y, w, h = self._rect
        self._last_pos = (
            max(float(x), min(float(x + w - 1), self._last_pos[0] + float(dx))),
            max(float(y), min(float(y + h - 1), self._last_pos[1] + float(dy))),
        )
        Q = _quartz()
        if Q is None:
            return
        event = Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, self._last_pos, Q.kCGMouseButtonLeft)
        Q.CGEventPost(Q.kCGHIDEventTap, event)

    def _post_mouse(self, Q, action: str, button: str, point: tuple[float, float], down: bool = False) -> None:
        name = str(button or "left").lower()
        if name == "right":
            button_code = Q.kCGMouseButtonRight
            down_type, up_type = Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp
            drag_type = Q.kCGEventRightMouseDragged
        elif name in ("middle", "center"):
            button_code = Q.kCGMouseButtonCenter
            down_type, up_type = Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp
            drag_type = Q.kCGEventOtherMouseDragged
        else:
            name = "left"
            button_code = Q.kCGMouseButtonLeft
            down_type, up_type = Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp
            drag_type = Q.kCGEventLeftMouseDragged
        if action == "down" or down:
            event_type = drag_type if action == "move" else down_type
        else:
            event_type = up_type
        event = Q.CGEventCreateMouseEvent(None, event_type, point, button_code)
        Q.CGEventPost(Q.kCGHIDEventTap, event)

    def button(self, action: str, button: str, nx: float, ny: float) -> None:
        Q = _quartz()
        if Q is None:
            return
        point = self._point(nx, ny)
        self._last_pos = point
        with self._lock:
            self._post_mouse(Q, action, button, point)
            if action == "down":
                self._pressed_buttons.add(str(button or "left").lower())
            elif action == "up":
                self._pressed_buttons.discard(str(button or "left").lower())

    def wheel(self, delta: int) -> None:
        Q = _quartz()
        if Q is None:
            return
        try:
            lines = int(round(float(delta) / 120.0))
            event = Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 1, -lines)
            Q.CGEventPost(Q.kCGHIDEventTap, event)
        except Exception:
            pass

    def key(self, action: str, key: Optional[str]) -> None:
        Q = _quartz()
        if Q is None or not key:
            return
        name = str(key).strip().lower()
        code = _KEYCODES.get(name)
        if code is None and len(name) == 1:
            self.text(name)
            return
        if code is None:
            return
        with self._lock:
            if action in ("down", "tap"):
                self._post_key(Q, code, True, name)
                self._pressed_keys.add(name)
            if action in ("up", "tap"):
                self._post_key(Q, code, False, name)
                self._pressed_keys.discard(name)

    def _post_key(self, Q, code: int, down: bool, name: str = "") -> None:
        event = Q.CGEventCreateKeyboardEvent(None, int(code), bool(down))
        if event is None:
            return
        Q.CGEventPost(Q.kCGHIDEventTap, event)

    def combo(self, keys: Iterable[str]) -> None:
        Q = _quartz()
        if Q is None:
            return
        names = [str(item).strip().lower() for item in keys if str(item).strip()]
        codes = []
        for name in names:
            code = _KEYCODES.get(name)
            if code is not None:
                codes.append((name, code))
        if not codes:
            return
        with self._lock:
            for _name, code in codes:
                self._post_key(Q, code, True)
            time.sleep(0.025)
            for _name, code in reversed(codes):
                self._post_key(Q, code, False)

    def text(self, text: str) -> None:
        if not text:
            return
        Q = _quartz()
        if Q is None:
            return
        try:
            event = Q.CGEventCreateKeyboardEvent(None, 0, True)
            if event is not None:
                Q.CGEventKeyboardSetUnicodeString(event, len(text), text)
                Q.CGEventPost(Q.kCGHIDEventTap, event)
                up = Q.CGEventCreateKeyboardEvent(None, 0, False)
                Q.CGEventPost(Q.kCGHIDEventTap, up)
                return
        except Exception:
            pass
        # Fallback: paste through the local clipboard, then restore it.
        try:
            old = macapi.get_clipboard_text()
            macapi.set_clipboard_text(text)
            time.sleep(0.05)
            self.combo(["win", "v"])
            def restore():
                time.sleep(0.25)
                if old:
                    macapi.set_clipboard_text(old)
            threading.Thread(target=restore, daemon=True).start()
        except Exception:
            pass

    def release_all(self) -> None:
        Q = _quartz()
        with self._lock:
            if Q is not None:
                for name in list(self._pressed_buttons):
                    try:
                        self._post_mouse(Q, "up", name, self._last_pos or (0, 0))
                    except Exception:
                        pass
                for name in list(self._pressed_keys):
                    code = _KEYCODES.get(name)
                    if code is not None:
                        try:
                            self._post_key(Q, code, False)
                        except Exception:
                            pass
            self._pressed_buttons.clear()
            self._pressed_keys.clear()
