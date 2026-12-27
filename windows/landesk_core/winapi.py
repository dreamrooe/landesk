"""Small Win32 helpers: DPI awareness, virtual screen geometry, cursor, clipboard, local IPs."""

from __future__ import annotations

import ctypes
import socket
import time
from ctypes import wintypes
from typing import Optional

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HANDLE),
        ("ptScreenPos", POINT),
    ]


CURSOR_SHOWING = 0x0001


user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetCursorInfo.argtypes = [ctypes.POINTER(CURSORINFO)]
user32.GetCursorInfo.restype = wintypes.BOOL
user32.GetClipCursor.argtypes = [ctypes.POINTER(wintypes.RECT)]
user32.GetClipCursor.restype = wintypes.BOOL
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL


def set_dpi_awareness() -> None:
    """Make screen metrics and input coordinates use physical pixels."""
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wintypes.BOOL
        if fn(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.WinDLL("shcore")
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        if shcore.SetProcessDpiAwareness(2) == 0:
            return
    except (AttributeError, OSError):
        pass
    try:
        user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def get_virtual_screen_rect() -> tuple[int, int, int, int]:
    x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if w <= 0 or h <= 0:
        w = user32.GetSystemMetrics(0) or 1920
        h = user32.GetSystemMetrics(1) or 1080
        x, y = 0, 0
    return x, y, w, h


def get_cursor_pos() -> tuple[int, int]:
    pt = POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return pt.x, pt.y
    return 0, 0


def get_cursor_state() -> tuple[bool, int, int, bool]:
    """Return (visible, x, y, clipped) for the current desktop cursor."""
    info = CURSORINFO()
    info.cbSize = ctypes.sizeof(CURSORINFO)
    visible = True
    x, y = get_cursor_pos()
    try:
        if user32.GetCursorInfo(ctypes.byref(info)):
            visible = bool(info.flags & CURSOR_SHOWING)
            x, y = int(info.ptScreenPos.x), int(info.ptScreenPos.y)
    except Exception:
        pass
    clipped = False
    try:
        rect = wintypes.RECT()
        if user32.GetClipCursor(ctypes.byref(rect)):
            clipped = (rect.right - rect.left) <= 4 and (rect.bottom - rect.top) <= 4
    except Exception:
        pass
    return visible, x, y, clipped


def get_cursor_visible() -> bool:
    return get_cursor_state()[0]


def get_local_ips() -> list[str]:
    ips: list[str] = []

    def add(ip: str) -> None:
        if not ip or ip.startswith("127.") or ip.startswith("169.254.") or ip == "0.0.0.0":
            return
        if ip not in ips:
            ips.append(ip)

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass
    for target in ("10.255.255.255", "192.168.1.1", "8.8.8.8"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((target, 1))
            add(sock.getsockname()[0])
        except OSError:
            pass
        finally:
            sock.close()
    return ips


def get_local_ipv6() -> list[str]:
    ips: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET6):
            ip = str(info[4][0]).split("%")[0]
            if not ip or ip in ("::", "::1") or ip.lower().startswith("fe80:"):
                continue
            if ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def format_host_port(host: str, port: int) -> str:
    value = str(host or "").strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    if ":" in value:
        return f"[{value}]:{port}"
    return f"{value}:{port}"


def get_clipboard_text() -> str:
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return ""
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        time.sleep(0.03)
    return ""




class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), MONITORENUMPROC, wintypes.LPARAM]
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
user32.GetMonitorInfoW.restype = wintypes.BOOL


def enumerate_monitors() -> list[dict]:
    monitors: list[dict] = []

    def callback(hmonitor, _hdc, _rect, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            monitors.append({
                "index": len(monitors),
                "x": int(info.rcMonitor.left),
                "y": int(info.rcMonitor.top),
                "width": int(info.rcMonitor.right - info.rcMonitor.left),
                "height": int(info.rcMonitor.bottom - info.rcMonitor.top),
                "primary": bool(info.dwFlags & 1),
                "device": str(info.szDevice),
            })
        return True

    try:
        user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(callback), 0)
    except Exception:
        pass
    if not monitors:
        vx, vy, vw, vh = get_virtual_screen_rect()
        monitors.append({"index": 0, "x": vx, "y": vy, "width": vw, "height": vh, "primary": True, "device": "DISPLAY"})
    return monitors


