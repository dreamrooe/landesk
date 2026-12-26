"""LanDesk core package."""

try:
    import ctypes
    ctypes.windll.ole32.OleInitialize(None)
except Exception:
    pass

from .protocol import APP_NAME, VERSION

__all__ = ["APP_NAME", "VERSION"]
