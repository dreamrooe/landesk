"""Read a local XInput gamepad on the Windows controller side."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Optional


class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", wintypes.WORD),
        ("bLeftTrigger", wintypes.BYTE),
        ("bRightTrigger", wintypes.BYTE),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", wintypes.DWORD),
        ("Gamepad", XINPUT_GAMEPAD),
    ]


_BUTTONS = {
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


def _axis(value: int) -> float:
    number = max(-1.0, min(1.0, value / 32767.0))
    if abs(number) < 0.08:
        return 0.0
    return round(number, 4)


def _trigger(value: int) -> float:
    number = max(0.0, min(1.0, value / 255.0))
    if number < 0.04:
        return 0.0
    return round(number, 4)


class XInputReader:
    def __init__(self) -> None:
        self._dll = None
        for name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
            try:
                dll = ctypes.WinDLL(name)
                dll.XInputGetState.argtypes = [wintypes.DWORD, ctypes.POINTER(XINPUT_STATE)]
                dll.XInputGetState.restype = wintypes.DWORD
                self._dll = dll
                break
            except Exception:
                continue

    def read(self) -> Optional[tuple[dict, dict]]:
        if self._dll is None:
            return None
        for index in range(4):
            state = XINPUT_STATE()
            try:
                if self._dll.XInputGetState(index, ctypes.byref(state)) != 0:
                    continue
            except Exception:
                continue
            pad = state.Gamepad
            buttons = {name: bool(pad.wButtons & bit) for name, bit in _BUTTONS.items()}
            axes = {
                "lx": _axis(pad.sThumbLX),
                "ly": _axis(pad.sThumbLY),
                "rx": _axis(pad.sThumbRX),
                "ry": _axis(pad.sThumbRY),
                "lt": _trigger(pad.bLeftTrigger),
                "rt": _trigger(pad.bRightTrigger),
            }
            return buttons, axes
        return None
