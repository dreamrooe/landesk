"""UDP discovery of LanDesk hosts on the local network."""

from __future__ import annotations

import json
import socket
import threading
import time
from typing import Callable, Optional

from .protocol import APP_NAME, DISCOVERY_MAGIC, DISCOVERY_PORT, VERSION
from .winapi import get_local_ips, get_virtual_screen_rect


class DiscoveryResponder:
    def __init__(self, info_provider: Callable[[], dict], port: int = DISCOVERY_PORT):
        self.info_provider = info_provider
        self.port = port
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sock: Optional[socket.socket] = None
        self.error: Optional[str] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="LanDeskDiscovery", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None

    def _run(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.4)
        try:
            sock.bind(("0.0.0.0", self.port))
        except OSError as exc:
            self.error = str(exc)
            sock.close()
            return
        self._sock = sock
        try:
            while not self._stop.is_set():
                try:
                    data, addr = sock.recvfrom(2048)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data.startswith(DISCOVERY_MAGIC.encode("ascii")):
                    continue
                try:
                    info = self.info_provider()
                    info.update({"magic": DISCOVERY_MAGIC, "app": APP_NAME, "version": VERSION})
                    payload = json.dumps(info, ensure_ascii=False).encode("utf-8")
                    sock.sendto(payload, addr)
                except OSError:
                    pass
        finally:
            try:
                sock.close()
            except OSError:
                pass
            self._sock = None


def _broadcast_targets() -> list[str]:
    targets = ["255.255.255.255", "127.0.0.1"]
    for ip in get_local_ips():
        parts = ip.split(".")
        if len(parts) == 4:
            targets.append(".".join(parts[:3] + ["255"]))
    return list(dict.fromkeys(targets))


def _unicast_targets() -> list[str]:
    targets: list[str] = []
    for ip in get_local_ips():
        parts = ip.split(".")
        if len(parts) != 4:
            continue
        prefix = ".".join(parts[:3])
        for host in range(1, 255):
            candidate = f"{prefix}.{host}"
            if candidate != ip:
                targets.append(candidate)
    return list(dict.fromkeys(targets))


def discover_hosts(timeout: float = 1.2, port: int = DISCOVERY_PORT) -> list[dict]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(0.2)
    found: dict[tuple[str, int], dict] = {}
    try:
        sock.bind(("", 0))
        probe = DISCOVERY_MAGIC.encode("ascii")
        for target in _broadcast_targets():
            try:
                sock.sendto(probe, (target, port))
            except OSError:
                pass
        deadline = time.monotonic() + timeout
        unicast_sent = False
        while time.monotonic() < deadline:
            has_lan_host = any(not key[0].startswith("127.") for key in found)
            if not unicast_sent and not has_lan_host and time.monotonic() >= deadline - timeout * 0.55:
                unicast_sent = True
                for target in _unicast_targets():
                    try:
                        sock.sendto(probe, (target, port))
                    except OSError:
                        pass
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue
            except OSError:
                break
            try:
                info = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue
            if not isinstance(info, dict) or info.get("magic") != DISCOVERY_MAGIC:
                continue
            host_port = info.get("port")
            if not isinstance(host_port, int):
                continue
            ip = addr[0]
            key = (ip, host_port)
            found[key] = {
                "name": str(info.get("name") or "Windows-PC"),
                "ip": ip,
                "port": host_port,
                "screen_w": int(info.get("screen_w") or 0),
                "screen_h": int(info.get("screen_h") or 0),
                "allow_control": bool(info.get("allow_control", True)),
                "version": str(info.get("version") or ""),
            }
    finally:
        sock.close()
    # A host may answer both on loopback and on its LAN address; keep the LAN one.
    non_loopback = {(item["name"], item["port"]) for item in found.values() if not item["ip"].startswith("127.")}
    hosts = [
        item
        for item in found.values()
        if not (item["ip"].startswith("127.") and (item["name"], item["port"]) in non_loopback)
    ]
    return sorted(hosts, key=lambda item: (item["name"].lower(), item["ip"]))
