"""Windows system tray icon and menu using Shell_NotifyIconW from ctypes."""

from __future__ import annotations

import ctypes
import queue
import threading
from ctypes import wintypes
from typing import Optional

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B
WM_APP = 0x8000
WM_TRAY = WM_APP + 101

NIM_ADD = 0x0000
NIM_MODIFY = 0x0001
NIM_DELETE = 0x0002
NIF_MESSAGE = 0x0001
NIF_ICON = 0x0002
NIF_TIP = 0x0004

MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
CW_USEDEFAULT = 0x80000000
LR_LOADFROMFILE = 0x0010
IMAGE_ICON = 1
IDI_APPLICATION = 32512

CMD_SHOW = 1
CMD_TOGGLE_HOST = 2
CMD_DISCONNECT_ALL = 3
CMD_EXIT = 4


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


WNDPROC = ctypes.WINFUNCTYPE(wintypes.LPARAM, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = wintypes.LPARAM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
user32.LoadIconW.restype = wintypes.HICON
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
user32.TrackPopupMenu.restype = wintypes.BOOL
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.DestroyMenu.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


class TrayIcon:
    """Small hidden-window tray controller; callbacks are delivered through ``queue``."""

    ACTIONS = {
        CMD_SHOW: "show",
        CMD_TOGGLE_HOST: "toggle_host",
        CMD_DISCONNECT_ALL: "disconnect_all",
        CMD_EXIT: "exit",
    }

    def __init__(
        self,
        tooltip: str = "蓝桌 LanDesk",
        icon_path: Optional[str] = None,
        host_running: bool = False,
    ):
        self.tooltip = str(tooltip or "蓝桌 LanDesk")[:127]
        self.icon_path = icon_path
        self.host_running = bool(host_running)
        self.queue: queue.Queue = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._hwnd = None
        self._running = False
        self._ready = threading.Event()
        self._proc_ref = None

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return self._running
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="LanDeskTray", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        return self._running

    def stop(self) -> None:
        hwnd = self._hwnd
        if hwnd:
            try:
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
        self._hwnd = None
        self._running = False

    def update_state(self, host_running: bool, tooltip: Optional[str] = None) -> None:
        self.host_running = bool(host_running)
        if tooltip:
            self.tooltip = str(tooltip)[:127]
            hwnd = self._hwnd
            if hwnd:
                try:
                    nid = self._make_nid(hwnd, getattr(self, "_icon", None))
                    nid.uFlags = NIF_TIP
                    nid.szTip = self.tooltip
                    shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
                except Exception:
                    pass

    def _make_nid(self, hwnd, icon=None) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = icon or 0
        nid.szTip = self.tooltip
        return nid

    def _load_icon(self):
        if self.icon_path:
            try:
                handle = user32.LoadImageW(None, self.icon_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
                if handle:
                    return handle
            except Exception:
                pass
        return user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))

    def _run(self) -> None:
        try:
            hinst = kernel32.GetModuleHandleW(None)
            self._proc_ref = WNDPROC(self._wndproc)
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._proc_ref
            wc.hInstance = hinst
            wc.lpszClassName = "LanDeskTrayWindow"
            user32.RegisterClassW(ctypes.byref(wc))
            hwnd = user32.CreateWindowExW(
                0, "LanDeskTrayWindow", "LanDesk Tray", 0,
                0, 0, 0, 0, None, None, hinst, None,
            )
            if not hwnd:
                return
            self._hwnd = hwnd
            icon = self._load_icon()
            self._icon = icon
            nid = self._make_nid(hwnd, icon)
            if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                return
            self._running = True
            self._ready.set()
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            return
        finally:
            self._ready.set()

    def _wndproc(self, hwnd, message, wparam, lparam):
        try:
            if message == WM_TRAY:
                event = int(lparam) & 0xFFFF
                if event == WM_LBUTTONDBLCLK:
                    self._handle_command(CMD_SHOW)
                elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_menu(hwnd)
                elif event == WM_LBUTTONUP:
                    pass
                return 0
            if message == WM_COMMAND:
                self._handle_command(int(wparam) & 0xFFFF)
                return 0
            if message == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if message == WM_DESTROY:
                nid = self._make_nid(hwnd)
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
                self._running = False
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _show_menu(self, hwnd) -> None:
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            user32.AppendMenuW(menu, MF_STRING, CMD_SHOW, "显示主界面")
            toggle_label = "停止远控" if self.host_running else "开始远控"
            user32.AppendMenuW(menu, MF_STRING, CMD_TOGGLE_HOST, toggle_label)
            user32.AppendMenuW(menu, MF_STRING, CMD_DISCONNECT_ALL, "断开所有连接")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_EXIT, "退出")
            user32.SetForegroundWindow(hwnd)
            try:
                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                x, y = pt.x, pt.y
            except Exception:
                x, y = 0, 0
            cmd = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD, x, y, 0, hwnd, None)
            if cmd:
                self._handle_command(int(cmd))
            try:
                user32.PostMessageW(hwnd, 0, 0, 0)
            except Exception:
                pass
        finally:
            user32.DestroyMenu(menu)

    def _handle_command(self, cmd: int) -> None:
        action = self.ACTIONS.get(int(cmd))
        if action:
            self.queue.put(action)
