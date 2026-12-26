"""Gamepad injection for the Windows host.

Uses a ViGEmBus virtual Xbox 360 controller when the driver and bundled
ViGEmClient.dll are available, and falls back to keyboard/mouse mapping so
gamepad input still works on machines without ViGEmBus.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from ctypes import wintypes
from typing import Optional

from .input_win import InputInjector

VIGEM_ERROR_NONE = 0x20000000

_XUSB_BUTTONS = {
    "up": 0x0001,
    "down": 0x0002,
    "left": 0x0004,
    "right": 0x0008,
    "start": 0x0010,
    "back": 0x0020,
    "ls": 0x0040,
    "rs": 0x0080,
    "lb": 0x0100,
    "rb": 0x0200,
    "guide": 0x0400,
    "a": 0x1000,
    "b": 0x2000,
    "x": 0x4000,
    "y": 0x8000,
}


class XUSB_REPORT(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


def _clamp(value: object, low: float = -1.0, high: float = 1.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number:
        return 0.0
    return max(low, min(high, number))


def _dll_path() -> Optional[str]:
    candidates = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.append(os.path.join(base, "landesk_core", "vigem", "ViGEmClient.dll"))
    here = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(here, "vigem", "ViGEmClient.dll"))
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


class _KeyboardMouseFallback:
    """Maps gamepad input to keyboard/mouse when no virtual bus is available."""

    _BUTTON_KEYS = {
        "a": "space",
        "b": "esc",
        "x": "r",
        "y": "e",
        "lb": "q",
        "rb": "f",
        "start": "enter",
        "back": "tab",
        "ls": "lshift",
        "rs": "lctrl",
        "guide": "win",
        "up": "up",
        "down": "down",
        "left": "left",
        "right": "right",
    }

    def __init__(self) -> None:
        self._injector = InputInjector()
        self._pressed: set[str] = set()

    def update(self, buttons: dict, axes: dict) -> None:
        wanted: set[str] = set()
        for name, key in self._BUTTON_KEYS.items():
            if buttons.get(name):
                wanted.add(key)
        lx = _clamp(axes.get("lx"))
        ly = _clamp(axes.get("ly"))
        if ly > 0.35:
            wanted.add("w")
        elif ly < -0.35:
            wanted.add("s")
        if lx < -0.35:
            wanted.add("a")
        elif lx > 0.35:
            wanted.add("d")
        for key in list(wanted - self._pressed):
            self._injector.key("down", key)
        for key in list(self._pressed - wanted):
            self._injector.key("up", key)
        self._pressed = wanted
        rx = _clamp(axes.get("rx"))
        ry = _clamp(axes.get("ry"))
        if abs(rx) > 0.08 or abs(ry) > 0.08:
            self._injector.move_relative(rx * 14.0, -ry * 14.0)

    def release_all(self) -> None:
        for key in list(self._pressed):
            self._injector.key("up", key)
        self._pressed.clear()
        self._injector.release_all()


class GamepadInjector:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._dll = None
        self._bus = None
        self._target = None
        self._connected = False
        self._fallback: Optional[_KeyboardMouseFallback] = None
        self._init_vigem()
        if not self._connected:
            self._fallback = _KeyboardMouseFallback()

    @property
    def available(self) -> bool:
        return True

    @property
    def backend(self) -> str:
        return "vigem" if self._connected else "keyboard"

    def _init_vigem(self) -> None:
        path = _dll_path()
        if not path:
            return
        try:
            dll = ctypes.CDLL(path)
            dll.vigem_alloc.argtypes = []
            dll.vigem_alloc.restype = ctypes.c_void_p
            dll.vigem_free.argtypes = [ctypes.c_void_p]
            dll.vigem_free.restype = None
            dll.vigem_connect.argtypes = [ctypes.c_void_p]
            dll.vigem_connect.restype = ctypes.c_uint
            dll.vigem_disconnect.argtypes = [ctypes.c_void_p]
            dll.vigem_disconnect.restype = None
            dll.vigem_target_x360_alloc.argtypes = []
            dll.vigem_target_x360_alloc.restype = ctypes.c_void_p
            dll.vigem_target_free.argtypes = [ctypes.c_void_p]
            dll.vigem_target_free.restype = None
            dll.vigem_target_add.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            dll.vigem_target_add.restype = ctypes.c_uint
            dll.vigem_target_remove.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            dll.vigem_target_remove.restype = ctypes.c_uint
            dll.vigem_target_x360_update.argtypes = [ctypes.c_void_p, ctypes.c_void_p, XUSB_REPORT]
            dll.vigem_target_x360_update.restype = ctypes.c_uint
            dll.vigem_target_is_attached.argtypes = [ctypes.c_void_p]
            dll.vigem_target_is_attached.restype = wintypes.BOOL
            bus = dll.vigem_alloc()
            if not bus:
                return
            if dll.vigem_connect(bus) != VIGEM_ERROR_NONE:
                dll.vigem_free(bus)
                return
            target = dll.vigem_target_x360_alloc()
            if not target:
                dll.vigem_disconnect(bus)
                dll.vigem_free(bus)
                return
            if dll.vigem_target_add(bus, target) != VIGEM_ERROR_NONE or not dll.vigem_target_is_attached(target):
                dll.vigem_target_free(target)
                dll.vigem_disconnect(bus)
                dll.vigem_free(bus)
                return
            self._dll = dll
            self._bus = bus
            self._target = target
            self._connected = True
        except Exception:
            self._connected = False
            self._dll = None
            self._bus = None
            self._target = None

    def _update_vigem(self, buttons: dict, axes: dict) -> None:
        report = XUSB_REPORT()
        mask = 0
        for name, bit in _XUSB_BUTTONS.items():
            if buttons.get(name):
                mask |= bit
        report.wButtons = mask
        report.bLeftTrigger = int(round(_clamp(axes.get("lt"), 0.0, 1.0) * 255.0))
        report.bRightTrigger = int(round(_clamp(axes.get("rt"), 0.0, 1.0) * 255.0))
        report.sThumbLX = int(round(_clamp(axes.get("lx")) * 32767.0))
        report.sThumbLY = int(round(_clamp(axes.get("ly")) * 32767.0))
        report.sThumbRX = int(round(_clamp(axes.get("rx")) * 32767.0))
        report.sThumbRY = int(round(_clamp(axes.get("ry")) * 32767.0))
        try:
            self._dll.vigem_target_x360_update(self._bus, self._target, report)
        except Exception:
            pass

    def update(self, buttons: object, axes: object) -> None:
        button_map = buttons if isinstance(buttons, dict) else {}
        axis_map = axes if isinstance(axes, dict) else {}
        with self._lock:
            if self._connected:
                self._update_vigem(button_map, axis_map)
            elif self._fallback is not None:
                self._fallback.update(button_map, axis_map)

    def release_all(self) -> None:
        with self._lock:
            if self._connected:
                self._update_vigem({}, {})
            elif self._fallback is not None:
                self._fallback.release_all()

    def close(self) -> None:
        with self._lock:
            if self._fallback is not None:
                self._fallback.release_all()
                self._fallback = None
            if self._connected and self._dll is not None:
                try:
                    self._dll.vigem_target_remove(self._bus, self._target)
                except Exception:
                    pass
                try:
                    self._dll.vigem_target_free(self._target)
                except Exception:
                    pass
                try:
                    self._dll.vigem_disconnect(self._bus)
                except Exception:
                    pass
                try:
                    self._dll.vigem_free(self._bus)
                except Exception:
                    pass
            self._connected = False
            self._dll = None
            self._bus = None
            self._target = None
