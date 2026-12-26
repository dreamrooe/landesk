"""Edition metadata for LanDesk builds.

The public edition includes every LAN feature plus public IPv6 direct
connections. The LAN edition is a standalone build that only listens on and
advertises local network addresses.
"""

from __future__ import annotations

EDITION = "public"
IS_PUBLIC = EDITION == "public"
IS_LAN = EDITION == "lan"
SUPPORTS_PUBLIC_IPV6 = IS_PUBLIC

APP_NAME = "蓝桌" if IS_PUBLIC else "蓝桌局域网版"
APP_TITLE = "蓝桌 · 局域网远程桌面" if IS_PUBLIC else "蓝桌局域网版 · 局域网远程桌面"
EDITION_LABEL = "公网版" if IS_PUBLIC else "局域网版"
WEB_TITLE = "蓝桌网页控制端" if IS_PUBLIC else "蓝桌网页控制端（局域网版）"
