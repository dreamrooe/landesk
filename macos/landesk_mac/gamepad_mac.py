"""Gamepad injection is not implemented on macOS in this release."""
from __future__ import annotations


class GamepadInjector:
    available = False
    backend = "none"

    def update(self, buttons=None, axes=None):
        return None

    def release_all(self):
        return None
