"""Pure helpers shared by the macOS UI and tests (no UI/OS dependencies)."""
from __future__ import annotations

import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
WIN = ROOT / "windows"
if str(WIN) not in sys.path:
    sys.path.insert(0, str(WIN))

try:
    from landesk_core.address_mask import mask_address, mask_ip, is_ipv6  # type: ignore
except Exception:  # pragma: no cover - fallback for a standalone source checkout
    import ipaddress

    def is_ipv6(value: str) -> bool:
        try:
            return isinstance(ipaddress.ip_address(str(value).split("%")[0]), ipaddress.IPv6Address)
        except Exception:
            return False

    def mask_ip(value: str) -> str:
        text = str(value or "").strip()
        if not text:
            return text
        try:
            addr = ipaddress.ip_address(text.split("%")[0])
        except ValueError:
            return text
        if isinstance(addr, ipaddress.IPv6Address):
            return "••••:••••:••••:••••"
        parts = text.split(".")
        if len(parts) == 4:
            return "•••.•••.•••." + parts[-1]
        return text

    def mask_address(value: str) -> str:
        text = str(value or "").strip()
        if not text:
            return text
        if text.startswith("["):
            end = text.find("]")
            if end > 0:
                return "[" + mask_ip(text[1:end]) + "]" + text[end + 1:]
        try:
            return mask_ip(text)
        except Exception:
            pass
        if ":" in text:
            head, _, tail = text.rpartition(":")
            if tail.isdigit() and head:
                return mask_ip(head) + ":" + tail
        return text

DEFAULT_PORT = 8765


def normalize_host(value: str) -> str:
    text = str(value or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return text


def format_host_port(host: str, port: int = DEFAULT_PORT) -> str:
    h = normalize_host(host)
    if ":" in h and not h.startswith("["):
        h = f"[{h}]"
    return f"{h}:{int(port)}"


def parse_connection_text(text: str):
    """Parse IP:port, [IPv6]:port, IPv4, bare IPv6 and landesk:// links."""
    line = ""
    for part in str(text or "").strip().splitlines():
        part = part.strip()
        if part:
            line = part
            break
    if not line:
        return None
    if re.match(r"^landesk(?:\+tls)?://\s*$", line, re.I):
        return None
    tls = None
    password = ""
    totp = ""
    match = re.match(r"^(landesk(?:\+tls)?):\/\/(.+)$", line, re.I)
    if match:
        tls = match.group(1).lower() == "landesk+tls"
        line = match.group(2)
        if "?" in line:
            line, query = line.split("?", 1)
            for item in query.split("&"):
                if item.startswith("password="):
                    from urllib.parse import unquote
                    password = unquote(item[9:])
                elif item.startswith("totp="):
                    from urllib.parse import unquote
                    totp = unquote(item[5:])
    line = line.split("/")[0].strip()
    if not line:
        return None
    host = ""
    port = None
    if line.startswith("["):
        end = line.find("]")
        if end < 0:
            return None
        host = line[1:end].strip()
        rest = line[end + 1:].strip()
        if rest.startswith(":"):
            port = rest[1:].strip()
    elif ":" in line:
        if is_ipv6(line):
            host = line
        else:
            parts = line.split(":")
            if len(parts) == 2:
                host, port = parts[0].strip(), parts[1].strip()
            else:
                idx = line.rfind(":")
                tail = line[idx + 1:]
                head = line[:idx]
                if tail.isdigit() and ":" in head:
                    host, port = head, tail
                else:
                    host = line
    else:
        host = line
    host = normalize_host(host)
    if not host:
        return None
    port_num = int(port) if port and str(port).isdigit() else DEFAULT_PORT
    return {"host": host, "port": port_num, "tls": tls, "password": password, "totp": totp}


def local_ipv4_addresses() -> list[str]:
    """Best-effort local IPv4 list for the assist card; safe on every OS."""
    result: list[str] = []
    try:
        import socket
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None, socket.AF_INET):
            ip = info[4][0]
            if ip and ip not in result and not ip.startswith("127."):
                result.append(ip)
    except Exception:
        pass
    return result or ["127.0.0.1"]
