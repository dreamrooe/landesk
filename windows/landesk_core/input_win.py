"""Mouse and keyboard injection through Win32 SendInput."""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Iterable, Optional

from .protocol import EXTENDED_KEYS, KEYS, clamp01, normalize_key
from .winapi import get_virtual_screen_rect

user32 = ctypes.WinDLL("user32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

_BUTTON_FLAGS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


def _mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    item = INPUT()
    item.type = INPUT_MOUSE
    item.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
    return item


def _key_input(vk: int, scan: int, flags: int) -> INPUT:
    item = INPUT()
    item.type = INPUT_KEYBOARD
    item.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return item


class InputInjector:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._pressed_keys: set[str] = set()
        self._pressed_buttons: set[str] = set()
        self._monitor_rect: Optional[tuple[int, int, int, int]] = None

    def set_monitor_rect(self, rect: Optional[tuple[int, int, int, int]]) -> None:
        with self._lock:
            self._monitor_rect = rect

    def _send(self, items: list[INPUT]) -> bool:
        if not items:
            return True
        array = (INPUT * len(items))(*items)
        sent = user32.SendInput(len(items), array, ctypes.sizeof(INPUT))
        return sent == len(items)

    def _absolute_coords(self, nx: float, ny: float) -> tuple[int, int]:
        vx, vy, vw, vh = get_virtual_screen_rect()
        rx, ry, rw, rh = self._monitor_rect or (vx, vy, vw, vh)
        x = rx + clamp01(nx) * max(1, rw - 1)
        y = ry + clamp01(ny) * max(1, rh - 1)
        ax = int(round((x - vx) * 65535.0 / max(1, vw - 1)))
        ay = int(round((y - vy) * 65535.0 / max(1, vh - 1)))
        return max(0, min(65535, ax)), max(0, min(65535, ay))

    def move(self, nx: float, ny: float) -> bool:
        ax, ay = self._absolute_coords(nx, ny)
        with self._lock:
            return self._send([_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, ax, ay)])

    def move_relative(self, dx: float, dy: float) -> bool:
        try:
            rx = int(round(float(dx)))
            ry = int(round(float(dy)))
        except (TypeError, ValueError):
            return False
        rx = max(-20000, min(20000, rx))
        ry = max(-20000, min(20000, ry))
        if rx == 0 and ry == 0:
            return True
        with self._lock:
            return self._send([_mouse_input(MOUSEEVENTF_MOVE, rx, ry)])

    def button(self, action: str, button: str = "left", nx: Optional[float] = None, ny: Optional[float] = None) -> bool:
        button = button if button in _BUTTON_FLAGS else "left"
        down_flag, up_flag = _BUTTON_FLAGS[button]
        action = action.lower()
        with self._lock:
            if nx is not None and ny is not None:
                ax, ay = self._absolute_coords(nx, ny)
                self._send([_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, ax, ay)])
            if action == "down":
                if button in self._pressed_buttons:
                    return True
                ok = self._send([_mouse_input(down_flag)])
                if ok:
                    self._pressed_buttons.add(button)
                return ok
            if action == "up":
                if button not in self._pressed_buttons:
                    return True
                ok = self._send([_mouse_input(up_flag)])
                if ok:
                    self._pressed_buttons.discard(button)
                return ok
            if action in ("click", "tap"):
                self._pressed_buttons.discard(button)
                return self._send([_mouse_input(down_flag), _mouse_input(up_flag)])
        return False

    def wheel(self, delta: int) -> bool:
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return False
        delta = max(-1200, min(1200, delta))
        if delta == 0:
            return True
        with self._lock:
            return self._send([_mouse_input(MOUSEEVENTF_WHEEL, data=delta)])

    def _key_event(self, key: str, up: bool) -> Optional[INPUT]:
        vk = KEYS.get(key)
        if vk is None:
            return None
        scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
        flags = KEYEVENTF_KEYUP if up else 0
        if vk in EXTENDED_KEYS:
            flags |= KEYEVENTF_EXTENDEDKEY
        return _key_input(vk, scan, flags)

    def key(self, action: str, name: object) -> bool:
        key = normalize_key(name)
        if key is None:
            return False
        action = action.lower()
        with self._lock:
            if action == "down":
                item = self._key_event(key, False)
                if item is None:
                    return False
                self._pressed_keys.add(key)
                return self._send([item])
            if action == "up":
                item = self._key_event(key, True)
                if item is None:
                    return False
                self._pressed_keys.discard(key)
                return self._send([item])
            if action in ("tap", "click"):
                down = self._key_event(key, False)
                up = self._key_event(key, True)
                if down is None or up is None:
                    return False
                self._pressed_keys.discard(key)
                return self._send([down, up])
        return False

    def combo(self, keys: Iterable[object]) -> bool:
        normalized = []
        for name in keys:
            key = normalize_key(name)
            if key is None:
                return False
            normalized.append(key)
        if not normalized or len(normalized) > 6:
            return False
        items: list[INPUT] = []
        for key in normalized:
            item = self._key_event(key, False)
            if item is not None:
                items.append(item)
        for key in reversed(normalized):
            item = self._key_event(key, True)
            if item is not None:
                items.append(item)
        with self._lock:
            for key in normalized:
                self._pressed_keys.discard(key)
            return self._send(items)

    def text(self, value: object) -> bool:
        if not isinstance(value, str) or not value:
            return False
        value = value[:20000]
        items: list[INPUT] = []
        for ch in value:
            if ch == "\r":
                continue
            if ch == "\n":
                items.extend([self._key_event("enter", False), self._key_event("enter", True)])
                continue
            if ch == "\t":
                items.extend([self._key_event("tab", False), self._key_event("tab", True)])
                continue
            if ord(ch) < 32 or ord(ch) == 127:
                continue
            encoded = ch.encode("utf-16-le", errors="ignore")
            units = [int.from_bytes(encoded[offset:offset + 2], "little") for offset in range(0, len(encoded), 2)]
            if len(units) == 2:
                high, low = units
                items.append(_key_input(0, high, KEYEVENTF_UNICODE))
                items.append(_key_input(0, low, KEYEVENTF_UNICODE))
                items.append(_key_input(0, low, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
                items.append(_key_input(0, high, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
            else:
                for unit in units:
                    items.append(_key_input(0, unit, KEYEVENTF_UNICODE))
                    items.append(_key_input(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
            if len(items) >= 200:
                with self._lock:
                    self._send(items)
                items = []
        with self._lock:
            return self._send(items)

    def release_all(self) -> None:
        with self._lock:
            items: list[INPUT] = []
            for button in list(self._pressed_buttons):
                _, up_flag = _BUTTON_FLAGS[button]
                items.append(_mouse_input(up_flag))
            self._pressed_buttons.clear()
            for key in list(self._pressed_keys):
                item = self._key_event(key, True)
                if item is not None:
                    items.append(item)
            self._pressed_keys.clear()
            self._send(items)
