"""Low-latency socket helpers shared by the Windows client and host."""

from __future__ import annotations

import socket
from typing import Any


def enable_tcp_nodelay(target: Any) -> bool:
    """Enable TCP_NODELAY on a socket, asyncio transport or websocket.

    Returns True when the option was applied.  Safe to call with ``None`` or
    on transports that are already closed.
    """
    sock = target
    try:
        if hasattr(sock, "transport"):
            sock = sock.transport
        if hasattr(sock, "get_extra_info"):
            sock = sock.get_extra_info("socket")
        if sock is None or not hasattr(sock, "setsockopt"):
            return False
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return True
    except Exception:
        return False