def get_monitor_rect(index: int = 0) -> tuple[int, int, int, int]:
    monitors = enumerate_monitors()
    try:
        index = int(index)
    except (TypeError, ValueError):
        index = 0
    if index < 0 or index >= len(monitors):
        index = 0
    monitor = monitors[index]
    return monitor["x"], monitor["y"], monitor["width"], monitor["height"]


def get_clipboard_image() -> Optional[bytes]:
    try:
        from PIL import ImageGrab
        import io
        data = ImageGrab.grabclipboard()
        if data is None or isinstance(data, list):
            return None
        if hasattr(data, "convert"):
            image = data.convert("RGB")
            buf = io.BytesIO()
            image.save(buf, format="JPEG", quality=90)
            return buf.getvalue()
    except Exception:
        pass
    return None


def set_clipboard_image(data: bytes) -> bool:
    try:
        import io
        from PIL import Image
        import win32clipboard
        image = Image.open(io.BytesIO(data)).convert("RGB")
        output = io.BytesIO()
        image.save(output, "BMP")
        dib = output.getvalue()[14:]
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


def get_mac_address() -> str:
    try:
        import uuid
        node = uuid.getnode()
        raw = node.to_bytes(6, "big")
        return ":".join(f"{b:02X}" for b in raw)
    except Exception:
        return ""


def set_clipboard_text(text: str) -> bool:
    data = (text + "\0").encode("utf-16-le")
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                if not user32.EmptyClipboard():
                    return False
                handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not handle:
                    return False
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    kernel32.GlobalFree(handle)
                    return False
                try:
                    ctypes.memmove(ptr, data, len(data))
                finally:
                    kernel32.GlobalUnlock(handle)
                if not user32.SetClipboardData(CF_UNICODETEXT, handle):
                    kernel32.GlobalFree(handle)
                    return False
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.03)
    return False


def set_app_user_model_id(app_id: str = "LanDesk.Remote") -> None:
    """Group all LanDesk windows under one taskbar icon so hover shows previews."""
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        fn = shell32.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [wintypes.LPCWSTR]
        fn.restype = ctypes.c_long
        fn(app_id)
    except Exception:
        pass


def ensure_taskbar_window(win) -> Optional[int]:
    """Make a borderless Tk window appear in the taskbar / Alt+Tab / hover previews."""
    try:
        import win32con
        import win32gui

        hwnd = win32gui.GetAncestor(win.winfo_id(), win32con.GA_ROOT)
        if not hwnd:
            return None
        ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        ex = (ex | win32con.WS_EX_APPWINDOW) & ~win32con.WS_EX_TOOLWINDOW
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, ex)
        try:
            win32gui.SetWindowLong(hwnd, getattr(win32con, "GWL_HWNDPARENT", -8), 0)
        except Exception:
            pass
        flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_FRAMECHANGED | win32con.SWP_SHOWWINDOW
        win32gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0, flags)
        return hwnd
    except Exception:
        return None


def get_toplevel_hwnd(win) -> Optional[int]:
    try:
        import win32con
        import win32gui

        return win32gui.GetAncestor(win.winfo_id(), win32con.GA_ROOT)
    except Exception:
        return None


def set_window_corner_preference(win, preference: int = 1) -> None:
    """Ask DWM to keep borderless windows square (1 = don't round)."""
    try:
        hwnd = get_toplevel_hwnd(win)
        if not hwnd:
            return
        dwmapi = ctypes.WinDLL("dwmapi")
        value = ctypes.c_int(int(preference))
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def move_window_native(win, x: int, y: int, width: Optional[int] = None, height: Optional[int] = None) -> bool:
    """Move/resize a Tk toplevel with SetWindowPos to keep drags smooth."""
    try:
        import win32con
        import win32gui

        hwnd = get_toplevel_hwnd(win)
        if not hwnd:
            return False
        flags = win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE
        if width is None or height is None:
            flags |= win32con.SWP_NOSIZE
            width = 0
            height = 0
        win32gui.SetWindowPos(hwnd, 0, int(x), int(y), int(width), int(height), flags)
        return True
    except Exception:
        return False


def set_window_topmost(win, topmost: bool) -> None:
    try:
        import win32con
        import win32gui

        hwnd = get_toplevel_hwnd(win)
        if not hwnd:
            return
        win32gui.SetWindowPos(
            hwnd,
            win32con.HWND_TOPMOST if topmost else win32con.HWND_NOTOPMOST,
            0, 0, 0, 0,
            win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
        )
    except Exception:
        pass
