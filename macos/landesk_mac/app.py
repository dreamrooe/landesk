"""LanDesk macOS client: Tkinter UI, controller and macOS host wrapper."""
from __future__ import annotations

import io
import json
import os
import platform
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from PIL import Image, ImageTk

from . import macapi
from .logic import (
    DEFAULT_PORT,
    format_host_port,
    is_ipv6,
    local_ipv4_addresses,
    mask_address,
    normalize_host,
    parse_connection_text,
)
from .host_compat import load_host_server

from landesk_core.client import RemoteClient
from landesk_core.protocol import FPS_OPTIONS, DEFAULT_FPS, APP_NAME, VERSION


CONFIG_DIR = Path.home() / "Library" / "Application Support" / "LanDesk"
CONFIG_PATH = CONFIG_DIR / "config.json"


def default_config() -> dict:
    return {
        "host": "127.0.0.1",
        "port": DEFAULT_PORT,
        "fps": DEFAULT_FPS,
        "quality": "high",
        "codec": "jpeg",
        "tls": False,
        "password": "",
        "host_name": socket.gethostname(),
        "host_port": DEFAULT_PORT,
        "devices": [],
        "favorites": [],
        "history": [],
        "password_enabled": True,
        "password_mode": "random",
        "password_policy": "disconnect",
        "password_custom": "",
        "password_updated": 0.0,
    }


def load_config() -> dict:
    cfg = default_config()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key in ("host", "password", "host_name", "quality", "codec", "password_mode", "password_policy", "password_custom"):
                if isinstance(data.get(key), str):
                    cfg[key] = data[key]
            for key in ("port", "host_port", "fps"):
                if isinstance(data.get(key), int):
                    cfg[key] = data[key]
            if isinstance(data.get("password_enabled"), bool):
                cfg["password_enabled"] = data["password_enabled"]
            if isinstance(data.get("password_updated"), (int, float)):
                cfg["password_updated"] = float(data["password_updated"])
            if isinstance(data.get("tls"), bool):
                cfg["tls"] = data["tls"]
            for key in ("devices", "favorites", "history"):
                if isinstance(data.get(key), list):
                    cfg[key] = [item for item in data[key] if isinstance(item, dict)][:80]
    except Exception:
        pass
    if cfg.get("fps") not in FPS_OPTIONS:
        cfg["fps"] = DEFAULT_FPS
    if cfg.get("codec") not in ("jpeg", "h264", "hevc"):
        cfg["codec"] = "jpeg"
    from landesk_core import password_policy as pp
    if cfg.get("password_mode") not in ("random", "custom"):
        cfg["password_mode"] = "random"
    if cfg.get("password_policy") not in ("disconnect", "never", "hourly", "12h", "24h"):
        cfg["password_policy"] = "disconnect"
    pp.ensure_password(cfg)
    return cfg


