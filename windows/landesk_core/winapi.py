"""Small Win32 helpers: DPI awareness, virtual screen geometry, cursor, clipboard, local IPs."""

from __future__ import annotations

import ctypes
import socket
import threading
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
user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
MONITOR_DEFAULTTONEAREST = 2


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
                "work_x": int(info.rcWork.left),
                "work_y": int(info.rcWork.top),
                "work_width": int(info.rcWork.right - info.rcWork.left),
                "work_height": int(info.rcWork.bottom - info.rcWork.top),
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


def get_monitor_work_rect_at(x: int, y: int) -> tuple[int, int, int, int]:
    """Return the work area (rcWork) of the monitor nearest to (x, y)."""
    try:
        hmonitor = user32.MonitorFromPoint(POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
        if hmonitor:
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                rect = info.rcWork
                width = int(rect.right - rect.left)
                height = int(rect.bottom - rect.top)
                if width > 0 and height > 0:
                    return (int(rect.left), int(rect.top), width, height)
    except Exception:
        pass
    vx, vy, vw, vh = get_virtual_screen_rect()
    return (vx, vy, vw, vh)


def get_monitor_work_rect(index: int = 0) -> tuple[int, int, int, int]:
    """Return the work area of monitor ``index`` (falls back to monitor 0)."""
    monitors = enumerate_monitors()
    try:
        index = int(index)
    except (TypeError, ValueError):
        index = 0
    if index < 0 or index >= len(monitors):
        index = 0
    info = monitors[index] if monitors else {}
    if info.get("work_width") and info.get("work_height"):
        return (
            int(info.get("work_x", 0)),
            int(info.get("work_y", 0)),
            int(info["work_width"]),
            int(info["work_height"]),
        )
    vx, vy, vw, vh = get_virtual_screen_rect()
    return (vx, vy, vw, vh)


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


def minimize_window_native(win) -> bool:
    """Minimize a borderless Tk window to the taskbar without creating a tiny proxy window."""
    try:
        import win32con
        import win32gui

        hwnd = get_toplevel_hwnd(win)
        if not hwnd:
            return False
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        return True
    except Exception:
        return False


def raise_window_topmost(win) -> None:
    """Bring a topmost popup above other topmost windows without activating it."""
    try:
        import win32con
        import win32gui

        hwnd = get_toplevel_hwnd(win)
        if not hwnd:
            return
        win32gui.SetWindowPos(
            hwnd,
            win32con.HWND_TOPMOST,
            0, 0, 0, 0,
            win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
        )
    except Exception:
        pass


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

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def is_key_down(vk: int) -> bool:
    try:
        return bool(user32.GetAsyncKeyState(int(vk)) & 0x8000)
    except Exception:
        return False


class LowLevelKeyboardHook:
    """WH_KEYBOARD_LL hook running on its own message-loop thread."""

    def __init__(self, should_capture, on_key):
        self._should_capture = should_capture
        self._on_key = on_key
        self._thread = None
        self._thread_id = 0
        self._hook = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._proc = HOOKPROC(self._callback)

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return bool(self._hook)
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="LanDeskKeyboardHook", daemon=True)
        self._thread.start()
        self._ready.wait(1.0)
        return bool(self._hook)

    def stop(self) -> None:
        self._stop.set()
        tid = self._thread_id
        if tid:
            try:
                user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.6)
        self._thread = None
        self._thread_id = 0

    def _run(self) -> None:
        try:
            self._thread_id = int(kernel32.GetCurrentThreadId())
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
            self._ready.set()
            if not self._hook:
                return
            while not self._stop.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            self._ready.set()
        finally:
            hook = self._hook
            self._hook = None
            if hook:
                try:
                    user32.UnhookWindowsHookEx(hook)
                except Exception:
                    pass

    def _callback(self, n_code, w_param, l_param):
        if n_code == 0:
            try:
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(info.vkCode)
                scan = int(info.scanCode)
                wp = int(w_param)
                is_down = wp in (WM_KEYDOWN, WM_SYSKEYDOWN)
                is_up = wp in (WM_KEYUP, WM_SYSKEYUP)
                if (is_down or is_up) and self._should_capture() and self._on_key(vk, scan, is_down, is_up):
                    return 1
            except Exception:
                pass
        try:
            return user32.CallNextHookEx(self._hook, n_code, w_param, l_param)
        except Exception:
            return 0


# ---------------------------------------------------------------- native video
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", wintypes.RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.BeginPaint.restype = wintypes.HDC
user32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdi32.StretchDIBits.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wintypes.UINT, wintypes.DWORD,
]
gdi32.StretchDIBits.restype = ctypes.c_int
gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.SetStretchBltMode.restype = ctypes.c_int
gdi32.CreateSolidBrush.argtypes = [wintypes.DWORD]
gdi32.CreateSolidBrush.restype = wintypes.HBRUSH

SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0
WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
LWA_COLORKEY = 0x00000001


class NativeVideoSurface:
    """A child HWND that receives BGRX frames through GDI StretchDIBits."""

    _instances = {}
    _class_registered = False
    _wndproc = None

    def __init__(self, parent_hwnd: int, canvas_hwnd: int = 0, width: int = 16, height: int = 16):
        self.parent_hwnd = int(parent_hwnd)
        self.canvas_hwnd = int(canvas_hwnd or 0)
        self._latest = None
        self._bmi = BITMAPINFO()
        self.hwnd = None
        self._register_class()
        style = 0x10000000 | 0x40000000 | 0x02000000 | 0x04000000  # WS_VISIBLE|WS_CHILD|WS_CLIPCHILDREN|WS_CLIPSIBLINGS
        try:
            self.hwnd = user32.CreateWindowExW(0, "LanDeskVideoSurface", "", style, 0, 0, max(1, int(width)), max(1, int(height)), self.parent_hwnd, 0, 0, None)
        except Exception:
            self.hwnd = None
        if self.hwnd:
            NativeVideoSurface._instances[int(self.hwnd)] = self
            if self.canvas_hwnd:
                try:
                    user32.SetWindowPos(self.hwnd, self.canvas_hwnd, 0, 0, 0, 0, 0x0013)  # NOSIZE|NOMOVE|NOACTIVATE
                except Exception:
                    pass

    @classmethod
    def _register_class(cls):
        if cls._class_registered:
            return
        cls._wndproc = WNDPROC(cls._wnd_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(cls._wndproc, ctypes.c_void_p).value
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = "LanDeskVideoSurface"
        wc.hbrBackground = gdi32.CreateSolidBrush(0)
        wc.cursor = 0
        try:
            user32.RegisterClassW(ctypes.byref(wc))
        except Exception:
            pass
        cls._class_registered = True

    @classmethod
    def _wnd_proc(cls, hwnd, msg, wparam, lparam):
        inst = cls._instances.get(int(hwnd))
        if msg == WM_ERASEBKGND:
            return 1
        if msg == WM_PAINT and inst is not None:
            ps = PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            try:
                inst._draw(hdc)
            finally:
                user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def place(self, x: int, y: int, width: int, height: int) -> None:
        if not self.hwnd:
            return
        try:
            user32.SetWindowPos(self.hwnd, self.canvas_hwnd if self.canvas_hwnd else 0, int(x), int(y), max(1, int(width)), max(1, int(height)), 0x0004 | 0x0010 | 0x0200)
        except Exception:
            pass

    def present(self, array) -> None:
        if not self.hwnd:
            return
        if array is None or getattr(array, "ndim", 0) != 3 or array.shape[2] != 4:
            return
        self._latest = array
        try:
            hdc = user32.GetDC(self.hwnd)
            if hdc:
                try:
                    self._draw(hdc)
                finally:
                    user32.ReleaseDC(self.hwnd, hdc)
        except Exception:
            pass

    def _draw(self, hdc: int) -> None:
        array = self._latest
        if array is None:
            return
        h = int(array.shape[0])
        w = int(array.shape[1])
        rect = wintypes.RECT()
        user32.GetClientRect(self.hwnd, ctypes.byref(rect))
        dw = max(1, int(rect.right - rect.left))
        dh = max(1, int(rect.bottom - rect.top))
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        bmi.bmiHeader.biSizeImage = w * h * 4
        # The render thread already scaled the frame to display size with
        # swscale; draw it 1:1 here so GDI never performs a slow HALFTONE
        # stretch on large frames.
        gdi32.SetStretchBltMode(hdc, 1)  # COLORONCOLOR
        gdi32.StretchDIBits(
            hdc, 0, 0, w, h, 0, 0, w, h,
            array.ctypes.data, ctypes.byref(bmi), DIB_RGB_COLORS, SRCCOPY,
        )

    def destroy(self) -> None:
        if self.hwnd:
            NativeVideoSurface._instances.pop(int(self.hwnd), None)
            try:
                user32.DestroyWindow(self.hwnd)
            except Exception:
                pass
            self.hwnd = None


def make_canvas_transparent(hwnd: int, color_key: int = 0) -> bool:
    try:
        ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, int(ex) | WS_EX_LAYERED)
        return bool(user32.SetLayeredWindowAttributes(hwnd, int(color_key), 0, LWA_COLORKEY))
    except Exception:
        return False


def flash_window(hwnd: int) -> None:
    try:
        user32.FlashWindow(wintypes.HWND(int(hwnd)), True)
    except Exception:
        pass


def set_timer_resolution(ms: int = 1) -> None:
    """Raise Windows timer resolution so Tk after(1) can drive high fps."""
    try:
        winmm = ctypes.WinDLL("winmm")
        winmm.timeBeginPeriod(int(ms))
    except Exception:
        pass
