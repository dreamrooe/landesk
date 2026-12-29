"""Address display masking (B3). Copy operations always use the raw address."""
from __future__ import annotations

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
    parts = str(addr).split(".")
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
            inner = text[1:end]
            rest = text[end + 1:]
            return f"[{mask_ip(inner)}]{rest}"
    try:
        addr = ipaddress.ip_address(text.split("%")[0])
        return mask_ip(str(addr))
    except ValueError:
        pass
    if ":" in text:
        head, _, tail = text.rpartition(":")
        if tail.isdigit() and head:
            return f"{mask_ip(head)}:{tail}"
    return text