def save_config(cfg: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


class MacApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.host_server = None
        self.host_running = False
        self.viewers: list[RemoteViewer] = []
        self.pages = {}
        self.nav_items = {}
        self.local_ip = (local_ipv4_addresses() or ["127.0.0.1"])[0]
        self._show_local_address = False
        self._show_assist_password = False
        self._build_ui()
        self.show_page("devices")
        self._refresh_all()

    # ---------------------------------------------------------------- helpers
    def _label(self, parent, text, size=12, bold=False, fg="#1C1C1E", bg="#FFFFFF") -> tk.Label:
        return tk.Label(parent, text=text, font=("Microsoft YaHei UI" if sys.platform.startswith("win") else "PingFang SC", size, "bold" if bold else "normal"), fg=fg, bg=bg, anchor="w", justify="left")

    def _card(self, parent, bg="#FFFFFF") -> tk.Frame:
        frame = tk.Frame(parent, bg=bg, highlightbackground="#E7EAF0", highlightthickness=1)
        return frame

    def _button(self, parent, text, command, primary=False, small=False, danger=False):
        bg = "#0A84FF" if primary else ("#FF3B30" if danger else "#FFFFFF")
        fg = "#FFFFFF" if primary or danger else "#1C1C1E"
        btn = tk.Button(parent, text=text, command=command, bg=bg, fg=fg, activebackground=bg, activeforeground=fg,
                        relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                        font=("Microsoft YaHei UI" if sys.platform.startswith("win") else "PingFang SC", 10 if not small else 9, "bold" if primary else "normal"),
                        padx=12 if not small else 8, pady=7 if not small else 4)
        return btn

    def _flat(self, parent, text, command, fg="#0A84FF", bg="#FFFFFF"):
        lbl = tk.Label(parent, text=text, fg=fg, bg=bg, cursor="hand2", font=("PingFang SC", 10, "bold"))
        lbl.bind("<Button-1>", lambda _e: command())
        return lbl

    def _page_title(self, parent, title, subtitle=""):
        head = tk.Frame(parent, bg="#F5F6F8")
        head.pack(fill="x", padx=26, pady=(20, 10))
        self._label(head, title, 20, True, "#1C1C1E", "#F5F6F8").pack(anchor="w")
        if subtitle:
            self._label(head, subtitle, 10, False, "#7C8494", "#F5F6F8").pack(anchor="w", pady=(4, 0))
        return head

    def _build_ui(self):
        self.root.title(f"{APP_NAME} · macOS 控制端")
        self.root.geometry("1180x760")
        self.root.minsize(960, 620)
        self.root.configure(bg="#F5F6F8")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        top = tk.Frame(self.root, bg="#FFFFFF", height=48)
        top.pack(fill="x")
        top.pack_propagate(False)
        self._label(top, f"蓝桌 {APP_NAME}", 14, True, "#1C1C1E", "#FFFFFF").pack(side="left", padx=18, pady=10)
        self.top_status = self._label(top, f"v{VERSION} · macOS 预览版", 9, False, "#8E8E93", "#FFFFFF")
        self.top_status.pack(side="right", padx=18)

        body = tk.Frame(self.root, bg="#F5F6F8")
        body.pack(fill="both", expand=True)
        sidebar = tk.Frame(body, bg="#FFFFFF", width=230)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Frame(body, bg="#E7EAF0", width=1).pack(side="left", fill="y")
        content = tk.Frame(body, bg="#F5F6F8")
        content.pack(side="left", fill="both", expand=True)

        self._build_sidebar(sidebar)
        self.pages["devices"] = tk.Frame(content, bg="#F5F6F8")
        self.pages["all"] = tk.Frame(content, bg="#F5F6F8")
        self.pages["assist"] = tk.Frame(content, bg="#F5F6F8")
        self.pages["history"] = tk.Frame(content, bg="#F5F6F8")
        self.pages["settings"] = tk.Frame(content, bg="#F5F6F8")
        for page in self.pages.values():
            page.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._build_devices_page(self.pages["devices"])
        self._build_all_page(self.pages["all"])
        self._build_assist_page(self.pages["assist"])
        self._build_history_page(self.pages["history"])
        self._build_settings_page(self.pages["settings"])

    def _build_sidebar(self, parent):
        brand = tk.Frame(parent, bg="#FFFFFF")
        brand.pack(fill="x", padx=16, pady=(18, 12))
        self._label(brand, f"蓝桌 {APP_NAME}", 14, True, "#1C1C1E", "#FFFFFF").pack(anchor="w")
        self._label(brand, "IP 直连 · 无云账号", 9, False, "#8E8E93", "#FFFFFF").pack(anchor="w", pady=(3, 0))

        self._label(parent, "设备", 9, False, "#9AA3B2", "#FFFFFF").pack(anchor="w", padx=18, pady=(16, 4))
        for key, label in (("devices", "我的设备"), ("all", "全部设备"), ("assist", "开始协助"), ("history", "连接历史")):
            self._nav_item(parent, key, label)
        self._label(parent, "设置", 9, False, "#9AA3B2", "#FFFFFF").pack(anchor="w", padx=18, pady=(18, 4))
        self._nav_item(parent, "settings", "设置")
        self._label(parent, "macOS 端为社区预览\n部分能力需在真实 Mac 上验证", 9, False, "#9AA3B2", "#FFFFFF").pack(side="bottom", anchor="w", padx=18, pady=18)

    def _nav_item(self, parent, key, label):
        row = tk.Frame(parent, bg="#FFFFFF", cursor="hand2")
        row.pack(fill="x", padx=10, pady=2)
        inner = tk.Frame(row, bg="#FFFFFF")
        inner.pack(fill="x", padx=12, pady=8)
        tl = tk.Label(inner, text=label, bg="#FFFFFF", fg="#1C1C1E", font=("PingFang SC", 10), anchor="w")
        tl.pack(side="left")
        self.nav_items[key] = (inner, tl)
        for widget in (row, inner, tl):
            widget.bind("<Button-1>", lambda _e, k=key: self.show_page(k))

    def show_page(self, key):
        if key not in self.pages:
            return
        self.pages[key].tkraise()
        for nav_key, (inner, label) in self.nav_items.items():
            active = nav_key == key
            bg = "#EEF5FF" if active else "#FFFFFF"
            for widget in (inner, label):
                try:
                    widget.configure(bg=bg)
                except tk.TclError:
                    pass
            try:
                label.configure(fg="#0A84FF" if active else "#1C1C1E", font=("PingFang SC", 10, "bold" if active else "normal"))
            except tk.TclError:
                pass

    # ------------------------------------------------------------ masked rows
    def _masked_address_row(self, parent, raw: str, bg="#FFFFFF", label_text="地址") -> tk.Frame:
        row = tk.Frame(parent, bg=bg)
        self._label(row, label_text, 10, False, "#7C8494", bg).pack(side="left")
        value = self._label(row, mask_address(raw), 13, True, "#1C1C1E", bg)
        value.pack(side="left", padx=(8, 4))
        state = {"shown": False}

        def toggle():
            state["shown"] = not state["shown"]
            value.configure(text=raw if state["shown"] else mask_address(raw))

        self._flat(row, "显示", toggle, bg=bg).pack(side="left")
        self._flat(row, "复制", lambda: self._copy(raw, "地址已复制"), bg=bg).pack(side="left", padx=(6, 0))
        row._value = value  # type: ignore[attr-defined]
        row._state = state  # type: ignore[attr-defined]
        return row

    def _copy(self, text, message="已复制"):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(str(text))
            self.root.update_idletasks()
        except Exception:
            pass
        self.top_status.configure(text=message, fg="#34C759")

    # ------------------------------------------------------------ main pages
    def _build_devices_page(self, page):
        wrap = tk.Frame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        self._page_title(wrap, "我的设备", "本机地址按 IP 直连规则展示：IPv4 只露最后一段，IPv6 全隐藏")
        self.devices_scroll = tk.Frame(wrap, bg="#F5F6F8")
        self.devices_scroll.pack(fill="both", expand=True, padx=26, pady=(0, 18))
        self._rebuild_devices_page()

    def _rebuild_devices_page(self):
        for child in self.devices_scroll.winfo_children():
            child.destroy()
        card = self._card(self.devices_scroll)
        card.pack(fill="x", pady=(0, 12))
        head = tk.Frame(card, bg="#FFFFFF")
        head.pack(fill="x", padx=16, pady=(12, 4))
        self._label(head, "本机", 14, True, "#1C1C1E", "#FFFFFF").pack(side="left")
        status = self._label(head, "● 被控服务运行中" if self.host_running else "● 被控服务未开启", 10, True, "#16A34A" if self.host_running else "#8E8E93", "#FFFFFF")
        status.pack(side="right")
        self._masked_address_row(card, format_host_port(self.local_ip, self.cfg.get("host_port", DEFAULT_PORT)), "#FFFFFF", "本机地址").pack(fill="x", padx=16, pady=(4, 8))
        self._label(card, f"{self.cfg.get('host_name') or socket.gethostname()} · 端口 {self.cfg.get('host_port', DEFAULT_PORT)}", 10, False, "#7C8494", "#FFFFFF").pack(anchor="w", padx=16, pady=(0, 8))
        row = tk.Frame(card, bg="#FFFFFF")
        row.pack(fill="x", padx=16, pady=(0, 14))
        self._button(row, "停止被控" if self.host_running else "开启被控", self._toggle_host, primary=not self.host_running, danger=self.host_running).pack(side="left")
        self._button(row, "连接其他设备", lambda: self.show_page("assist")).pack(side="left", padx=(8, 0))
        self._button(row, "发送文件到远端", lambda: self.show_page("assist")).pack(side="left", padx=(8, 0))

        self._label(self.devices_scroll, "已保存设备", 13, True, "#1C1C1E", "#F5F6F8").pack(anchor="w", pady=(6, 8))
        if not self.cfg["devices"]:
            empty = self._card(self.devices_scroll)
            empty.pack(fill="x", pady=(0, 10))
            self._label(empty, "还没有保存的设备。到“远程协助”输入对方 IP 或 landesk:// 链接，连接成功后会自动记住。", 10, False, "#7C8494", "#FFFFFF").pack(anchor="w", padx=16, pady=14)
            return
        for index, device in enumerate(self.cfg["devices"][:8]):
            self._device_card(self.devices_scroll, device, index)

    def _device_card(self, parent, device, index):
        host = str(device.get("host") or "")
        port = int(device.get("port") or DEFAULT_PORT)
        name = str(device.get("name") or host)
        card = self._card(parent)
        card.pack(fill="x", pady=(0, 8))
        top = tk.Frame(card, bg="#FFFFFF")
        top.pack(fill="x", padx=14, pady=(10, 2))
        self._label(top, name, 13, True, "#1C1C1E", "#FFFFFF").pack(side="left")
        self._label(top, "● 已保存", 9, True, "#16A34A", "#FFFFFF").pack(side="left", padx=(8, 0))
        self._masked_address_row(card, format_host_port(host, port), "#FFFFFF", "地址").pack(fill="x", padx=14, pady=(2, 6))
        row = tk.Frame(card, bg="#FFFFFF")
        row.pack(fill="x", padx=14, pady=(0, 10))
        self._button(row, "连接", lambda h=host, p=port, n=name: self._connect_to(h, p, n), primary=True, small=True).pack(side="left")
        fav = any(str(item.get("host")) == host and int(item.get("port") or DEFAULT_PORT) == port for item in self.cfg["favorites"])
        self._button(row, "取消收藏" if fav else "收藏", lambda h=host, p=port, n=name: self._toggle_favorite(h, p, n), small=True).pack(side="left", padx=(6, 0))
        self._button(row, "删除", lambda i=index: self._remove_device(i), small=True).pack(side="left", padx=(6, 0))

    def _build_all_page(self, page):
        wrap = tk.Frame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        self._page_title(wrap, "全部设备", "保存过的设备与收藏；地址默认打码，连接仍输入完整 IP")
        top = tk.Frame(wrap, bg="#F5F6F8")
        top.pack(fill="x", padx=26, pady=(0, 10))
        self._button(top, "＋ 添加设备", self._add_device_dialog, primary=True).pack(side="left")
        self._button(top, "刷新", self._refresh_all).pack(side="left", padx=(8, 0))
        self.all_list = tk.Frame(wrap, bg="#F5F6F8")
        self.all_list.pack(fill="both", expand=True, padx=26, pady=(0, 18))
        self._rebuild_all_page()

    def _rebuild_all_page(self):
        if not hasattr(self, "all_list"):
            return
        for child in self.all_list.winfo_children():
            child.destroy()
        if not self.cfg["devices"]:
            card = self._card(self.all_list)
            card.pack(fill="x")
            self._label(card, "暂无设备。点击“添加设备”，输入对方 IP 与端口即可保存。", 10, False, "#7C8494", "#FFFFFF").pack(anchor="w", padx=16, pady=16)
            return
        for index, device in enumerate(self.cfg["devices"]):
            self._device_card(self.all_list, device, index)

    def _build_assist_page(self, page):
        wrap = tk.Frame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        self._page_title(wrap, "远程协助", "本机地址可复制分享；连接其他电脑输入 IP:端口 或 landesk:// 链接")
        body = tk.Frame(wrap, bg="#F5F6F8")
        body.pack(fill="both", expand=True, padx=26, pady=(0, 18))

        self_card = self._card(body)
        self_card.pack(fill="x", pady=(0, 12))
        head = tk.Frame(self_card, bg="#FFFFFF")
        head.pack(fill="x", padx=16, pady=(12, 4))
        self._label(head, "本机", 13, True, "#1C1C1E", "#FFFFFF").pack(side="left")
        self._label(head, "允许其他设备连接本机", 9, False, "#7C8494", "#FFFFFF").pack(side="right")
        self.assist_addr_row = self._masked_address_row(self_card, format_host_port(self.local_ip, self.cfg.get("host_port", DEFAULT_PORT)), "#FFFFFF", "本机地址")
        self.assist_addr_row.pack(fill="x", padx=16, pady=(2, 8))
        self._label(self_card, "访问密码", 9, False, "#7C8494", "#FFFFFF").pack(anchor="w", padx=16)
        pwrow = tk.Frame(self_card, bg="#FFFFFF")
        pwrow.pack(fill="x", padx=16, pady=(3, 14))
        self.assist_pw_label = self._label(pwrow, "未设置", 12, True, "#1C1C1E", "#FFFFFF")
        self.assist_pw_label.pack(side="left")
        self._flat(pwrow, "显示/隐藏", self._toggle_assist_password).pack(side="left", padx=(8, 0))
        self._button(pwrow, "复制并分享", self._copy_share, small=True).pack(side="left", padx=(8, 0))
        self._button(pwrow, "生成随机密码", self._generate_password, small=True).pack(side="left", padx=(6, 0))

        partner = self._card(body)
        partner.pack(fill="x", pady=(0, 12))
        self._label(partner, "连接其他设备", 13, True, "#1C1C1E", "#FFFFFF").pack(anchor="w", padx=16, pady=(12, 2))
        self._label(partner, "输入对方 IP 地址（IPv4 / [IPv6]:端口）或粘贴 landesk:// 链接", 9, False, "#7C8494", "#FFFFFF").pack(anchor="w", padx=16, pady=(0, 8))
        form = tk.Frame(partner, bg="#FFFFFF")
        form.pack(fill="x", padx=16, pady=(0, 12))
        self.partner_var = tk.StringVar()
        entry = tk.Entry(form, textvariable=self.partner_var, bg="#F2F2F7", fg="#1C1C1E", relief="flat", insertbackground="#1C1C1E", font=("PingFang SC", 11))
        entry.pack(side="left", fill="x", expand=True, ipady=7)
        self._button(form, "粘贴", self._paste_partner, small=True).pack(side="left", padx=(6, 0))
        self._button(form, "连接", self._connect_partner, primary=True, small=True).pack(side="left", padx=(6, 0))

        self._label(partner, "最近连接", 11, True, "#1C1C1E", "#FFFFFF").pack(anchor="w", padx=16, pady=(0, 6))
        recent = tk.Frame(partner, bg="#FFFFFF")
        recent.pack(fill="x", padx=16, pady=(0, 12))
        if self.cfg["history"]:
            for item in self.cfg["history"][:8]:
                raw = format_host_port(item.get("host", ""), int(item.get("port") or DEFAULT_PORT))
                lbl = tk.Label(recent, text=mask_address(raw), bg="#F7F8FA", fg="#4B5563", font=("PingFang SC", 9), padx=9, pady=4, cursor="hand2")
                lbl.pack(side="left", padx=(0, 6), pady=3)
                lbl.bind("<Button-1>", lambda _e, i=item: self._fill_partner(i.get("host", ""), int(i.get("port") or DEFAULT_PORT)))
        else:
            self._label(recent, "暂无最近连接", 9, False, "#9AA3B2", "#FFFFFF").pack(anchor="w")

        self._label(body, "地址展示默认隐藏；点击“显示”查看完整地址；“复制”始终复制完整地址。", 9, False, "#8E8E93", "#F5F6F8").pack(anchor="w", pady=(0, 6))
        self._label(body, "macOS 被控服务需要“屏幕录制”和“辅助功能”权限；详见 macos/README.md。", 9, False, "#8E8E93", "#F5F6F8").pack(anchor="w")

    def _build_history_page(self, page):
        wrap = tk.Frame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        self._page_title(wrap, "连接历史", "成功连接过的设备会记录在这里，双击条目可重新连接")
        self.hist_list = tk.Frame(wrap, bg="#F5F6F8")
        self.hist_list.pack(fill="both", expand=True, padx=26, pady=(0, 18))
        self._rebuild_favorites_page()

    def _rebuild_favorites_page(self):
        if not hasattr(self, "hist_list"):
            return
        for child in self.hist_list.winfo_children():
            child.destroy()
        if not self.cfg["history"]:
            card = self._card(self.hist_list)
            card.pack(fill="x")
            self._label(card, "暂无连接历史，成功连接过的设备会记录在这里。", 10, False, "#7C8494", "#FFFFFF").pack(anchor="w", padx=16, pady=16)
            return
        for item in self.cfg["history"]:
            host = str(item.get("host") or "")
            port = int(item.get("port") or DEFAULT_PORT)
            card = self._card(self.hist_list)
            card.pack(fill="x", pady=(0, 8))
            self._label(card, str(item.get("name") or host), 13, True, "#1C1C1E", "#FFFFFF").pack(anchor="w", padx=14, pady=(10, 2))
            self._masked_address_row(card, format_host_port(host, port), "#FFFFFF", "地址").pack(fill="x", padx=14, pady=(2, 6))
            row = tk.Frame(card, bg="#FFFFFF")
            row.pack(fill="x", padx=14, pady=(0, 10))
            self._button(row, "连接", lambda h=host, p=port, n=item.get("name", host): self._connect_to(h, p, n), primary=True, small=True).pack(side="left")
            card.bind("<Double-Button-1>", lambda _e, h=host, p=port, n=item.get("name", host): self._connect_to(h, p, n))

    def _build_settings_page(self, page):
        wrap = tk.Frame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        self._page_title(wrap, "设置", "默认连接参数；地址掩码和 IP 直连规则保持固定")
        card = self._card(wrap)
        card.pack(fill="x", padx=26, pady=(0, 12))
        form = tk.Frame(card, bg="#FFFFFF")
        form.pack(fill="x", padx=16, pady=14)
        self.settings_vars = {}
        rows = [
            ("默认帧率", "fps", [str(x) for x in FPS_OPTIONS]),
            ("默认画质", "quality", ["low", "medium", "high", "ultra", "original"]),
            ("默认编码", "codec", ["jpeg", "h264", "hevc"]),
        ]
        for row_index, (label, key, values) in enumerate(rows):
            self._label(form, label, 10, True, "#1C1C1E", "#FFFFFF").grid(row=row_index, column=0, sticky="w", pady=6)
            var = tk.StringVar(value=str(self.cfg.get(key)))
            box = ttk.Combobox(form, textvariable=var, values=values, state="readonly", width=18)
            box.grid(row=row_index, column=1, sticky="w", padx=(16, 0))
            self.settings_vars[key] = var
        self._label(form, "被控端口", 10, True, "#1C1C1E", "#FFFFFF").grid(row=len(self.settings_vars), column=0, sticky="w", pady=6)
        self.host_port_var = tk.StringVar(value=str(self.cfg.get("host_port", DEFAULT_PORT)))
        tk.Entry(form, textvariable=self.host_port_var, width=20, bg="#F2F2F7", relief="flat").grid(row=len(self.settings_vars), column=1, sticky="w", padx=(16, 0))
        self.tls_var = tk.BooleanVar(value=bool(self.cfg.get("tls")))
        tk.Checkbutton(form, text="连接时启用 TLS 加密", variable=self.tls_var, bg="#FFFFFF", activebackground="#FFFFFF").grid(row=len(self.settings_vars) + 1, column=1, sticky="w", padx=(16, 0), pady=(8, 0))
        row = tk.Frame(card, bg="#FFFFFF")
        row.pack(fill="x", padx=16, pady=(0, 14))
        self._button(row, "保存设置", self._save_settings, primary=True).pack(side="left")
        self._label(wrap, "macOS 端当前不声称提供：音频/麦克风播放、游戏手柄注入、端口映射。", 9, False, "#8E8E93", "#F5F6F8").pack(anchor="w", padx=26)

    # ------------------------------------------------------------ actions
    def _refresh_all(self):
        self._rebuild_devices_page()
        self._rebuild_all_page()
        self._rebuild_favorites_page()
        self.assist_addr_row._value.configure(text=mask_address(format_host_port(self.local_ip, self.cfg.get("host_port", DEFAULT_PORT))))
        self._refresh_assist_password()
        self.top_status.configure(text=f"v{VERSION} · 地址默认脱敏", fg="#8E8E93")

    def _refresh_assist_password(self):
        if not hasattr(self, "assist_pw_label"):
            return
        password = str(self.cfg.get("password") or "")
        if not password:
            self.assist_pw_label.configure(text="未设置")
        elif self._show_assist_password:
            self.assist_pw_label.configure(text=password)
        else:
            self.assist_pw_label.configure(text="••••••")

    def _toggle_assist_password(self):
        self._show_assist_password = not self._show_assist_password
        self._refresh_assist_password()

    def _generate_password(self):
        from landesk_core import password_policy as pp
        password = pp.generate_password()
        self.cfg["password"] = password
        self.cfg["password_updated"] = time.time()
        self.cfg["password_mode"] = "random"
        save_config(self.cfg)
        self._show_assist_password = True
        self._refresh_assist_password()
        if self.host_server is not None:
            try:
                self.host_server.set_password(password)
            except Exception:
                pass
        self.top_status.configure(text="已生成新的访问密码", fg="#34C759")

    def _copy_share(self):
        host = self.local_ip
        port = int(self.cfg.get("host_port", DEFAULT_PORT))
        password = str(self.cfg.get("password") or "")
        address = format_host_port(host, port)
        uri = f"landesk://{address}"
        if password:
            from urllib.parse import quote
            uri += f"?password={quote(password)}"
        self._copy(uri, "连接信息已复制")

    def _fill_partner(self, host, port):
        self.partner_var.set(format_host_port(host, port))

    def _paste_partner(self):
        try:
            text = self.root.clipboard_get()
        except Exception:
            text = ""
        if text:
            self.partner_var.set(text.strip())
            self.top_status.configure(text="已粘贴地址", fg="#0A84FF")

    def _connect_partner(self):
        parsed = parse_connection_text(self.partner_var.get())
        if not parsed:
            messagebox.showwarning("地址无效", "请输入对方 IP 地址（IPv4 / [IPv6]:端口）或 landesk:// 链接。", parent=self.root)
            return
        if parsed["tls"]:
            self.cfg["tls"] = True
        if parsed["password"]:
            self.cfg["password"] = parsed["password"]
        self._connect_to(parsed["host"], parsed["port"], parsed["host"])

    def _connect_to(self, host, port, name=""):
        host = normalize_host(host)
        port = int(port or DEFAULT_PORT)
        self.cfg["host"] = host
        self.cfg["port"] = port
        self._remember_history(host, port, name or host)
        self._maybe_add_device(host, port, name or host)
        save_config(self.cfg)
        viewer = RemoteViewer(self, host, port, name or host)
        self.viewers.append(viewer)

    def _remember_history(self, host, port, name):
        item = {"host": host, "port": port, "name": name, "time": time.time()}
        self.cfg["history"] = [item] + [x for x in self.cfg["history"] if not (str(x.get("host")) == host and int(x.get("port") or DEFAULT_PORT) == port)][:19]

    def _maybe_add_device(self, host, port, name):
        if not host:
            return
        existing = [x for x in self.cfg["devices"] if str(x.get("host")) == host and int(x.get("port") or DEFAULT_PORT) == port]
        entry = {"name": name or host, "host": host, "port": port}
        if existing:
            existing[0].update(entry)
        else:
            self.cfg["devices"].insert(0, entry)
            self.cfg["devices"] = self.cfg["devices"][:40]

    def _add_device_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("添加设备")
        win.geometry("420x270")
        win.configure(bg="#F5F6F8")
        self._label(win, "添加设备", 15, True, "#1C1C1E", "#F5F6F8").pack(anchor="w", padx=18, pady=(16, 8))
        card = self._card(win)
        card.pack(fill="x", padx=18)
        form = tk.Frame(card, bg="#FFFFFF")
        form.pack(fill="x", padx=14, pady=12)
        name_var = tk.StringVar()
        addr_var = tk.StringVar()
        port_var = tk.StringVar(value=str(DEFAULT_PORT))
        for label, var in (("名称（可选）", name_var), ("对方地址（IP / landesk:// 链接）", addr_var), ("端口", port_var)):
            self._label(form, label, 10, False, "#7C8494", "#FFFFFF").pack(anchor="w")
            tk.Entry(form, textvariable=var, bg="#F2F2F7", relief="flat", font=("PingFang SC", 11)).pack(fill="x", pady=(3, 8), ipady=6)
        def add(connect=False):
            parsed = parse_connection_text(addr_var.get())
            if not parsed:
                messagebox.showwarning("地址无效", "请输入有效 IP 地址。", parent=win)
                return
            host = parsed["host"]
            port = parsed["port"] if parsed["port"] else int(port_var.get() or DEFAULT_PORT)
            self._maybe_add_device(host, port, name_var.get().strip() or host)
            save_config(self.cfg)
            self._refresh_all()
            win.destroy()
            if connect:
                self._connect_to(host, port, name_var.get().strip() or host)
        row = tk.Frame(win, bg="#F5F6F8")
        row.pack(fill="x", padx=18, pady=12)
        self._button(row, "保存", add, primary=True).pack(side="left")
        self._button(row, "保存并连接", lambda: add(True)).pack(side="left", padx=(8, 0))
        self._button(row, "取消", win.destroy).pack(side="right")

    def _toggle_favorite(self, host, port, name=""):
        host = normalize_host(host)
        port = int(port or DEFAULT_PORT)
        exists = any(str(item.get("host")) == host and int(item.get("port") or DEFAULT_PORT) == port for item in self.cfg["favorites"])
        if exists:
            self.cfg["favorites"] = [x for x in self.cfg["favorites"] if not (str(x.get("host")) == host and int(x.get("port") or DEFAULT_PORT) == port)]
        else:
            self.cfg["favorites"].insert(0, {"name": name or host, "host": host, "port": port})
        save_config(self.cfg)
        self._refresh_all()

    def _remove_device(self, index):
        if 0 <= index < len(self.cfg["devices"]):
            self.cfg["devices"].pop(index)
            save_config(self.cfg)
            self._refresh_all()

    def _save_settings(self):
        try:
            self.cfg["fps"] = int(self.settings_vars["fps"].get())
        except Exception:
            pass
        self.cfg["quality"] = self.settings_vars["quality"].get()
        self.cfg["codec"] = self.settings_vars["codec"].get()
        self.cfg["tls"] = bool(self.tls_var.get())
        try:
            self.cfg["host_port"] = max(1, min(65535, int(self.host_port_var.get())))
        except Exception:
            pass
        save_config(self.cfg)
        self._refresh_all()
        self.top_status.configure(text="设置已保存", fg="#34C759")

    def _toggle_host(self):
        if self.host_running:
            try:
                if self.host_server is not None:
                    self.host_server.stop()
            except Exception:
                pass
            self.host_server = None
            self.host_running = False
            self._refresh_all()
            return
        try:
            HostServer = load_host_server()
            cfg = dict(self.cfg)
            cfg["port"] = int(self.cfg.get("host_port", DEFAULT_PORT))
            cfg["fps"] = int(self.cfg.get("fps", DEFAULT_FPS))
            cfg.setdefault("permissions", {})
            cfg["host_name"] = self.cfg.get("host_name") or socket.gethostname()
            server = HostServer(config=cfg, on_status=lambda *args: None, enable_discovery=True)
            server.start()
            self.host_server = server
            self.host_running = True
            self._refresh_all()
            self.top_status.configure(text="被控服务已开启", fg="#34C759")
        except Exception as exc:
            messagebox.showerror("无法开启被控服务", f"{exc}\n\n请确认已安装 PyObjC，并在系统设置中授予“屏幕录制”和“辅助功能”权限。", parent=self.root)

    def _on_close(self):
        for viewer in list(self.viewers):
            try:
                viewer.close()
            except Exception:
                pass
        if self.host_server is not None:
            try:
                self.host_server.stop()
            except Exception:
                pass
        self.root.destroy()


class RemoteViewer(tk.Toplevel):
    def __init__(self, app: MacApp, host: str, port: int, name: str):
        super().__init__(app.root)
        self.app = app
        self.host = normalize_host(host)
        self.port = int(port or DEFAULT_PORT)
        self.host_name = name or host
        self.cfg = app.cfg
        self.client: Optional[RemoteClient] = None
        self._frame_queue: "queue.Queue[Image.Image]" = queue.Queue(maxsize=2)
        self._ui_queue: "queue.Queue[tuple]" = queue.Queue()
        self._image: Optional[Image.Image] = None
        self._photo = None
        self._fit = True
        self._zoom = 1.0
        self._render_rect = (0, 0, 1, 1)
        self._closed = False
        self._stats = (0.0, 0.0)
        self._latency = 0.0
        self._control_center = None
        self._remote_files = None
        self._file_listbox = None
        self._last_clipboard = ""
        self._setting_clipboard = False
        self._mode = "control"
        self._address_shown = False
        self.title(f"蓝桌 {APP_NAME} · {self.host_name}")
        self.geometry("1180x760")
        self.configure(bg="#000000")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._build_ui()
        self._create_client()
        self.after(16, self._tick)
        self.after(400, self._poll_clipboard)
        self._start_connection()

    def _build_ui(self):
        top = tk.Frame(self, bg="#141416", height=52)
        top.pack(fill="x")
        top.pack_propagate(False)
        self._mode_badge = tk.Label(top, text="连接中", fg="#FFFFFF", bg="#2C2C2E", padx=10, pady=4, font=("PingFang SC", 9, "bold"))
        self._mode_badge.pack(side="left", padx=(12, 8))
        self.host_label = tk.Label(top, text=self.host_name, fg="#FFFFFF", bg="#141416", font=("PingFang SC", 13, "bold"))
        self.host_label.pack(side="left")
        self.address_label = tk.Label(top, text=mask_address(format_host_port(self.host, self.port)), fg="#B0B0B0", bg="#141416", font=("PingFang SC", 10))
        self.address_label.pack(side="left", padx=(10, 0))
        self.show_addr_btn = tk.Label(top, text="显示", fg="#64D2FF", bg="#141416", font=("PingFang SC", 9, "bold"), cursor="hand2")
        self.show_addr_btn.pack(side="left", padx=(6, 0))
        self.show_addr_btn.bind("<Button-1>", lambda _e: self._toggle_address())
        self.copy_addr_btn = tk.Label(top, text="复制", fg="#64D2FF", bg="#141416", font=("PingFang SC", 9, "bold"), cursor="hand2")
        self.copy_addr_btn.pack(side="left", padx=(4, 0))
        self.copy_addr_btn.bind("<Button-1>", lambda _e: self._copy_address())
        self.stats_label = tk.Label(top, text="未连接", fg="#B0B0B0", bg="#141416", font=("PingFang SC", 9))
        self.stats_label.pack(side="left", padx=(16, 0))
        self._button(top, "断开", self.close, danger=True, small=True).pack(side="right", padx=(4, 12))
        self._button(top, "控制中心", self._open_control_center, small=True).pack(side="right", padx=4)
        self._button(top, "全屏", self._toggle_fullscreen, small=True).pack(side="right", padx=4)
        self._button(top, "适应", lambda: self._set_fit(True), small=True).pack(side="right", padx=4)
        self._button(top, "100%", lambda: self._set_fit(False), small=True).pack(side="right", padx=4)

        self.canvas = tk.Canvas(self, bg="#000000", highlightthickness=0, takefocus=1)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Button-1>", lambda e: self._on_mouse_button(e, "left", "down"))
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._on_mouse_button(e, "left", "up"))
        self.canvas.bind("<Button-2>", lambda e: self._on_mouse_button(e, "right", "down"))
        self.canvas.bind("<ButtonRelease-2>", lambda e: self._on_mouse_button(e, "right", "up"))
        self.canvas.bind("<Button-3>", lambda e: self._on_mouse_button(e, "right", "down"))
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._on_mouse_button(e, "right", "up"))
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self._send_wheel_delta(120))
        self.canvas.bind("<Button-5>", lambda e: self._send_wheel_delta(-120))
        self.canvas.bind("<KeyPress>", self._on_key_down)
        self.canvas.bind("<KeyRelease>", self._on_key_up)
        self.canvas.focus_set()

    def _button(self, parent, text, command, primary=False, small=False, danger=False):
        return self.app._button(parent, text, command, primary=primary, small=small, danger=danger)

    def _create_client(self):
        self.client = RemoteClient(
            on_image=self._on_image,
            on_frame=self._on_frame,
            on_state=lambda state, message: self._ui_queue.put(("state", state, message)),
            on_stats=lambda fps, kbps: self._ui_queue.put(("stats", fps, kbps)),
            on_clipboard=lambda text: self._ui_queue.put(("clipboard", text)),
            on_toast=lambda text: self._ui_queue.put(("toast", text)),
            on_mode_changed=lambda mode, reason: self._ui_queue.put(("mode", mode, reason)),
            on_file_event=lambda event, payload: self._ui_queue.put(("file_event", event, payload)),
            on_file_list=lambda payload: self._ui_queue.put(("file_list", payload)),
            on_latency=lambda ms: self._ui_queue.put(("latency", ms)),
            on_approval_pending=lambda text: self._ui_queue.put(("toast", text)),
        )

    def _start_connection(self):
        mode = self.cfg.get("last_mode") or "control"
        fps = int(self.cfg.get("fps") or DEFAULT_FPS)
        quality = self.cfg.get("quality") or "high"
        codec = self.cfg.get("codec") or "jpeg"
        def worker():
            try:
                info = self.client.connect(
                    self.host, self.port, mode, platform.node() or socket.gethostname(),
                    fps=fps, password=str(self.cfg.get("password") or ""),
                    tls=bool(self.cfg.get("tls")), codec=codec, quality=quality,
                )
                self._ui_queue.put(("connected", info))
            except Exception as exc:
                self._ui_queue.put(("connect_error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------ callbacks
    def _on_frame(self, jpeg, width, height, seq):
        try:
            image = Image.open(io.BytesIO(jpeg)).convert("RGB")
            self._put_frame(image)
        except Exception:
            pass

    def _on_image(self, image_obj, width, height, seq):
        try:
            array = getattr(image_obj, "array", image_obj)
            if hasattr(array, "shape"):
                image = Image.fromarray(array)
            elif isinstance(image_obj, Image.Image):
                image = image_obj
            else:
                return
            self._put_frame(image.convert("RGB"))
        except Exception:
            pass

    def _put_frame(self, image: Image.Image):
        try:
            while True:
                try:
                    self._frame_queue.get_nowait()
                except queue.Empty:
                    break
            self._frame_queue.put_nowait(image)
        except Exception:
            pass

    def _tick(self):
        if self._closed:
            return
        try:
            while True:
                try:
                    image = self._frame_queue.get_nowait()
                except queue.Empty:
                    break
                self._image = image
                self._redraw()
            while True:
                item = self._ui_queue.get_nowait()
                self._handle_ui_event(item)
        except queue.Empty:
            pass
        except Exception:
            pass
        self.after(16, self._tick)

    def _handle_ui_event(self, item):
        kind = item[0]
        if kind == "connected":
            info = item[1]
            self.host_name = str(info.get("host_name") or self.host_name)
            self._mode = str(info.get("mode") or "control")
            self.host_label.configure(text=self.host_name)
            self._update_mode_badge()
            self.title(f"蓝桌 {APP_NAME} · {self.host_name}")
        elif kind == "connect_error":
            self._mode_badge.configure(text="连接失败", bg="#FF3B30")
            self.stats_label.configure(text=str(item[1]))
        elif kind == "state":
            state, message = item[1], item[2]
            if state in ("connected", "connecting", "authenticating", "error", "closed", "disconnected"):
                mapping = {"connected": "已连接", "connecting": "连接中", "authenticating": "验证中", "error": "连接失败", "closed": "已断开", "disconnected": "已断开"}
                text = mapping.get(state, state)
                if message:
                    text = f"{text} · {message}"
                self.stats_label.configure(text=text)
        elif kind == "stats":
            self._stats = (float(item[1]), float(item[2]))
        elif kind == "latency":
            self._latency = float(item[1])
        elif kind == "mode":
            self._mode = str(item[1] or "view")
            self._update_mode_badge()
        elif kind == "clipboard":
            text = str(item[1] or "")
            self._setting_clipboard = True
            try:
                self.app.root.clipboard_clear()
                self.app.root.clipboard_append(text)
            except Exception:
                pass
            finally:
                self._setting_clipboard = False
            self.stats_label.configure(text="已同步远端剪贴板")
        elif kind == "toast":
            self.stats_label.configure(text=str(item[1]))
        elif kind == "file_event":
            event, payload = item[1], item[2]
            if event in ("started", "progress", "done", "download_done", "error"):
                self.stats_label.configure(text=self._file_status(event, payload))
        elif kind == "file_list":
            self._show_file_list(item[1])

    def _file_status(self, event, payload):
        name = str(payload.get("name") or "")
        if event == "started":
            return f"正在发送：{name}"
        if event == "progress":
            total = int(payload.get("size") or 0)
            sent = int(payload.get("sent") or 0)
            return f"正在发送：{name} {int(sent * 100 / total) if total else 0}%"
        if event == "done":
            return f"文件已发送：{name}"
        if event == "download_done":
            return f"已下载到本机：{payload.get('path', name)}"
        if event == "error":
            return f"文件错误：{payload.get('message', '')}"
        return str(event)

    def _update_mode_badge(self):
        if self._mode == "control":
            self._mode_badge.configure(text="控制模式", bg="#166534")
        else:
            self._mode_badge.configure(text="仅观看", bg="#2C2C2E")

    # ------------------------------------------------------------ image/mouse
    def _redraw(self):
        if self._image is None:
            return
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        iw, ih = self._image.size
        if self._fit:
            scale = min(cw / iw, ch / ih)
        else:
            scale = self._zoom
        dw = max(1, int(iw * scale))
        dh = max(1, int(ih * scale))
        image = self._image if (dw == iw and dh == ih) else self._image.resize((dw, dh), Image.Resampling.BILINEAR)
        try:
            self._photo = ImageTk.PhotoImage(image)
            x = max(0, (cw - dw) // 2)
            y = max(0, (ch - dh) // 2)
            self._render_rect = (x, y, dw, dh)
            self.canvas.delete("all")
            self.canvas.create_image(x, y, anchor="nw", image=self._photo)
        except Exception:
            pass

    def _normalized(self, ev):
        x, y, w, h = self._render_rect
        if w <= 1 or h <= 1:
            return 0.5, 0.5
        return max(0.0, min(1.0, (ev.x - x) / w)), max(0.0, min(1.0, (ev.y - y) / h))

    def _on_motion(self, ev):
        if self._mode != "control" or not self.client:
            return
        nx, ny = self._normalized(ev)
        self.client.send_mouse_move(nx, ny)

    def _on_mouse_button(self, ev, button, action):
        self.canvas.focus_set()
        if self._mode != "control" or not self.client:
            return
        nx, ny = self._normalized(ev)
        self.client.send_mouse_button(action, button, nx, ny)

    def _on_wheel(self, ev):
        self._send_wheel_delta(ev.delta)

    def _send_wheel_delta(self, delta):
        if self._mode == "control" and self.client:
            self.client.send_wheel(int(delta))

    def _on_key_down(self, ev):
        if self._mode != "control" or not self.client:
            return
        name = self._key_name(ev.keysym)
        if name:
            modifiers = self._modifiers(ev)
            if modifiers and ev.char and len(ev.char) == 1:
                self.client.send_combo(modifiers + [ev.char.lower()])
                return
            self.client.send_key("down", name)
        elif ev.char and len(ev.char) == 1:
            self.client.send_text(ev.char)

    def _on_key_up(self, ev):
        if self._mode != "control" or not self.client:
            return
        name = self._key_name(ev.keysym)
        if name:
            self.client.send_key("up", name)

    @staticmethod
    def _key_name(keysym: str) -> Optional[str]:
        mapping = {
            "Return": "enter", "KP_Enter": "enter", "BackSpace": "backspace", "Tab": "tab", "Escape": "esc",
            "Delete": "delete", "Insert": "insert", "Home": "home", "End": "end", "Prior": "pageup", "Next": "pagedown",
            "Up": "up", "Down": "down", "Left": "left", "Right": "right", "Shift_L": "lshift", "Shift_R": "rshift",
            "Control_L": "lctrl", "Control_R": "rctrl", "Alt_L": "lalt", "Alt_R": "ralt", "Meta_L": "lwin", "Meta_R": "rwin",
            "Super_L": "lwin", "Super_R": "rwin", "Caps_Lock": "caps", "space": "space",
        }
        if keysym in mapping:
            return mapping[keysym]
        if len(keysym) == 1:
            return keysym.lower()
        if keysym.startswith("F") and keysym[1:].isdigit():
            return keysym.lower()
        return None

    @staticmethod
    def _modifiers(ev) -> list[str]:
        state = int(getattr(ev, "state", 0))
        result = []
        if state & 0x0004:
            result.append("ctrl")
        if state & 0x20000 or state & 0x0008:
            result.append("win" if state & 0x0008 else "alt")
        if state & 0x0001:
            result.append("shift")
        return result

    # ------------------------------------------------------------ toolbar actions
    def _toggle_address(self):
        self._address_shown = not self._address_shown
        raw = format_host_port(self.host, self.port)
        self.address_label.configure(text=raw if self._address_shown else mask_address(raw))
        self.show_addr_btn.configure(text="隐藏" if self._address_shown else "显示")

    def _copy_address(self):
        self.app._copy(format_host_port(self.host, self.port), "远端地址已复制")

    def _set_fit(self, fit: bool):
        self._fit = fit
        self._redraw()

    def _toggle_fullscreen(self):
        try:
            current = bool(self.attributes("-fullscreen"))
            self.attributes("-fullscreen", not current)
        except Exception:
            pass

    def _open_control_center(self):
        if self._control_center is not None and self._control_center.winfo_exists():
            self._control_center.lift()
            return
        win = tk.Toplevel(self)
        win.title("控制中心")
        win.geometry("420x520")
        win.configure(bg="#F5F6F8")
        self._control_center = win
        app = self.app
        app._label(win, "控制中心", 16, True, "#1C1C1E", "#F5F6F8").pack(anchor="w", padx=18, pady=(16, 8))
        card = app._card(win)
        card.pack(fill="x", padx=18)
        addr_row = app._masked_address_row(card, format_host_port(self.host, self.port), "#FFFFFF", "远端地址")
        addr_row.pack(fill="x", padx=14, pady=(12, 6))
        app._label(card, f"{self.host_name} · {self._mode_badge.cget('text')}", 10, False, "#7C8494", "#FFFFFF").pack(anchor="w", padx=14, pady=(0, 12))

        def section(title):
            app._label(win, title, 11, True, "#1C1C1E", "#F5F6F8").pack(anchor="w", padx=18, pady=(14, 6))
        section("显示与缩放")
        row = tk.Frame(win, bg="#F5F6F8")
        row.pack(fill="x", padx=18)
        app._button(row, "全屏 / 退出", self._toggle_fullscreen, small=True).pack(side="left")
        app._button(row, "适应窗口", lambda: self._set_fit(True), small=True).pack(side="left", padx=(6, 0))
        app._button(row, "100%", lambda: (self._set_fit(False), setattr(self, "_zoom", 1.0), self._redraw()), small=True).pack(side="left", padx=(6, 0))
        app._button(row, "放大", self._zoom_in, small=True).pack(side="left", padx=(6, 0))
        app._button(row, "缩小", self._zoom_out, small=True).pack(side="left", padx=(6, 0))

        section("画质与帧率")
        form = tk.Frame(win, bg="#F5F6F8")
        form.pack(fill="x", padx=18)
        fps_var = tk.StringVar(value=str(self.cfg.get("fps", DEFAULT_FPS)))
        quality_var = tk.StringVar(value=str(self.cfg.get("quality", "high")))
        codec_var = tk.StringVar(value=str(self.cfg.get("codec", "jpeg")))
        for label, var, values in (("刷新率", fps_var, [str(x) for x in FPS_OPTIONS]), ("画质", quality_var, ["low", "medium", "high", "ultra", "original"]), ("编码", codec_var, ["jpeg", "h264", "hevc"])):
            app._label(form, label, 10, False, "#7C8494", "#F5F6F8").pack(side="left")
            box = ttk.Combobox(form, textvariable=var, values=values, state="readonly", width=10)
            box.pack(side="left", padx=(6, 10))
            box.bind("<<ComboboxSelected>>", lambda _e, k=var, tag=label: self._apply_video_setting(tag, k.get()))
        app._label(win, "全屏使用 F11 或控制中心按钮；全屏后顶栏仍保留。", 9, False, "#8E8E93", "#F5F6F8").pack(anchor="w", padx=18, pady=(6, 0))

        section("文件与剪贴板")
        row2 = tk.Frame(win, bg="#F5F6F8")
        row2.pack(fill="x", padx=18)
        app._button(row2, "发送文件", self._pick_files, primary=True, small=True).pack(side="left")
        app._button(row2, "远程文件", self._open_remote_files, small=True).pack(side="left", padx=(6, 0))
        app._button(row2, "发送剪贴板", self._send_clipboard, small=True).pack(side="left", padx=(6, 0))

    def _zoom_in(self):
        self._fit = False
        self._zoom = min(4.0, self._zoom * 1.25)
        self._redraw()

    def _zoom_out(self):
        self._fit = False
        self._zoom = max(0.25, self._zoom / 1.25)
        self._redraw()

    def _apply_video_setting(self, label, value):
        if not self.client:
            return
        if label == "刷新率":
            try:
                self.client.set_fps(int(value))
            except Exception:
                pass
        elif label == "画质":
            self.client.set_video(quality=value)
        elif label == "编码":
            self.client.set_video(codec=value)

    def _pick_files(self):
        paths = filedialog.askopenfilenames(parent=self, title="选择要发送到远端的文件")
        if paths and self.client:
            self.client.send_files(list(paths))

    def _send_clipboard(self):
        try:
            text = self.app.root.clipboard_get()
        except Exception:
            text = ""
        if text and self.client:
            self.client.send_clipboard(text)
            self.stats_label.configure(text="已发送剪贴板")

    def _poll_clipboard(self):
        if self._closed:
            return
        if self._mode == "control" and self.client and not self._setting_clipboard:
            try:
                text = self.app.root.clipboard_get()
            except Exception:
                text = ""
            if text and text != self._last_clipboard:
                self._last_clipboard = text
                self.client.send_clipboard(text)
        self.after(700, self._poll_clipboard)

    def _open_remote_files(self):
        if self._remote_files is not None and self._remote_files.winfo_exists():
            self._remote_files.lift()
            return
        win = tk.Toplevel(self)
        win.title("远程文件")
        win.geometry("520x420")
        win.configure(bg="#F5F6F8")
        self._remote_files = win
        self.app._label(win, "远程文件", 16, True, "#1C1C1E", "#F5F6F8").pack(anchor="w", padx=16, pady=(14, 6))
        row = tk.Frame(win, bg="#F5F6F8")
        row.pack(fill="x", padx=16)
        self._remote_path_var = tk.StringVar(value="")
        tk.Entry(row, textvariable=self._remote_path_var, bg="#FFFFFF", relief="flat").pack(side="left", fill="x", expand=True, ipady=5)
        self.app._button(row, "列出", lambda: self.client and self.client.list_files(self._remote_path_var.get().strip()), small=True).pack(side="left", padx=(6, 0))
        self.app._button(row, "下载", self._download_selected_file, primary=True, small=True).pack(side="left", padx=(6, 0))
        self._file_listbox = tk.Listbox(win, bg="#FFFFFF", fg="#1C1C1E", relief="flat", activestyle="none", font=("PingFang SC", 11))
        self._file_listbox.pack(fill="both", expand=True, padx=16, pady=12)
        self._file_listbox.bind("<Double-Button-1>", lambda _e: self._open_selected_file())
        if self.client:
            self.client.list_files("")

    def _download_selected_file(self):
        if self._file_listbox is None or self.client is None:
            return
        selection = self._file_listbox.curselection()
        if not selection:
            return
        idx = int(selection[0])
        item = self._file_entries[idx] if hasattr(self, "_file_entries") and idx < len(self._file_entries) else None
        if item and not item.get("is_dir"):
            self.client.download_file(item.get("path", ""))

    def _open_selected_file(self):
        if self._file_listbox is None or self.client is None:
            return
        selection = self._file_listbox.curselection()
        if not selection:
            return
        idx = int(selection[0])
        item = self._file_entries[idx] if hasattr(self, "_file_entries") and idx < len(self._file_entries) else None
        if item and item.get("is_dir"):
            self._remote_path_var.set(item.get("path", ""))
            self.client.list_files(item.get("path", ""))
        elif item:
            self.client.download_file(item.get("path", ""))

    def _show_file_list(self, payload):
        if self._feed_list_widget_ready(payload):
            pass

    def _feed_list_widget_ready(self, payload):
        if self._file_listbox is None or not self._file_listbox.winfo_exists():
            return False
        self._file_listbox.delete(0, tk.END)
        self._file_entries = list(payload.get("entries") or [])
        self._remote_path_var.set(str(payload.get("path") or ""))
        if payload.get("error"):
            self._file_listbox.insert(tk.END, f"错误：{payload.get('error')}")
            return True
        for item in self._file_entries:
            prefix = "[目录] " if item.get("is_dir") else ""
            size = "" if item.get("is_dir") else f"  {int(item.get('size') or 0)} B"
            self._file_listbox.insert(tk.END, f"{prefix}{item.get('name', '')}{size}")
        return True

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            if self.client is not None:
                self.client.disconnect()
        except Exception:
            pass
        try:
            if self in self.app.viewers:
                self.app.viewers.remove(self)
        except Exception:
            pass
        try:
            if self._control_center is not None and self._control_center.winfo_exists():
                self._control_center.destroy()
            if self._remote_files is not None and self._remote_files.winfo_exists():
                self._remote_files.destroy()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


def main():
    root = tk.Tk()
    MacApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
