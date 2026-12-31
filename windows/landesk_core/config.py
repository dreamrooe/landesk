"""Persistent settings for the Windows app."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

from .protocol import (
    DEFAULT_FPS,
    DEFAULT_PERMISSIONS,
    DEFAULT_PORT,
    FPS_OPTIONS,
    normalize_codec,
    normalize_color_mode,
    normalize_permissions,
    normalize_quality,
    normalize_resolution,
)


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    path = Path(base) / "LanDesk"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return config_dir() / "config.json"


def default_config() -> dict:
    return {
        "port": DEFAULT_PORT,
        "fps": DEFAULT_FPS,
        "last_fps": DEFAULT_FPS,
        "allow_control": True,
        "allow_multi_control": False,
        "last_host": "",
        "last_port": DEFAULT_PORT,
        "last_mode": "control",
        "password": "",
        "password_enabled": False,
        "password_mode": "random",
        "password_policy": "disconnect",
        "password_custom": "",
        "password_updated": 0.0,
        "totp_secret": "",
        "require_approval": False,
        "tls": False,
        "permissions": dict(DEFAULT_PERMISSIONS),
        "codec": "h264",
        "quality": "high",
        "resolution": "native",
        "color_mode": "444",
        "color_mode_explicit": False,
        "hardware": True,
        "bitrate_kbps": 0,
        "custom_crf": 20,
        "adaptive_bitrate": True,
        "adaptive_resolution": True,
        "virtual_display": "auto",
        "virtual_display_resolution": "1920x1080",
        "virtual_display_refresh": 60,
        "bandwidth_limit_kbps": 0,
        "high_latency_input_block_ms": 0,
        "viewer_shortcuts_enabled": False,
        "viewer_shortcut_menu": "F10",
        "viewer_shortcut_disconnect": "Ctrl+Shift+Q",
        "audio": True,
        "mic": False,
        "monitor": 0,
        "privacy_screen": False,
        "host_mute": False,
        "auto_lock": False,
        "physical_input_lock": False,
        "hide_wallpaper": False,
        "prevent_sleep": True,
        "watermark": "",
        "recording": False,
        "autostart": False,
        "autostart_open_host": False,
        "close_action": "ask",
        "update_auto_check": True,
        "history": [],
        "favorites": [],
        "devices": [],
        "device_alias": "",
        "language": "zh",
        "file_roots": [],
        "totp_code": "",
        "fingerprint": "",
        "web_client": False,
        "web_port": 8767,
    }


def load_config() -> dict:
    cfg = default_config()
    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            if isinstance(data.get("port"), int) and 1 <= data["port"] <= 65535:
                cfg["port"] = data["port"]
            if isinstance(data.get("fps"), int) and data["fps"] in FPS_OPTIONS:
                cfg["fps"] = data["fps"]
            if isinstance(data.get("last_fps"), int) and data["last_fps"] in FPS_OPTIONS:
                cfg["last_fps"] = data["last_fps"]
            if isinstance(data.get("allow_control"), bool):
                cfg["allow_control"] = data["allow_control"]
            if isinstance(data.get("last_host"), str):
                cfg["last_host"] = data["last_host"]
            if isinstance(data.get("last_port"), int) and 1 <= data["last_port"] <= 65535:
                cfg["last_port"] = data["last_port"]
            if data.get("last_mode") in ("control", "view"):
                cfg["last_mode"] = data["last_mode"]
            for key in (
                "allow_multi_control", "require_approval", "tls", "hardware", "adaptive_bitrate", "adaptive_resolution",
                "color_mode_explicit",
                "audio", "mic", "privacy_screen", "host_mute", "auto_lock", "physical_input_lock",
                "hide_wallpaper", "prevent_sleep", "recording", "autostart", "autostart_open_host", "update_auto_check", "web_client", "password_enabled",
            ):
                if isinstance(data.get(key), bool):
                    cfg[key] = data[key]
            for key in ("password", "password_mode", "password_policy", "password_custom", "totp_secret", "watermark", "device_alias", "language", "totp_code", "fingerprint"):
                if isinstance(data.get(key), str):
                    cfg[key] = data[key]
            if not isinstance(data.get("password_enabled"), bool) and str(data.get("password") or "").strip():
                cfg["password_enabled"] = True
            if cfg.get("password_mode") not in ("random", "custom"):
                cfg["password_mode"] = "random"
            if cfg.get("password_policy") not in ("disconnect", "never", "hourly", "12h", "24h"):
                cfg["password_policy"] = "disconnect"
            if isinstance(data.get("password_updated"), (int, float)):
                cfg["password_updated"] = float(data["password_updated"])
            if data.get("close_action") in ("ask", "tray", "exit"):
                cfg["close_action"] = data["close_action"]
            if isinstance(data.get("file_roots"), list):
                cfg["file_roots"] = [str(item) for item in data["file_roots"] if isinstance(item, str)][:20]
            for key in ("bitrate_kbps", "bandwidth_limit_kbps", "high_latency_input_block_ms", "monitor", "web_port"):
                if isinstance(data.get(key), int) and data[key] >= 0:
                    cfg[key] = data[key]
            if isinstance(data.get("custom_crf"), int):
                cfg["custom_crf"] = max(12, min(40, data["custom_crf"]))
            if isinstance(data.get("viewer_shortcuts_enabled"), bool):
                cfg["viewer_shortcuts_enabled"] = data["viewer_shortcuts_enabled"]
            if isinstance(data.get("viewer_shortcut_menu"), str) and data["viewer_shortcut_menu"].strip():
                cfg["viewer_shortcut_menu"] = data["viewer_shortcut_menu"].strip()[:40]
            if isinstance(data.get("viewer_shortcut_disconnect"), str) and data["viewer_shortcut_disconnect"].strip():
                cfg["viewer_shortcut_disconnect"] = data["viewer_shortcut_disconnect"].strip()[:40]
            cfg["codec"] = normalize_codec(data.get("codec"), cfg["codec"])
            cfg["quality"] = normalize_quality(data.get("quality"), cfg["quality"])
            cfg["resolution"] = normalize_resolution(data.get("resolution"), cfg["resolution"])
            cfg["color_mode"] = normalize_color_mode(data.get("color_mode"), cfg["color_mode"])
            if not cfg.get("color_mode_explicit") and data.get("color_mode") == "420":
                # v2.5.9 and earlier always persisted the old 4:2:0 default.
                # Upgrade those configs to the new Windows 4:4:4 default while
                # keeping an explicit 4:2:0 choice once the user makes one.
                cfg["color_mode"] = "444"
            virtual_pref = data.get("virtual_display")
            if isinstance(virtual_pref, bool):
                cfg["virtual_display"] = "auto"
            elif virtual_pref in ("auto", "on", "off"):
                cfg["virtual_display"] = virtual_pref
            if isinstance(data.get("virtual_display_resolution"), str):
                value = data["virtual_display_resolution"].strip().lower()
                if value in ("1920x1080", "2560x1440"):
                    cfg["virtual_display_resolution"] = value
            if isinstance(data.get("virtual_display_refresh"), int) and 30 <= data["virtual_display_refresh"] <= 240:
                cfg["virtual_display_refresh"] = data["virtual_display_refresh"]
            cfg["permissions"] = normalize_permissions(data.get("permissions"))
            for key in ("history", "favorites"):
                if isinstance(data.get(key), list):
                    cfg[key] = [item for item in data[key] if isinstance(item, dict)][:50]
            if isinstance(data.get("devices"), list):
                devices = []
                for item in data["devices"]:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "").strip()
                    if not name:
                        continue
                    devices.append({
                        "name": name,
                        "host": str(item.get("host") or "").strip(),
                        "port": int(item.get("port") or DEFAULT_PORT) if str(item.get("port") or "").isdigit() else DEFAULT_PORT,
                        "alias": str(item.get("alias") or "").strip(),
                        "note": str(item.get("note") or "").strip(),
                        "last_time": float(item.get("last_time") or 0),
                        "connect_count": int(item.get("connect_count") or 0),
                        "mac": str(item.get("mac") or "").strip(),
                        "last_result": str(item.get("last_result") or "").strip(),
                    })
                cfg["devices"] = devices[:100]
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict) -> None:
    try:
        config_path().write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def host_name() -> str:
    try:
        return socket.gethostname() or "Windows-PC"
    except OSError:
        return "Windows-PC"


def receive_dir() -> Path:
    path = Path.home() / "Downloads" / "LanDesk"
    path.mkdir(parents=True, exist_ok=True)
    return path


def recordings_dir() -> Path:
    path = Path.home() / "Videos" / "LanDesk"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = config_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cert_dir() -> Path:
    path = config_dir() / "certs"
    path.mkdir(parents=True, exist_ok=True)
    return path
