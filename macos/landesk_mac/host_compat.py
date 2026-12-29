"""Inject macOS platform implementations into the shared landesk_core package."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WIN = ROOT / "windows"
if str(WIN) not in sys.path:
    sys.path.insert(0, str(WIN))


class _NoopAudioMute:
    def __init__(self):
        self._muted = False

    def set_muted(self, muted: bool) -> bool:
        self._muted = bool(muted)
        return True

    @property
    def muted(self) -> bool:
        return self._muted


class _NoopPhysicalLock:
    def __init__(self):
        self._locked = False

    def set_locked(self, locked: bool) -> bool:
        self._locked = bool(locked)
        return True

    @property
    def locked(self) -> bool:
        return self._locked


class _NoopPreventSleep:
    def set_active(self, active: bool) -> None:
        return None


class _NoopWallpaper:
    def set_hidden(self, hidden: bool) -> bool:
        return True


class _MacPowerController:
    @staticmethod
    def lock() -> bool:
        try:
            subprocess.Popen(["/System/Library/CoreServices/Menu Extras/User.menu/Contents/Resources/CGSession", "-suspend"])
            return True
        except Exception:
            try:
                subprocess.Popen(["osascript", "-e", 'tell application "System Events" to keystroke "q" using {command down, control down}'])
                return True
            except Exception:
                return False

    @staticmethod
    def shutdown(delay: int = 0) -> bool:
        try:
            subprocess.Popen(["osascript", "-e", 'tell application "System Events" to shut down'])
            return True
        except Exception:
            return False

    @staticmethod
    def reboot(delay: int = 0) -> bool:
        try:
            subprocess.Popen(["osascript", "-e", 'tell application "System Events" to restart'])
            return True
        except Exception:
            return False

    @staticmethod
    def logoff() -> bool:
        return _MacPowerController.lock()

    @staticmethod
    def sleep() -> bool:
        try:
            subprocess.Popen(["pmset", "sleepnow"])
            return True
        except Exception:
            return False


_loaded = None


def load_host_server():
    """Return the shared HostServer with macOS capture/input modules injected."""
    global _loaded
    if _loaded is not None:
        return _loaded
    from . import capture_mac, gamepad_mac, input_mac, macapi

    # The shared modules resolve platform hooks through landesk_core.* names.
    sys.modules["landesk_core.winapi"] = macapi
    import landesk_core.capture as capture
    capture.ScreenCapturer = capture_mac.ScreenCapturer
    sys.modules["landesk_core.input_win"] = input_mac
    sys.modules["landesk_core.gamepad_win"] = gamepad_mac

    from landesk_core import security
    security.AudioMute = _NoopAudioMute
    security.PhysicalInputLock = _NoopPhysicalLock
    security.PreventSleep = _NoopPreventSleep
    security.WallpaperHider = _NoopWallpaper
    security.PowerController = _MacPowerController

    import importlib
    host_module = importlib.import_module("landesk_core.host_server")
    _loaded = host_module.HostServer
    return _loaded
