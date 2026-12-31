"""Windows virtual-display detection and safe remote-only display switching."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

try:
    import win32api
    import win32con
except Exception:  # pragma: no cover - only available on Windows
    win32api = None
    win32con = None

DISPLAY_ATTACHED = 0x00000001
DISPLAY_PRIMARY = 0x00000004

VIRTUAL_HINTS = (
    "virtual",
    "gameviewer",
    "todesk",
    "sunlogin",
    "oray",
    "parsec",
    "spacedesk",
    "dummy",
    "usb display",
    "remote display",
    "idd",
    "vdd",
    "mirage",
)

DM_POSITION = 0x00000020
DM_BITSPERPEL = 0x00040000
DM_PELSWIDTH = 0x00080000
DM_PELSHEIGHT = 0x00100000
DM_DISPLAYFREQUENCY = 0x00400000
MODE_FIELDS = DM_POSITION | DM_BITSPERPEL | DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY


def preference_enabled(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value if value is not None else "auto").strip().lower() not in (
        "off", "false", "0", "no", "disabled", "none",
    )


def is_virtual_adapter(name: str, device_id: str = "") -> bool:
    text = f"{name or ''} {device_id or ''}".lower()
    if not text.strip():
        return False
    return any(hint in text for hint in VIRTUAL_HINTS)


@dataclass
class DisplayAdapter:
    device: str
    name: str
    adapter_id: str
    attached: bool
    primary: bool
    virtual: bool
    width: int = 0
    height: int = 0
    refresh: int = 0
    bits: int = 0
    x: int = 0
    y: int = 0
    monitor: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _decode_process_output(data: bytes) -> str:
    if not data:
        return ""
    for encoding in ("utf-8", "mbcs", "cp936", "cp1252"):
        try:
            text = data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
        if "�" not in text:
            return text
    return data.decode("utf-8", errors="replace")


def _run_command(args: list[str], timeout: float = 8.0) -> tuple[int, str]:
    try:
        kwargs = {"capture_output": True, "timeout": timeout}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000
        result = subprocess.run(args, **kwargs)
        raw = (result.stdout or b"") + (result.stderr or b"")
        return int(result.returncode), _decode_process_output(raw)
    except Exception as exc:
        return -1, str(exc)


def pnp_display_devices() -> list[dict]:
    command = (
        "Get-PnpDevice -Class Display | "
        "Select-Object InstanceId,Status,FriendlyName | "
        "ConvertTo-Json -Compress"
    )
    rc, output = _run_command(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command], timeout=8.0
    )
    if rc != 0 or not output.strip():
        return []
    try:
        data = json.loads(output.strip())
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _pnp_needs_admin(output: str) -> bool:
    text = (output or "").lower()
    return any(token in text for token in ("拒绝访问", "access is denied", "需要提升", "elevation", "administrator"))


def enable_inactive_virtual_pnp_devices() -> dict:
    devices = pnp_display_devices()
    enabled = []
    errors = []
    needs_admin = False
    for item in devices:
        name = str(item.get("FriendlyName") or "")
        status = str(item.get("Status") or "").strip().lower()
        instance = str(item.get("InstanceId") or "").strip()
        if not instance or not is_virtual_adapter(name):
            continue
        if status in ("ok", "started"):
            continue
        rc, output = _run_command(["pnputil", "/enable-device", instance], timeout=10.0)
        if rc == 0:
            enabled.append(instance)
        else:
            if _pnp_needs_admin(output):
                needs_admin = True
            errors.append(f"{instance}: {' '.join(output.split())[:160]}")
    if enabled:
        time.sleep(0.5)
    return {"enabled": enabled, "errors": errors, "needs_admin": needs_admin}


def disable_pnp_devices(instance_ids: list[str]) -> None:
    for instance in instance_ids or []:
        if not instance:
            continue
        _run_command(["pnputil", "/disable-device", str(instance)], timeout=10.0)
    if instance_ids:
        time.sleep(0.3)


def state_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "LanDesk" / "virtual_display_state.json"


def _monitor_rects() -> dict:
    try:
        from .winapi import enumerate_monitors
        return {item.get("device"): item for item in enumerate_monitors() if item.get("device")}
    except Exception:
        return {}


def _display_modes(device: str) -> list:
    if win32api is None or not device:
        return []
    modes = []
    for index in range(0, 4096):
        try:
            mode = win32api.EnumDisplaySettings(device, index)
        except Exception:
            break
        if mode is None:
            break
        modes.append(mode)
    return modes


def _current_mode(device: str):
    if win32api is None or not device:
        return None
    try:
        return win32api.EnumDisplaySettings(device, -1)
    except Exception:
        return None


def list_displays(include_inactive: bool = True) -> list[DisplayAdapter]:
    if win32api is None:
        return []
    rects = _monitor_rects()
    displays: list[DisplayAdapter] = []
    for index in range(0, 256):
        try:
            info = win32api.EnumDisplayDevices(None, index)
        except Exception:
            break
        if info is None:
            break
        device = str(getattr(info, "DeviceName", "") or "")
        if not device:
            break
        name = str(getattr(info, "DeviceString", "") or "")
        device_id = str(getattr(info, "DeviceID", "") or "")
        flags = int(getattr(info, "StateFlags", 0) or 0)
        attached = bool(flags & DISPLAY_ATTACHED)
        if not include_inactive and not attached:
            continue
        primary = bool(flags & DISPLAY_PRIMARY)
        rect = rects.get(device) or {}
        mode = _current_mode(device)
        monitor = ""
        try:
            monitor_info = win32api.EnumDisplayDevices(device, 0)
            monitor = str(getattr(monitor_info, "DeviceString", "") or "")
        except Exception:
            monitor = ""
        width = int(rect.get("width") or 0)
        height = int(rect.get("height") or 0)
        x = int(rect.get("x") or 0)
        y = int(rect.get("y") or 0)
        refresh = 0
        bits = 0
        if mode is not None:
            if not width:
                width = int(getattr(mode, "PelsWidth", 0) or 0)
            if not height:
                height = int(getattr(mode, "PelsHeight", 0) or 0)
            refresh = int(getattr(mode, "DisplayFrequency", 0) or 0)
            bits = int(getattr(mode, "BitsPerPel", 0) or 0)
            if not rect:
                x = int(getattr(mode, "Position_x", 0) or 0)
                y = int(getattr(mode, "Position_y", 0) or 0)
        displays.append(
            DisplayAdapter(
                device=device,
                name=name,
                adapter_id=device_id,
                attached=attached,
                primary=primary,
                virtual=is_virtual_adapter(name, device_id),
                width=width,
                height=height,
                refresh=refresh,
                bits=bits,
                x=x,
                y=y,
                monitor=monitor,
            )
        )
    return displays


def get_virtual_displays(include_inactive: bool = True) -> list[DisplayAdapter]:
    return [item for item in list_displays(include_inactive=include_inactive) if item.virtual]


def detect_summary() -> dict:
    displays = list_displays()
    virtuals = [item for item in displays if item.virtual]
    active = [item for item in virtuals if item.attached]
    return {
        "available": bool(virtuals),
        "active": bool(active),
        "virtual_displays": [item.to_dict() for item in virtuals],
        "active_virtual": [item.to_dict() for item in active],
        "physical_displays": [item.to_dict() for item in displays if not item.virtual],
    }


def parse_resolution(value: object) -> tuple[int, int]:
    text = str(value or "1920x1080").strip().lower().replace("×", "x").replace(" ", "")
    aliases = {
        "1080p": "1920x1080",
        "2k": "2560x1440",
        "2.5k": "2560x1440",
        "1440p": "2560x1440",
        "720p": "1280x720",
    }
    text = aliases.get(text, text)
    if "x" in text:
        left, right = text.split("x", 1)
        try:
            width, height = int(left), int(right)
            if 320 <= width <= 7680 and 240 <= height <= 4320:
                return width, height
        except ValueError:
            pass
    return 1920, 1080


def _pick_supported_mode(modes: list, width: int, height: int, refresh: int):
    exact = [m for m in modes if int(getattr(m, "PelsWidth", 0)) == width and int(getattr(m, "PelsHeight", 0)) == height]
    if exact:
        return min(exact, key=lambda m: abs(int(getattr(m, "DisplayFrequency", 0) or 0) - refresh))
    if not modes:
        return None
    return min(
        modes,
        key=lambda m: (
            abs(int(getattr(m, "PelsWidth", 0) or 0) * int(getattr(m, "PelsHeight", 0) or 0) - width * height),
            abs(int(getattr(m, "DisplayFrequency", 0) or 0) - refresh),
        ),
    )


def _apply_mode_fields(mode, width: int, height: int, refresh: int, x: int, y: int):
    mode.PelsWidth = width
    mode.PelsHeight = height
    if refresh:
        mode.DisplayFrequency = refresh
    if not getattr(mode, "BitsPerPel", 0):
        mode.BitsPerPel = 32
    mode.Position_x = x
    mode.Position_y = y
    try:
        mode.Fields = int(getattr(mode, "Fields", 0) or 0) | MODE_FIELDS
    except Exception:
        pass
    return mode


def _build_mode_for(display: Optional[DisplayAdapter], displays: list[DisplayAdapter],
                    width: int, height: int, refresh: int, x: int, y: int):
    if win32api is None:
        return None
    target_device = display.device if display is not None else None
    if target_device:
        modes = _display_modes(target_device)
        if modes:
            mode = _pick_supported_mode(modes, width, height, refresh)
            if mode is not None:
                return _apply_mode_fields(mode, width, height, refresh, x, y)
    templates = []
    if display is not None:
        templates = [d for d in displays if d.attached and d.virtual and d.device != display.device]
    if not templates:
        templates = [d for d in displays if d.attached and d.primary]
    if not templates:
        templates = [d for d in displays if d.attached]
    for template in templates:
        try:
            mode = win32api.EnumDisplaySettings(template.device, -1)
        except Exception:
            mode = None
        if mode is not None:
            return _apply_mode_fields(mode, width, height, refresh, x, y)
    try:
        mode = win32api.EnumDisplaySettings(None, -1)
    except Exception:
        mode = None
    if mode is not None:
        return _apply_mode_fields(mode, width, height, refresh, x, y)
    return None


def _change_display(device: Optional[str], mode, flags: int) -> int:
    if win32api is None:
        return -2
    try:
        return int(win32api.ChangeDisplaySettingsEx(device, mode, flags))
    except Exception:
        return -2


class VirtualDisplayManager:
    def __init__(self, resolution: str = "1920x1080", refresh: int = 60,
                 state_file: Optional[Path] = None):
        self.resolution = str(resolution or "1920x1080")
        self.refresh = int(refresh or 60)
        self._state_file = Path(state_file) if state_file is not None else state_path()
        self._lock = threading.RLock()
        self._enabled_by_us = False
        self._device: Optional[str] = None
        self._last_error = ""

    def configure(self, resolution: Optional[str] = None, refresh: Optional[int] = None) -> None:
        if resolution:
            self.resolution = str(resolution)
        if refresh:
            try:
                self.refresh = int(refresh)
            except (TypeError, ValueError):
                pass

    def status(self) -> dict:
        displays = list_displays()
        virtuals = [d for d in displays if d.virtual]
        active = [d for d in virtuals if d.attached]
        current = active[0] if active else None
        available = bool(virtuals)
        mode = current.to_dict() if current is not None else {}
        return {
            "available": available,
            "active": bool(active),
            "device": current.device if current else "",
            "name": current.name if current else (virtuals[0].name if virtuals else ""),
            "width": current.width if current else 0,
            "height": current.height if current else 0,
            "refresh": current.refresh if current else 0,
            "virtual_displays": [d.to_dict() for d in virtuals],
            "active_virtual": [d.to_dict() for d in active],
            "physical_displays": [d.to_dict() for d in displays if not d.virtual],
            "enabled_by_us": bool(self._enabled_by_us),
            "configured_resolution": self.resolution,
            "configured_refresh": self.refresh,
            "error": self._last_error,
            "current": mode,
        }

    def _snapshot(self, displays: list[DisplayAdapter]) -> list[dict]:
        return [
            {
                "device": item.device,
                "name": item.name,
                "virtual": item.virtual,
                "primary": item.primary,
                "width": item.width,
                "height": item.height,
                "refresh": item.refresh,
                "bits": item.bits,
                "x": item.x,
                "y": item.y,
            }
            for item in displays
            if item.attached
        ]

    def _write_state(self, payload: dict) -> None:
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            temp = self._state_file.with_suffix(".tmp")
            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, self._state_file)
        except Exception:
            pass

    def _read_state(self) -> Optional[dict]:
        try:
            if not self._state_file.exists():
                return None
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _clear_state(self) -> None:
        try:
            self._state_file.unlink()
        except OSError:
            pass

    @staticmethod
    def _device_active(device: str) -> bool:
        for item in list_displays():
            if item.device == device:
                return item.attached
        return False

    def _apply_saved_topology(self, original: list[dict], pnp_enabled: Optional[list[str]] = None) -> bool:
        if win32api is None:
            return False
        current = {item.device: item for item in list_displays()}
        original_by_device = {item.get("device"): item for item in original if item.get("device")}
        ok = True
        # Disable displays that were not part of the original topology, but never
        # remove the only/primary active display.
        for device, item in current.items():
            if not item.attached or device in original_by_device:
                continue
            if item.primary:
                continue
            flags = getattr(win32con, "CDS_UPDATEREGISTRY", 1)
            rc = _change_display(device, None, flags)
            if rc != 0 and rc != getattr(win32con, "DISP_CHANGE_RESTART", 1):
                ok = False
        # Re-enable and reposition every display from the saved topology.
        for saved in original:
            device = str(saved.get("device") or "")
            if not device:
                continue
            current_item = current.get(device)
            is_current = bool(current_item is not None and current_item.attached)
            same_mode = bool(
                is_current
                and current_item.width == int(saved.get("width") or 0)
                and current_item.height == int(saved.get("height") or 0)
                and current_item.refresh == int(saved.get("refresh") or 0)
                and current_item.x == int(saved.get("x") or 0)
                and current_item.y == int(saved.get("y") or 0)
            )
            if same_mode:
                continue
            display = current_item if current_item is not None else next(
                (d for d in list_displays() if d.device == device), None
            )
            mode = _build_mode_for(
                display,
                list_displays(),
                int(saved.get("width") or 1920),
                int(saved.get("height") or 1080),
                int(saved.get("refresh") or 60),
                int(saved.get("x") or 0),
                int(saved.get("y") or 0),
            )
            if mode is None:
                ok = False
                continue
            flags = getattr(win32con, "CDS_UPDATEREGISTRY", 1)
            if saved.get("primary") and not getattr(current_item, "primary", False):
                flags |= getattr(win32con, "CDS_SET_PRIMARY", 0x10)
            rc = _change_display(device, mode, flags)
            if rc != 0 and rc != getattr(win32con, "DISP_CHANGE_RESTART", 1):
                ok = False
        try:
            win32api.ChangeDisplaySettingsEx(None, None, 0)
        except Exception:
            pass
        if pnp_enabled:
            disable_pnp_devices(list(pnp_enabled))
            try:
                win32api.ChangeDisplaySettingsEx(None, None, 0)
            except Exception:
                pass
        return ok

    def recover_pending(self) -> dict:
        with self._lock:
            state = self._read_state()
            if not state:
                return {"ok": True, "recovered": False}
            original = state.get("original")
            if not isinstance(original, list) or not original:
                self._clear_state()
                return {"ok": True, "recovered": False}
            pnp_enabled = state.get("pnp_enabled")
            if not isinstance(pnp_enabled, list):
                pnp_enabled = []
            self._enabled_by_us = False
            self._device = None
            ok = self._apply_saved_topology(original, pnp_enabled)
            if ok:
                self._clear_state()
                self._last_error = ""
                return {"ok": True, "recovered": True}
            self._last_error = "恢复显示拓扑失败，请使用“恢复原显示设置”或在 Windows 显示设置中手动恢复。"
            return {"ok": False, "recovered": True, "error": self._last_error}

    def enable(self, resolution: Optional[str] = None, refresh: Optional[int] = None) -> dict:
        with self._lock:
            if resolution or refresh:
                self.configure(resolution, refresh)
            if win32api is None:
                self._last_error = "当前系统缺少显示配置接口"
                return {"ok": False, "error": "unsupported", "message": self._last_error}
            displays = list_displays()
            virtuals = [d for d in displays if d.virtual]
            if not virtuals:
                self._last_error = "未检测到虚拟显示适配器，已回退到物理屏采集。可安装 GameViewer / ToDesk / 向日葵等虚拟显示适配器后重试。"
                return {"ok": False, "error": "unavailable", "message": self._last_error}
            active = [d for d in virtuals if d.attached]
            if active:
                current = active[0]
                target_w, target_h = parse_resolution(self.resolution)
                target_refresh = max(30, min(240, self.refresh))
                changed = False
                if (
                    current.width != target_w
                    or current.height != target_h
                    or (target_refresh and current.refresh != target_refresh)
                ):
                    original = self._snapshot(displays)
                    mode = _build_mode_for(
                        current, displays, target_w, target_h, target_refresh, current.x, current.y
                    )
                    if mode is not None:
                        rc = _change_display(current.device, mode, getattr(win32con, "CDS_UPDATEREGISTRY", 1))
                        if rc in (0, getattr(win32con, "DISP_CHANGE_RESTART", 1)):
                            time.sleep(0.2)
                            self._write_state({
                                "version": 1,
                                "saved_at": time.time(),
                                "resolution": self.resolution,
                                "refresh": target_refresh,
                                "original": original,
                                "enabled_by_us": False,
                                "device": current.device,
                                "mode_changed": True,
                            })
                            changed = True
                self._enabled_by_us = bool(changed)
                self._device = current.device
                self._last_error = ""
                return {"ok": True, "already_active": True, "mode_changed": changed, "status": self.status()}

            original = self._snapshot(displays)
            target_w, target_h = parse_resolution(self.resolution)
            target_refresh = max(30, min(240, self.refresh))
            primary = next((d for d in displays if d.attached and d.primary), None)
            if primary is None:
                primary = next((d for d in displays if d.attached), None)
            start_x = (primary.x + primary.width) if primary else 0
            start_y = primary.y if primary else 0
            if primary is not None and primary.x == 0 and primary.width > 0:
                start_x = primary.width
            state_payload = {
                "version": 1,
                "saved_at": time.time(),
                "resolution": self.resolution,
                "refresh": target_refresh,
                "original": original,
                "enabled_by_us": True,
            }
            self._write_state(state_payload)
            pnp_result = enable_inactive_virtual_pnp_devices()
            pnp_enabled = [item for item in (pnp_result.get("enabled") or []) if item]
            pnp_errors = list(pnp_result.get("errors") or [])
            pnp_needs_admin = bool(pnp_result.get("needs_admin"))
            if pnp_enabled:
                state_payload["pnp_enabled"] = pnp_enabled
                self._write_state(state_payload)
                time.sleep(0.4)
                displays = list_displays()
                virtuals = [d for d in displays if d.virtual]
                active_after_pnp = [d for d in virtuals if d.attached]
                if active_after_pnp:
                    current = active_after_pnp[0]
                    target_w, target_h = parse_resolution(self.resolution)
                    target_refresh = max(30, min(240, self.refresh))
                    if (
                        current.width != target_w
                        or current.height != target_h
                        or (target_refresh and current.refresh != target_refresh)
                    ):
                        mode = _build_mode_for(
                            current, displays, target_w, target_h, target_refresh, current.x, current.y
                        )
                        if mode is not None:
                            flags = getattr(win32con, "CDS_UPDATEREGISTRY", 1)
                            _change_display(current.device, mode, flags)
                    self._enabled_by_us = True
                    self._device = current.device
                    self._last_error = ""
                    state_payload["device"] = current.device
                    state_payload["mode_changed"] = True
                    self._write_state(state_payload)
                    return {"ok": True, "already_active": False, "pnp_enabled": pnp_enabled, "status": self.status()}
            tried = set()
            for candidate in [d for d in virtuals if not d.attached]:
                attempts = []
                if primary is not None and primary.virtual and candidate.device == primary.device:
                    continue
                if candidate.device in tried:
                    continue
                tried.add(candidate.device)
                for width, height, refresh in ((target_w, target_h, target_refresh),):
                    mode = _build_mode_for(candidate, displays, width, height, refresh, start_x, start_y)
                    if mode is None:
                        continue
                    flags = getattr(win32con, "CDS_UPDATEREGISTRY", 1)
                    rc = _change_display(candidate.device, mode, flags)
                    attempts.append(rc)
                    if rc in (0, getattr(win32con, "DISP_CHANGE_RESTART", 1)):
                        time.sleep(0.25)
                        if self._device_active(candidate.device):
                            self._enabled_by_us = True
                            self._device = candidate.device
                            self._last_error = ""
                            state_payload["device"] = candidate.device
                            if pnp_enabled:
                                state_payload["pnp_enabled"] = pnp_enabled
                            self._write_state(state_payload)
                            return {"ok": True, "already_active": False, "pnp_enabled": pnp_enabled, "status": self.status()}
                self._last_error = (
                    f"虚拟显示适配器启用失败（{candidate.device}，返回码 {attempts[-1] if attempts else 'no-mode'}）；"
                    "请确认虚拟显示驱动已启用，或启动 GameViewer / ToDesk / 向日葵等虚拟显示软件后重试。"
                )
            self._enabled_by_us = False
            self._device = None
            self._apply_saved_topology(original, pnp_enabled)
            self._clear_state()
            if pnp_needs_admin:
                self._last_error += "；启用虚拟显示驱动需要管理员权限，请以管理员身份运行被控端后重试。"
            elif pnp_errors:
                self._last_error += "；PnP 启用失败：" + "；".join(pnp_errors[:2])
            return {"ok": False, "error": "enable_failed", "pnp_enabled": pnp_enabled, "needs_admin": pnp_needs_admin, "message": self._last_error}

    def disable(self, restore: bool = True) -> dict:
        with self._lock:
            state = self._read_state()
            if restore and isinstance(state, dict) and isinstance(state.get("original"), list):
                pnp_enabled = state.get("pnp_enabled")
                if not isinstance(pnp_enabled, list):
                    pnp_enabled = []
                ok = self._apply_saved_topology(state["original"], pnp_enabled)
                if ok:
                    self._enabled_by_us = False
                    self._device = None
                    self._last_error = ""
                    self._clear_state()
                    return {"ok": True, "restored": True}
                self._last_error = "恢复原显示拓扑失败，请使用“恢复原显示设置”或在 Windows 显示设置中手动恢复。"
                return {"ok": False, "restored": False, "error": self._last_error}
            if not self._enabled_by_us:
                return {"ok": True, "restored": False}
            active = [d for d in list_displays() if d.virtual and d.attached]
            if not active:
                self._enabled_by_us = False
                self._device = None
                self._clear_state()
                return {"ok": True, "restored": True}
            for item in active:
                if item.primary:
                    continue
                flags = getattr(win32con, "CDS_UPDATEREGISTRY", 1)
                _change_display(item.device, None, flags)
            try:
                win32api.ChangeDisplaySettingsEx(None, None, 0)
            except Exception:
                pass
            self._enabled_by_us = False
            self._device = None
            self._clear_state()
            return {"ok": True, "restored": True}

    def manual_restore_hint(self) -> str:
        return "如果显示拓扑未恢复，请在 Windows“设置 → 系统 → 显示”中重新选择“扩展这些显示器”，或重新运行被控端后点击“恢复原显示设置”。"
