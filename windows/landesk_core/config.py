"""Persistent settings for the Windows app."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

from .protocol import DEFAULT_FPS, DEFAULT_PORT, FPS_OPTIONS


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
        "last_host": "",
        "last_port": DEFAULT_PORT,
        "last_mode": "control",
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
