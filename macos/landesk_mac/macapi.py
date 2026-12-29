"""macOS implementations of the small winapi surface used by the shared host."""
from __future__ import annotations

import socket
import time
import uuid
from typing import Optional


def _quartz():
    try:
        import Quartz
        return Quartz
    except Exception:
        return None


def _appkit():
    try:
        import AppKit
        return AppKit
    except Exception:
        return None


def _display_bounds():
    Q = _quartz()
    if Q is None:
        return [(0, 0, 1440, 900, True, "DISPLAY")]
    displays = []
    try:
        result = Q.CGGetActiveDisplayList(16, None, None)
        ids = result[1] if len(result) >= 3 else []
    except Exception:
        ids = []
    main = None
    try:
        main = Q.CGMainDisplayID()
    except Exception:
        pass
    for did in ids:
        try:
            r = Q.CGDisplayBounds(did)
            x, y, w, h = int(r.origin.x), int(r.origin.y), int(r.size.width), int(r.size.height)
            displays.append((x, y, w, h, bool(did == main), f"Display {len(displays) + 1}"))
        except Exception:
            continue
    if not displays:
        try:
            r = Q.CGDisplayBounds(main)
            displays.append((int(r.origin.x), int(r.origin.y), int(r.size.width), int(r.size.height), True, "Main Display"))
        except Exception:
            displays.append((0, 0, 1440, 900, True, "DISPLAY"))
    return displays


def enumerate_monitors() -> list[dict]:
    result = []
    for i, (x, y, w, h, primary, name) in enumerate(_display_bounds()):
        result.append({
            "index": i,
            "x": x,
            "y": y,
            "width": max(1, w),
            "height": max(1, h),
            "primary": bool(primary),
            "device": name,
        })
    return result


def get_virtual_screen_rect() -> tuple[int, int, int, int]:
    bounds = _display_bounds()
    left = min(item[0] for item in bounds)
    top = min(item[1] for item in bounds)
    right = max(item[0] + item[2] for item in bounds)
    bottom = max(item[1] + item[3] for item in bounds)
    return left, top, max(1, right - left), max(1, bottom - top)


def get_monitor_rect(index: int = 0) -> tuple[int, int, int, int]:
    monitors = enumerate_monitors()
    try:
        index = int(index)
    except (TypeError, ValueError):
        index = 0
    if index < 0 or index >= len(monitors):
        index = 0
    item = monitors[index]
    return item["x"], item["y"], item["width"], item["height"]


def get_cursor_pos() -> tuple[int, int]:
    Q = _quartz()
    A = _appkit()
    if Q is None or A is None:
        return 0, 0
    try:
        loc = A.NSEvent.mouseLocation()
        main = Q.CGMainDisplayID()
        r = Q.CGDisplayBounds(main)
        return int(loc.x), int(r.size.height - loc.y)
    except Exception:
        return 0, 0


def get_cursor_visible() -> bool:
    return True


def get_cursor_state() -> tuple[bool, int, int, bool]:
    x, y = get_cursor_pos()
    return True, x, y, False


def get_clipboard_text() -> str:
    A = _appkit()
    if A is not None:
        try:
            value = A.NSPasteboard.generalPasteboard().stringForType_(A.NSPasteboardTypeString)
            return str(value or "")
        except Exception:
            pass
    return ""


def set_clipboard_text(text: str) -> bool:
    A = _appkit()
    if A is not None:
        try:
            pb = A.NSPasteboard.generalPasteboard()
            pb.clearContents()
            return bool(pb.setString_forType_(str(text or ""), A.NSPasteboardTypeString))
        except Exception:
            return False
    return False


def get_clipboard_image() -> Optional[bytes]:
    A = _appkit()
    if A is None:
        return None
    try:
        pb = A.NSPasteboard.generalPasteboard()
        data = pb.dataForType_(A.NSPasteboardTypePNG)
        if data is None:
            data = pb.dataForType_(A.NSPasteboardTypeTIFF)
        return bytes(data) if data is not None else None
    except Exception:
        return None


def set_clipboard_image(data: bytes) -> bool:
    if not data:
        return False
    A = _appkit()
    if A is None:
        return False
    try:
        pb = A.NSPasteboard.generalPasteboard()
        pb.clearContents()
        payload = bytes(data)
        nsdata = A.NSData.dataWithBytes_length_(payload, len(payload))
        typ = A.NSPasteboardTypePNG if payload.startswith(b"\x89PNG") else A.NSPasteboardTypeTIFF
        return bool(pb.setData_forType_(nsdata, typ))
    except Exception:
        return False


def get_mac_address() -> str:
    try:
        raw = uuid.getnode().to_bytes(6, "big")
        return ":".join(f"{part:02X}" for part in raw)
    except Exception:
        return ""


def get_local_ips() -> list[str]:
    ips: list[str] = []
    try:
        ips.append(socket.gethostbyname(socket.gethostname()))
    except Exception:
        pass
    for target in ("8.8.8.8", "1.1.1.1"):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect((target, 80))
            ip = sock.getsockname()[0]
            sock.close()
            if ip and ip not in ips:
                ips.append(ip)
        except Exception:
            pass
    if not ips:
        ips = ["127.0.0.1"]
    return ips
