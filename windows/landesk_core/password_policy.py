"""Host access-password generation and rotation policies."""

from __future__ import annotations

import secrets
import time

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
POLICY_LABELS = {
    "disconnect": "每次断开连接后变化",
    "never": "不变",
    "hourly": "每小时",
    "12h": "每 12 小时",
    "24h": "每 24 小时",
}
POLICY_SECONDS = {
    "hourly": 3600,
    "12h": 12 * 3600,
    "24h": 24 * 3600,
}
DEFAULT_LENGTH = 9


def generate_password(length: int = DEFAULT_LENGTH) -> str:
    length = max(8, min(10, int(length or DEFAULT_LENGTH)))
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def ensure_password(cfg: dict, now: float | None = None, force: bool = False) -> bool:
    """Apply the configured password policy and return True if the password changed."""
    if not bool(cfg.get("password_enabled")):
        if cfg.get("password"):
            cfg["password"] = ""
            return True
        return False
    mode = str(cfg.get("password_mode") or "random")
    if mode == "custom":
        custom = str(cfg.get("password_custom") or "").strip()
        desired = custom or str(cfg.get("password") or "")
        if desired and cfg.get("password") != desired:
            cfg["password"] = desired
            return True
        return False
    policy = str(cfg.get("password_policy") or "disconnect")
    now = time.time() if now is None else float(now)
    updated = float(cfg.get("password_updated") or 0.0)
    interval = POLICY_SECONDS.get(policy, 0)
    current = str(cfg.get("password") or "")
    expired = bool(force) or not current
    if interval and updated > 0 and now - updated >= interval:
        expired = True
    if policy == "never" and current and not force:
        expired = False
    if expired:
        cfg["password"] = generate_password()
        cfg["password_updated"] = now
        return True
    return False


def rotate_on_disconnect(cfg: dict, now: float | None = None) -> bool:
    if not bool(cfg.get("password_enabled")):
        return False
    if str(cfg.get("password_mode") or "random") != "random":
        return False
    if str(cfg.get("password_policy") or "disconnect") != "disconnect":
        return False
    cfg["password"] = generate_password()
    cfg["password_updated"] = time.time() if now is None else float(now)
    return True


def share_text(address: str, password: str = "", enabled: bool = False) -> str:
    text = f"蓝桌远程协助 地址:{address}"
    if enabled and password:
        text += f" 访问密码:{password}"
    return text
