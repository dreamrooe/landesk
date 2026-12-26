"""Main Tkinter window for LanDesk on Windows."""

from __future__ import annotations

import os
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
import webbrowser
from tkinter import messagebox, simpledialog, ttk
from typing import Optional

from PIL import Image, ImageTk

from . import ui_theme as T
from .client import RemoteClient
from .config import host_name, load_config, logs_dir, receive_dir, recordings_dir, save_config
from .discovery import discover_hosts
from .host_server import HostServer
from .protocol import (
    CODECS,
    DEFAULT_FPS,
    DEFAULT_PERMISSIONS,
    DEFAULT_PORT,
    QUALITY_PRESETS,
    RESOLUTION_PRESETS,
    VERSION,
    normalize_codec,
    normalize_color_mode,
    normalize_fps,
    normalize_mode,
    normalize_permissions,
    normalize_quality,
    normalize_resolution,
)
from .security import (
    PrivacyScreen,
    generate_totp_secret,
    make_connection_uri,
    make_qr_png,
    set_autostart,
    totp_code,
)
from .ui_viewer import ViewerWindow
from .winapi import get_local_ips, set_clipboard_text


def _format_size(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} GB"


def resource_path(relative: str) -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, relative)
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), relative)


class LanDeskApp:
    def __init__(self, root: tk.Tk, bind_host: Optional[str] = None, enable_discovery: bool = True):
        self.root = root
        self.cfg = load_config()
        self.host_name = host_name()
        self._bind_host = bind_host
        self._enable_discovery = enable_discovery
        self.icon_path = resource_path(os.path.join("assets", "landesk.ico"))
        if not os.path.exists(self.icon_path):
            self.icon_path = None

        self.server: Optional[HostServer] = None
        self.client: Optional[RemoteClient] = None
        self.viewer: Optional[ViewerWindow] = None
        self.host_running = False
        self._connecting = False
        self._closing = False
        self._clients_snapshot: list[dict] = []
        self._host_status = {"fps": 0, "target_fps": DEFAULT_FPS, "quality": 90, "clients": 0, "controller": "", "kbps": 0}
        self._discovered: list[dict] = []
        self._self_filter = (self.host_name, int(self.cfg.get("port", DEFAULT_PORT)))
        self._host_events: queue.Queue = queue.Queue()
        self._client_events: queue.Queue = queue.Queue()
        self._discovery_queue: queue.Queue = queue.Queue()
        self._discovery_stop = threading.Event()
        self._discovery_wake = threading.Event()
        self._privacy = PrivacyScreen(root)
        self._host_chat_window = None
        self._host_chat_text = None
        self._host_chat_entry = None
        self._host_terminal_window = None
        self._host_terminal_text = None
        self._recent_hosts: list[dict] = []

        self._setup_window()
        self._build_ui()
        self._refresh_host_ui()
        self._update_addr_label()
        self._on_mode_change(save=False)
        self._poll_events()

        self._discovery_thread: Optional[threading.Thread] = None
        if self._enable_discovery:
            self._discovery_thread = threading.Thread(target=self._discovery_loop, name="LanDeskDiscoveryScan", daemon=True)
            self._discovery_thread.start()
        else:
            self.discovery_status_label.configure(text="未发现电脑，可手动输入 IP 或点击刷新。", fg=T.MUTED)

    # ----------------------------------------------------------------- window
    def _setup_window(self) -> None:
        self.root.title("LanDesk · 局域网远程桌面")
        self.root.configure(bg=T.BG)
        self.root.minsize(980, 740)
        self.center_window(self.root, 1080, 830)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if self.icon_path:
            try:
                self.root.iconbitmap(self.icon_path)
            except tk.TclError:
                pass

    def center_window(self, win: tk.Misc, width: int, height: int) -> None:
        try:
            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            x = max(0, (sw - width) // 2)
            y = max(0, (sh - height) // 2 - 20)
            win.geometry(f"{width}x{height}+{x}+{y}")
        except tk.TclError:
            pass

    # --------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg=T.BG)
        header.pack(fill="x", padx=20, pady=(14, 10))
        left = tk.Frame(header, bg=T.BG)
        left.pack(side="left")
        title_row = tk.Frame(left, bg=T.BG)
        title_row.pack(anchor="w")
        tk.Label(title_row, text="LanDesk", font=T.font(20, "bold"), fg=T.ACCENT, bg=T.BG).pack(side="left")
        tk.Label(title_row, text=" 局域网远程桌面", font=T.font(16, "bold"), fg=T.TEXT, bg=T.BG).pack(side="left", pady=(4, 0))
        tk.Label(
            left,
            text="Windows 被控 / 控制 / 仅观看  ·  Android / iOS 控制端  ·  仅限局域网",
            font=T.font(9),
            fg=T.MUTED,
            bg=T.BG,
        ).pack(anchor="w", pady=(2, 0))
        self.header_pill = T.make_pill(header, "被控未开启", fg=T.MUTED, bg="#1B2B42")
        self.header_pill.pack(side="right", pady=6)

        footer = tk.Label(
            self.root,
            text=f"LanDesk v{VERSION} · 数据仅在局域网内传输 · 手机端仅作为控制端，不能被控",
            font=T.font(9),
            fg="#64748B",
            bg=T.BG,
        )
        footer.pack(side="bottom", fill="x", padx=20, pady=(0, 10))

        main = tk.Frame(self.root, bg=T.BG)
        main.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        main.grid_columnconfigure(0, weight=1, uniform="col")
        main.grid_columnconfigure(1, weight=1, uniform="col")
        main.grid_rowconfigure(0, weight=1)

        host_card = T.make_card(main)
        host_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        connect_card = T.make_card(main)
        connect_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self._build_host_card(host_card)
        self._build_connect_card(connect_card)

    def _build_host_card(self, card: tk.Frame) -> None:
        body = tk.Frame(card, bg=T.CARD)
        body.pack(fill="both", expand=True, padx=18, pady=16)

        title_row = tk.Frame(body, bg=T.CARD)
        title_row.pack(fill="x")
        T.make_label(title_row, "本机被控端", size=13, weight="bold").pack(side="left")
        T.make_button(title_row, "安全与高级设置", self._open_host_settings, kind="secondary", small=True).pack(side="right")
        T.make_label(title_row, "仅限局域网", size=9, fg=T.MUTED).pack(side="right", padx=(0, 8))

        status_row = tk.Frame(body, bg=T.CARD)
        status_row.pack(fill="x", pady=(12, 10))
        self.host_status_label = T.make_label(status_row, "未开启", size=12, weight="bold", fg=T.MUTED)
        self.host_status_label.pack(side="left")
        self.host_toggle_btn = T.make_button(status_row, "开启被控", self._on_host_toggle, kind="success")
        self.host_toggle_btn.pack(side="right")

        info = tk.Frame(body, bg=T.CARD)
        info.pack(fill="x")
        info.grid_columnconfigure(1, weight=1)

        T.make_label(info, "本机名称", size=9, fg=T.MUTED).grid(row=0, column=0, sticky="w", pady=4)
        T.make_label(info, self.host_name, size=10, weight="bold").grid(row=0, column=1, sticky="w", padx=(12, 0), pady=4)

        T.make_label(info, "局域网地址", size=9, fg=T.MUTED).grid(row=1, column=0, sticky="nw", pady=4)
        addr_row = tk.Frame(info, bg=T.CARD)
        addr_row.grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=4)
        self.addr_label = T.make_label(addr_row, "", size=10, weight="bold", fg=T.ACCENT, justify="left")
        self.addr_label.pack(side="left", anchor="w")
        self.copy_addr_btn = T.make_button(addr_row, "复制", self._on_copy_addr, kind="ghost", small=True)
        self.copy_addr_btn.pack(side="right", anchor="n")

        T.make_label(info, "服务端口", size=9, fg=T.MUTED).grid(row=2, column=0, sticky="w", pady=4)
        port_row = tk.Frame(info, bg=T.CARD)
        port_row.grid(row=2, column=1, sticky="w", padx=(12, 0), pady=4)
        self.host_port_var = tk.StringVar(value=str(self.cfg.get("port", DEFAULT_PORT)))
        self.host_port_entry = T.make_entry(port_row, self.host_port_var, width=7)
        self.host_port_entry.pack(side="left", ipady=4)
        T.make_label(port_row, "修改端口需先停止被控", size=9, fg=T.MUTED).pack(side="left", padx=(8, 0))
        self.host_port_var.trace_add("write", lambda *_: self._update_addr_label())

        T.make_label(info, "访问方式", size=9, fg=T.MUTED).grid(row=3, column=0, sticky="w", pady=4)
        T.make_label(info, "无需密码，局域网内直接连接", size=10, weight="bold").grid(row=3, column=1, sticky="w", padx=(12, 0), pady=4)

        self.allow_control_var = tk.BooleanVar(value=bool(self.cfg.get("allow_control", True)))
        allow_row = tk.Frame(body, bg=T.CARD)
        allow_row.pack(fill="x", pady=(10, 0))
        tk.Checkbutton(
            allow_row,
            text="允许控制端操作鼠标键盘",
            variable=self.allow_control_var,
            command=self._on_allow_control_toggle,
            bg=T.CARD,
            fg=T.TEXT,
            activebackground=T.CARD,
            activeforeground=T.TEXT,
            selectcolor=T.FIELD,
            highlightthickness=0,
            bd=0,
            font=T.font(10),
            cursor="hand2",
        ).pack(anchor="w")
        T.make_label(allow_row, "关闭后，所有已连接和新建连接都会被强制降为仅观看。", size=9, fg=T.MUTED).pack(anchor="w", padx=(24, 0))
        self.host_note_label = T.make_label(body, "", size=9, fg=T.ACCENT)
        self.host_note_label.pack(anchor="w", pady=(4, 0))

        tk.Frame(body, bg=T.BORDER, height=1).pack(fill="x", pady=(8, 10))

        clients_title = tk.Frame(body, bg=T.CARD)
        clients_title.pack(fill="x")
        T.make_label(clients_title, "已连接设备", size=11, weight="bold").pack(side="left")
        self.clients_count_label = T.make_label(clients_title, "0 台", size=9, fg=T.MUTED)
        self.clients_count_label.pack(side="left", padx=(8, 0))

        self.clients_list = tk.Listbox(
            body,
            height=4,
            bg=T.FIELD,
            fg=T.TEXT,
            selectbackground=T.ACCENT_DARK,
            selectforeground=T.WHITE,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.BORDER,
            relief="flat",
            bd=0,
            font=T.font(9),
            activestyle="none",
            exportselection=False,
        )
        self.clients_list.pack(fill="x", pady=(6, 0))
        self.clients_empty_label = T.make_label(body, "暂无设备连接", size=9, fg="#64748B")
        self.clients_empty_label.pack(anchor="w", pady=(4, 0))

        client_btns = tk.Frame(body, bg=T.CARD)
        client_btns.pack(fill="x", pady=(8, 0))
        self.kick_btn = T.make_button(client_btns, "断开所选", self._on_disconnect_selected, kind="danger", small=True)
        self.kick_btn.pack(side="left")
        self.kick_all_btn = T.make_button(client_btns, "全部断开", self._on_disconnect_all, kind="ghost", small=True)
        self.kick_all_btn.pack(side="left", padx=(6, 0))
        T.make_button(client_btns, "聊天", self._open_host_chat, kind="secondary", small=True).pack(side="left", padx=(6, 0))
        T.make_button(client_btns, "终端记录", self._open_host_terminal, kind="secondary", small=True).pack(side="left", padx=(6, 0))
        self.open_receive_btn = T.make_button(
            client_btns, "打开接收文件夹", self._on_open_receive_folder, kind="secondary", small=True
        )
        self.open_receive_btn.pack(side="right")

        self.receive_label = T.make_label(
            body,
            f"文件接收目录：{receive_dir()}",
            size=9,
            fg=T.MUTED,
            wraplength=430,
            justify="left",
        )
        self.receive_label.pack(anchor="w", pady=(8, 0))

        T.make_label(
            body,
            "同一时间仅允许一个控制端，其余自动降为仅观看。剪贴板自动双向同步；文件保存到上面的接收目录。刷新率由控制端选择（默认 120 fps，可选 60–240 fps）；带宽不足时自动降低码率并跳帧，分辨率保持不变。",
            size=9,
            fg=T.MUTED,
            wraplength=430,
            justify="left",
        ).pack(anchor="w", pady=(6, 0))

    def _build_connect_card(self, card: tk.Frame) -> None:
        body = tk.Frame(card, bg=T.CARD)
        body.pack(fill="both", expand=True, padx=18, pady=16)

        title_row = tk.Frame(body, bg=T.CARD)
        title_row.pack(fill="x")
        T.make_label(title_row, "连接其他电脑", size=13, weight="bold").pack(side="left")
        T.make_button(title_row, "刷新", self._on_refresh, kind="secondary", small=True).pack(side="right")
        T.make_button(title_row, "连接设置", self._open_client_settings, kind="secondary", small=True).pack(side="right", padx=(0, 6))

        T.make_label(body, "发现的电脑", size=9, fg=T.MUTED).pack(anchor="w", pady=(12, 4))
        self.hosts_list = tk.Listbox(
            body,
            height=5,
            bg=T.FIELD,
            fg=T.TEXT,
            selectbackground=T.ACCENT_DARK,
            selectforeground=T.WHITE,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.BORDER,
            relief="flat",
            bd=0,
            font=T.font(9),
            activestyle="none",
            exportselection=False,
        )
        self.hosts_list.pack(fill="x")
        self.hosts_list.bind("<<ListboxSelect>>", self._on_host_select)
        self.hosts_list.bind("<Double-Button-1>", self._on_host_double_click)
        self.discovery_status_label = T.make_label(body, "正在搜索局域网内的电脑…", size=9, fg=T.MUTED)
        self.discovery_status_label.pack(anchor="w", pady=(4, 0))

        recent_row = tk.Frame(body, bg=T.CARD)
        recent_row.pack(fill="x", pady=(8, 0))
        T.make_label(recent_row, "最近 / 收藏", size=9, fg=T.MUTED).pack(side="left")
        self.recent_var = tk.StringVar(value="（暂无）")
        self.recent_menu = tk.OptionMenu(recent_row, self.recent_var, "（暂无）", command=self._on_recent_select)
        self.recent_menu.configure(
            bg=T.FIELD, fg=T.TEXT, activebackground=T.CARD_ALT, activeforeground=T.TEXT,
            highlightthickness=1, highlightbackground=T.BORDER, highlightcolor=T.ACCENT,
            relief="flat", bd=0, font=T.font(9), width=24, cursor="hand2",
        )
        self.recent_menu["menu"].configure(bg=T.FIELD, fg=T.TEXT, activebackground=T.ACCENT_DARK, activeforeground=T.WHITE, font=T.font(9))
        self.recent_menu.pack(side="left", padx=(8, 0))
        T.make_button(recent_row, "收藏当前", self._on_toggle_favorite, kind="ghost", small=True).pack(side="right")
        self._refresh_recent_menu()

        form = tk.Frame(body, bg=T.CARD)
        form.pack(fill="x", pady=(10, 0))
        form.grid_columnconfigure(1, weight=1)

        T.make_label(form, "IP 地址", size=9, fg=T.MUTED).grid(row=0, column=0, sticky="w", pady=4)
        ip_row = tk.Frame(form, bg=T.CARD)
        ip_row.grid(row=0, column=1, sticky="ew", padx=(12, 0), pady=4)
        self.ip_var = tk.StringVar(value=str(self.cfg.get("last_host", "")))
        self.ip_entry = T.make_entry(ip_row, self.ip_var, width=18)
        self.ip_entry.pack(side="left", fill="x", expand=True, ipady=4)
        T.make_label(ip_row, "端口", size=9, fg=T.MUTED).pack(side="left", padx=(10, 4))
        self.port_var = tk.StringVar(value=str(self.cfg.get("last_port", DEFAULT_PORT)))
        self.port_entry = T.make_entry(ip_row, self.port_var, width=7)
        self.port_entry.pack(side="left", ipady=4)

        T.make_label(form, "连接模式", size=9, fg=T.MUTED).grid(row=1, column=0, sticky="nw", pady=6)
        mode_box = tk.Frame(form, bg=T.CARD)
        mode_box.grid(row=1, column=1, sticky="w", padx=(12, 0), pady=6)
        self.mode_var = tk.StringVar(value=normalize_mode(self.cfg.get("last_mode", "control")))
        for text, value in (("控制模式", "control"), ("仅观看模式", "view")):
            tk.Radiobutton(
                mode_box,
                text=text,
                value=value,
                variable=self.mode_var,
                command=self._on_mode_change,
                bg=T.CARD,
                fg=T.TEXT,
                activebackground=T.CARD,
                activeforeground=T.TEXT,
                selectcolor=T.FIELD,
                highlightthickness=0,
                bd=0,
                font=T.font(10),
                cursor="hand2",
            ).pack(side="left", padx=(0, 14))
        self.mode_desc_label = T.make_label(form, "", size=9, fg=T.MUTED, wraplength=390, justify="left")
        self.mode_desc_label.grid(row=2, column=1, sticky="w", padx=(12, 0), pady=(0, 4))

        self.connect_btn = T.make_button(body, "连接", self._on_connect, kind="primary")
        self.connect_btn.pack(fill="x", pady=(12, 0), ipady=3)
        self.connect_status_label = T.make_label(body, "", size=9, fg=T.MUTED, wraplength=430, justify="left")
        self.connect_status_label.pack(anchor="w", pady=(6, 0))

        T.make_label(
            body,
            "安卓 / iOS 设备安装后，同样输入这里显示的 IP 和端口连接；手机端只能作为控制端，不能被控。",
            size=9,
            fg=T.MUTED,
            wraplength=430,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))

    # ------------------------------------------------------------- host actions
    def _update_addr_label(self) -> None:
        ips = get_local_ips()
        port_text = self.host_port_var.get().strip()
        try:
            port = int(port_text)
            if not (1 <= port <= 65535):
                port = DEFAULT_PORT
        except ValueError:
            port = DEFAULT_PORT
        display_name = str(self.cfg.get("device_alias") or "").strip() or self.host_name
        self._self_filter = (display_name, port)
        if ips:
            self.addr_label.configure(text="\n".join(f"{ip}:{port}" for ip in ips))
        else:
            self.addr_label.configure(text="未检测到局域网 IP")
        if not self.host_running:
            self.cfg["port"] = port
            save_config(self.cfg)

    def _set_host_note(self, text: str, fg: str = T.ACCENT) -> None:
        self.host_note_label.configure(text=text, fg=fg)

    def _refresh_host_ui(self) -> None:
        if self.host_running:
            T.set_button_enabled(self.host_toggle_btn, True, "danger")
            self.host_toggle_btn.configure(text="停止被控")
            self.host_port_entry.configure(state="disabled")
        else:
            T.set_button_enabled(self.host_toggle_btn, True, "success")
            self.host_toggle_btn.configure(text="开启被控")
            self.host_port_entry.configure(state="normal")
        self._refresh_host_status()
        self._refresh_clients_ui()

    def _refresh_host_status(self) -> None:
        if not self.host_running:
            self.host_status_label.configure(text="未开启", fg=T.MUTED)
            self.header_pill.configure(text="被控未开启", fg=T.MUTED, bg="#1B2B42")
            return
        clients = len(self._clients_snapshot)
        controller = self._host_status.get("controller") or ""
        fps = float(self._host_status.get("fps") or 0)
        quality = int(self._host_status.get("quality") or 100)
        quality_text = f" · 画质 {quality}%" if quality < 100 else ""
        if clients == 0:
            self.host_status_label.configure(text="已开启 · 等待连接", fg=T.ACCENT)
            self.header_pill.configure(text="被控中 · 等待连接", fg=T.ACCENT, bg="#0E2A3D")
        elif controller:
            self.host_status_label.configure(text=f"正在被控 · {clients} 个连接 · {fps:.0f} fps{quality_text}", fg=T.GREEN)
            self.header_pill.configure(text=f"正在被控 · {clients} 个连接", fg="#052E16", bg=T.GREEN)
        else:
            self.host_status_label.configure(text=f"正在观看 · {clients} 个连接 · {fps:.0f} fps{quality_text}", fg=T.BLUE)
            self.header_pill.configure(text=f"正在观看 · {clients} 个连接", fg="#0B2233", bg=T.BLUE)

    def _refresh_clients_ui(self) -> None:
        snapshot = self._clients_snapshot
        selected = self.clients_list.curselection()
        selected_index = selected[0] if selected else None
        self.clients_list.delete(0, tk.END)
        for client in snapshot:
            if client["mode"] == "control":
                mode_text = "控制中"
            elif client.get("requested_mode") == "control" and client.get("reason"):
                reason = client["reason"]
                if "其他控制端" in reason:
                    mode_text = "仅观看·他人控制中"
                elif "关闭控制" in reason:
                    mode_text = "仅观看·被控端限制"
                else:
                    mode_text = "仅观看"
            else:
                mode_text = "仅观看"
            client_fps = client.get("fps", DEFAULT_FPS)
            self.clients_list.insert(tk.END, f"{client['name']}  ·  {client['ip']}  ·  {mode_text}  ·  {client_fps} fps")
        if selected_index is not None and selected_index < len(snapshot):
            self.clients_list.selection_set(selected_index)
        self.clients_count_label.configure(text=f"{len(snapshot)} 台")
        if snapshot:
            self.clients_empty_label.pack_forget()
        else:
            if not self.clients_empty_label.winfo_ismapped():
                self.clients_empty_label.pack(anchor="w", pady=(4, 0), after=self.clients_list)
        has_clients = bool(snapshot)
        T.set_button_enabled(self.kick_btn, has_clients, "danger")
        T.set_button_enabled(self.kick_all_btn, has_clients, "ghost")
        self._refresh_host_status()

    def _on_host_toggle(self) -> None:
        if self.host_running:
            self._stop_host()
        else:
            self._start_host()

    def _start_host(self) -> None:
        port_text = self.host_port_var.get().strip()
        try:
            port = int(port_text)
        except ValueError:
            messagebox.showwarning("端口无效", "服务端口必须是 1-65535 的数字。", parent=self.root)
            return
        if not (1 <= port <= 65535):
            messagebox.showwarning("端口无效", "服务端口必须是 1-65535 的数字。", parent=self.root)
            return
        self.cfg["port"] = port
        self.cfg["fps"] = DEFAULT_FPS
        self.cfg["allow_control"] = bool(self.allow_control_var.get())
        save_config(self.cfg)
        display_name = str(self.cfg.get("device_alias") or "").strip() or self.host_name
        self._self_filter = (display_name, port)
        config = dict(self.cfg)
        config.update({
            "port": port,
            "fps": DEFAULT_FPS,
            "allow_control": bool(self.allow_control_var.get()),
            "host_name": display_name,
            "permissions": normalize_permissions(self.cfg.get("permissions")),
        })
        server = HostServer(
            config,
            on_clients_changed=lambda snapshot: self._host_events.put(("clients", snapshot)),
            on_status=lambda status: self._host_events.put(("status", status)),
            on_file_received=lambda info: self._host_events.put(("file", info)),
            on_file_batch=lambda summary: self._host_events.put(("file_batch", summary)),
            on_approval_request=lambda req: self._host_events.put(("approval", req)),
            on_chat=lambda payload: self._host_events.put(("chat", payload)),
            on_annotation=lambda payload: self._host_events.put(("annotation", payload)),
            on_terminal=lambda payload: self._host_events.put(("terminal", payload)),
            on_power=lambda payload: self._host_events.put(("power", payload)),
            enable_discovery=self._enable_discovery,
            bind_host=self._bind_host or "0.0.0.0",
            receive_root=receive_dir(),
        )
        try:
            server.start()
        except Exception as exc:
            messagebox.showerror("无法开启被控", str(exc), parent=self.root)
            return
        self.server = server
        self.host_running = True
        self._clients_snapshot = []
        self._host_status = {"fps": 0, "target_fps": DEFAULT_FPS, "quality": 90, "clients": 0, "controller": "", "kbps": 0}
        self._refresh_host_ui()
        self._set_host_note("被控已开启。若其他设备连不上，请在 Windows 防火墙中允许 LanDesk 访问专用网络。", T.GREEN)
        self._discovery_wake.set()

    def _stop_host(self) -> None:
        server = self.server
        self.server = None
        self.host_running = False
        self._clients_snapshot = []
        self._host_status = {"fps": 0, "target_fps": DEFAULT_FPS, "quality": 90, "clients": 0, "controller": "", "kbps": 0}
        if server is not None:
            try:
                server.stop()
            except Exception:
                pass
        try:
            self._privacy.hide()
        except Exception:
            pass
        self._refresh_host_ui()
        self._set_host_note("被控已停止。", T.MUTED)

    def _on_allow_control_toggle(self) -> None:
        allow = bool(self.allow_control_var.get())
        self.cfg["allow_control"] = allow
        save_config(self.cfg)
        if self.server is not None:
            self.server.set_allow_control(allow)
        if allow:
            self._set_host_note("已允许控制端操作鼠标键盘。", T.GREEN)
        else:
            self._set_host_note("已关闭控制权限，所有连接强制仅观看。", T.AMBER)

    def _on_copy_addr(self) -> None:
        text = self.addr_label.cget("text")
        if text and "未检测到" not in text:
            if set_clipboard_text(text):
                self._set_host_note("已复制局域网地址。", T.ACCENT)
            else:
                self._set_host_note("复制失败，请手动记录地址。", T.RED)

    def _on_disconnect_selected(self) -> None:
        if self.server is None or not self._clients_snapshot:
            return
        selection = self.clients_list.curselection()
        if not selection:
            messagebox.showinfo("提示", "请先在列表中选择要断开的设备。", parent=self.root)
            return
        index = selection[0]
        if 0 <= index < len(self._clients_snapshot):
            self.server.disconnect_client(self._clients_snapshot[index]["id"])

    def _on_disconnect_all(self) -> None:
        if self.server is not None and self._clients_snapshot:
            self.server.disconnect_all()

    def _update_privacy_overlay(self, has_clients: bool) -> None:
        try:
            if self.host_running and has_clients and self.cfg.get("privacy_screen", False):
                self._privacy.show()
            else:
                self._privacy.hide()
        except Exception:
            pass

    def _on_open_receive_folder(self) -> None:
        path = receive_dir()
        try:
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path))
        except Exception as exc:
            messagebox.showinfo("接收目录", f"无法打开接收目录：{exc}\n\n路径：{path}", parent=self.root)

    # ---------------------------------------------------------- connect actions
    def _on_mode_change(self, save: bool = True) -> None:
        mode = normalize_mode(self.mode_var.get())
        if mode == "control":
            text = "可操作远端鼠标键盘、拖拽发送文件，剪贴板自动双向同步；若已有其他控制端，会自动降为仅观看。"
        else:
            text = "只接收远端画面和剪贴板，不向远端发送任何鼠标、键盘、文件或剪贴板操作。"
        self.mode_desc_label.configure(text=text)
        if save:
            self.cfg["last_mode"] = mode
            save_config(self.cfg)

    def _on_refresh(self) -> None:
        self.discovery_status_label.configure(text="正在搜索局域网内的电脑…", fg=T.ACCENT)
        self._discovery_wake.set()

    def _on_host_select(self, _event=None) -> None:
        selection = self.hosts_list.curselection()
        if not selection:
            return
        index = selection[0]
        if 0 <= index < len(self._discovered):
            host = self._discovered[index]
            self.ip_var.set(host["ip"])
            self.port_var.set(str(host["port"]))
            self._set_connect_status(f"已选择 {host['name']}，点击连接即可。", T.ACCENT)

    def _on_host_double_click(self, _event=None) -> None:
        self._on_host_select()
        self._on_connect()

    def _set_connect_status(self, text: str, fg: str = T.MUTED) -> None:
        self.connect_status_label.configure(text=text, fg=fg)

    def _set_connect_enabled(self, enabled: bool, text: str = "连接") -> None:
        self.connect_btn.configure(text=text)
        T.set_button_enabled(self.connect_btn, enabled, "primary")

    def _on_connect(self) -> None:
        if self._connecting or self.viewer is not None:
            return
        ip = self.ip_var.get().strip()
        port_text = self.port_var.get().strip()
        if not ip:
            self._set_connect_status("请输入电脑的 IP 地址，或从上方列表选择发现的电脑。", T.RED)
            return
        try:
            port = int(port_text)
        except ValueError:
            self._set_connect_status("端口必须是 1-65535 的数字。", T.RED)
            return
        if not (1 <= port <= 65535):
            self._set_connect_status("端口必须是 1-65535 的数字。", T.RED)
            return
        mode = normalize_mode(self.mode_var.get())
        fps = normalize_fps(self.cfg.get("last_fps", DEFAULT_FPS), DEFAULT_FPS)
        self.cfg["last_host"] = ip
        self.cfg["last_port"] = port
        self.cfg["last_mode"] = mode
        self._record_history(ip, port)
        save_config(self.cfg)
        self._connecting = True
        self._set_connect_enabled(False, "正在连接…")
        self._set_connect_status(f"正在连接 {ip}:{port}…", T.ACCENT)
        client = RemoteClient(
            on_frame=self._on_client_frame,
            on_image=self._on_client_image,
            on_state=lambda state, message: self._client_events.put(("state", state, message)),
            on_stats=lambda fps, kbps: self._client_events.put(("stats", fps, kbps)),
            on_clipboard=lambda text: self._client_events.put(("clipboard", text)),
            on_toast=lambda text: self._client_events.put(("toast", text)),
            on_mode_changed=lambda mode, reason: self._client_events.put(("mode_changed", mode, reason)),
            on_file_event=lambda event, payload: self._client_events.put(("file", event, payload)),
            on_clipboard_image=lambda data: self._client_events.put(("clipboard_image", data)),
            on_chat=lambda payload: self._client_events.put(("chat", payload)),
            on_annotation=lambda payload: self._client_events.put(("annotation", payload)),
            on_terminal=lambda payload: self._client_events.put(("terminal", payload)),
            on_power=lambda payload: self._client_events.put(("power", payload)),
            on_wol=lambda payload: self._client_events.put(("wol", payload)),
            on_video_changed=lambda payload: self._client_events.put(("video_changed", payload)),
            on_monitor_changed=lambda monitor: self._client_events.put(("monitor_changed", monitor)),
            on_audio_changed=lambda enabled: self._client_events.put(("audio_changed", enabled)),
            on_mic_changed=lambda enabled: self._client_events.put(("mic_changed", enabled)),
            on_file_list=lambda payload: self._client_events.put(("file_list", payload)),
            on_latency=lambda ms: self._client_events.put(("latency", ms)),
            on_approval_pending=lambda message: self._client_events.put(("approval_pending", message)),
        )
        self.client = client
        threading.Thread(
            target=self._connect_worker,
            args=(client, ip, port, mode, fps),
            name="LanDeskConnect",
            daemon=True,
        ).start()

    def _connect_worker(self, client: RemoteClient, ip: str, port: int, mode: str, fps: int) -> None:
        try:
            cfg = self.cfg
            info = client.connect(
                ip,
                port,
                mode,
                self.host_name,
                timeout=70.0,
                fps=fps,
                password=str(cfg.get("password") or ""),
                totp=str(cfg.get("totp_code") or ""),
                tls=bool(cfg.get("tls", False)),
                fingerprint=str(cfg.get("fingerprint") or ""),
                codec=normalize_codec(cfg.get("codec"), "h264"),
                quality=normalize_quality(cfg.get("quality"), "high"),
                resolution=normalize_resolution(cfg.get("resolution"), "native"),
                color_mode=normalize_color_mode(cfg.get("color_mode"), "420"),
                hardware=bool(cfg.get("hardware", True)),
                bitrate_kbps=int(cfg.get("bitrate_kbps") or 0),
                monitor=int(cfg.get("monitor") or 0),
                audio=bool(cfg.get("audio", False)),
                mic=bool(cfg.get("mic", False)),
            )
            self._client_events.put(("connected", client, info))
        except Exception as exc:
            self._client_events.put(("connect_error", client, str(exc)))

    def _on_client_frame(self, jpeg: bytes, width: int, height: int, seq: int) -> None:
        viewer = self.viewer
        if viewer is not None:
            viewer.push_frame(jpeg, width, height, seq)

    def _on_client_image(self, image, width: int, height: int, seq: int) -> None:
        viewer = self.viewer
        if viewer is not None:
            viewer.push_image(image, width, height, seq)

    def on_viewer_closed(self, viewer: ViewerWindow) -> None:
        if self.viewer is not viewer:
            return
        self.viewer = None
        self.client = None
        self._connecting = False
        self._set_connect_enabled(True, "连接")
        self._set_connect_status("已断开连接。", T.MUTED)
        try:
            self.root.lift()
        except tk.TclError:
            pass

    # ------------------------------------------------------------- event pumps
    def _poll_events(self) -> None:
        if self._closing:
            return
        try:
            while True:
                kind, payload = self._host_events.get_nowait()
                if kind == "clients":
                    self._clients_snapshot = payload
                    self._refresh_clients_ui()
                    self._update_privacy_overlay(bool(payload))
                elif kind == "status":
                    self._host_status = payload
                    self._refresh_host_status()
                elif kind == "file":
                    info = payload if isinstance(payload, dict) else {}
                    name = str(info.get("name") or "")
                    if name:
                        self._set_host_note(f"已接收文件：{name}", T.GREEN)
                elif kind == "file_batch":
                    summary = payload if isinstance(payload, dict) else {}
                    count = int(summary.get("count") or 0)
                    total_size = int(summary.get("total_size") or 0)
                    if count > 0:
                        self._set_host_note(
                            f"已接收 {count} 个文件（{_format_size(total_size)}）到 {receive_dir()}",
                            T.GREEN,
                        )
                elif kind == "approval":
                    self._handle_host_approval(payload if isinstance(payload, dict) else {})
                elif kind == "chat":
                    self._append_host_chat(payload if isinstance(payload, dict) else {})
                elif kind == "annotation":
                    self._set_host_note("收到控制端批注。", T.ACCENT)
                elif kind == "terminal":
                    self._append_host_terminal(payload if isinstance(payload, dict) else {})
                elif kind == "power":
                    info = payload if isinstance(payload, dict) else {}
                    self._set_host_note(
                        f"控制端执行电源操作 {info.get('action', '')}：{'成功' if info.get('ok') else '失败'}",
                        T.AMBER if info.get("ok") else T.RED,
                    )
        except queue.Empty:
            pass
        try:
            while True:
                event = self._client_events.get_nowait()
                self._handle_client_event(event)
        except queue.Empty:
            pass
        try:
            while True:
                hosts = self._discovery_queue.get_nowait()
                self._handle_discovery_result(hosts)
        except queue.Empty:
            pass
        self.root.after(80, self._poll_events)

    def _handle_client_event(self, event: tuple) -> None:
        kind = event[0]
        if kind == "connected":
            _, client, info = event
            if client is not self.client:
                return
            self._connecting = False
            self.viewer = ViewerWindow(self, client, info)
            self._set_connect_enabled(False, "已连接")
            mode_text = "控制模式" if normalize_mode(info.get("mode")) == "control" else "仅观看模式"
            self._set_connect_status(f"已连接到 {info.get('host_name', '')}（{mode_text}）。", T.GREEN)
            try:
                self.viewer.win.lift()
                self.viewer.win.focus_force()
            except tk.TclError:
                pass
        elif kind == "connect_error":
            _, client, message = event
            if client is not self.client:
                return
            self._connecting = False
            self.client = None
            self._set_connect_enabled(True, "连接")
            self._set_connect_status(f"连接失败：{message}", T.RED)
        elif kind == "state":
            _, state, message = event
            if state == "closed" and self.viewer is not None:
                self.viewer.push_event("closed", message)
        elif kind == "stats":
            if self.viewer is not None:
                self.viewer.push_event("stats", event[1], event[2])
        elif kind == "clipboard":
            if self.viewer is not None:
                self.viewer.push_event("clipboard", event[1])
        elif kind == "toast":
            if self.viewer is not None:
                self.viewer.push_event("toast", event[1])
        elif kind == "mode_changed":
            if self.viewer is not None:
                self.viewer.push_event("mode_changed", event[1], event[2])
        elif kind == "file":
            if self.viewer is not None:
                self.viewer.push_event("file", event[1], event[2])
        elif kind == "clipboard_image":
            data = event[1]
            if self.viewer is not None:
                self.viewer.push_event("clipboard_image", data)
        elif kind in (
            "chat", "annotation", "terminal", "power", "wol", "video_changed",
            "monitor_changed", "audio_changed", "mic_changed", "file_list", "latency", "approval_pending",
        ):
            if self.viewer is not None:
                self.viewer.push_event(kind, event[1])

    def _discovery_loop(self) -> None:
        while not self._discovery_stop.is_set():
            try:
                hosts = discover_hosts(timeout=1.2)
            except Exception:
                hosts = []
            self_name, self_port = self._self_filter
            filtered = [h for h in hosts if not (h["name"] == self_name and h["port"] == self_port)]
            self._discovery_queue.put(filtered)
            self._discovery_wake.wait(2.5)
            self._discovery_wake.clear()

    def _handle_discovery_result(self, hosts: list[dict]) -> None:
        if hosts != self._discovered:
            self._discovered = hosts
            self.hosts_list.delete(0, tk.END)
            for host in hosts:
                control_text = "可控制" if host.get("allow_control", True) else "仅观看"
                screen = ""
                if host.get("screen_w") and host.get("screen_h"):
                    screen = f"  ·  {host['screen_w']}×{host['screen_h']}"
                self.hosts_list.insert(tk.END, f"{host['name']}  ·  {host['ip']}:{host['port']}  ·  {control_text}{screen}")
        if hosts:
            self.discovery_status_label.configure(text=f"发现 {len(hosts)} 台电脑，点击列表项自动填入地址。", fg=T.MUTED)
        else:
            self.discovery_status_label.configure(text="未发现电脑，可手动输入 IP 或点击刷新。", fg=T.MUTED)

    # ---------------------------------------------------------- recent/favorites
    def _record_history(self, ip: str, port: int) -> None:
        entries = [e for e in self.cfg.get("history", []) if isinstance(e, dict)]
        entries = [e for e in entries if not (e.get("host") == ip and int(e.get("port") or 0) == port)]
        entries.insert(0, {"host": ip, "port": port, "time": time.time()})
        self.cfg["history"] = entries[:20]
        self._refresh_recent_menu()

    def _refresh_recent_menu(self) -> None:
        favorites = [e for e in self.cfg.get("favorites", []) if isinstance(e, dict)]
        history = [e for e in self.cfg.get("history", []) if isinstance(e, dict)]
        entries: list[dict] = []
        seen = set()
        for item in favorites:
            key = (str(item.get("host") or ""), int(item.get("port") or 0))
            if key[0] and key not in seen:
                seen.add(key)
                entries.append({"host": key[0], "port": key[1], "favorite": True})
        for item in history:
            key = (str(item.get("host") or ""), int(item.get("port") or 0))
            if key[0] and key not in seen:
                seen.add(key)
                entries.append({"host": key[0], "port": key[1], "favorite": False})
        self._recent_entries = entries[:20]
        menu = self.recent_menu["menu"]
        menu.delete(0, "end")
        if not self._recent_entries:
            menu.add_command(label="（暂无）", command=lambda: None)
            self.recent_var.set("（暂无）")
            return
        for entry in self._recent_entries:
            label = f"{'★ ' if entry['favorite'] else ''}{entry['host']}:{entry['port']}"
            menu.add_command(label=label, command=lambda e=entry: self._select_recent(e))
        self.recent_var.set("选择最近连接…")

    def _select_recent(self, entry: dict) -> None:
        self.ip_var.set(str(entry.get("host") or ""))
        self.port_var.set(str(entry.get("port") or DEFAULT_PORT))
        self.recent_var.set(f"{'★ ' if entry.get('favorite') else ''}{entry.get('host')}:{entry.get('port')}")
        self._set_connect_status("已填入最近连接地址，点击连接即可。", T.ACCENT)

    def _on_recent_select(self, _value=None) -> None:
        pass

    def _on_toggle_favorite(self) -> None:
        ip = self.ip_var.get().strip()
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            port = DEFAULT_PORT
        if not ip:
            self._set_connect_status("请先填写 IP 地址再收藏。", T.RED)
            return
        favorites = [e for e in self.cfg.get("favorites", []) if isinstance(e, dict)]
        exists = any(e.get("host") == ip and int(e.get("port") or 0) == port for e in favorites)
        if exists:
            favorites = [e for e in favorites if not (e.get("host") == ip and int(e.get("port") or 0) == port)]
            self._set_connect_status(f"已取消收藏 {ip}:{port}。", T.MUTED)
        else:
            favorites.insert(0, {"host": ip, "port": port})
            self._set_connect_status(f"已收藏 {ip}:{port}。", T.GREEN)
        self.cfg["favorites"] = favorites[:50]
        save_config(self.cfg)
        self._refresh_recent_menu()

    # ------------------------------------------------------------- host dialogs
    def _handle_host_approval(self, req: dict) -> None:
        client_id = int(req.get("client_id") or 0)
        name = str(req.get("name") or "未知设备")
        ip = str(req.get("ip") or "")
        mode = "控制" if normalize_mode(req.get("mode")) == "control" else "仅观看"
        approved = messagebox.askyesno(
            "连接审批",
            f"是否允许 {name}（{ip}）以{mode}模式连接本机？",
            parent=self.root,
        )
        if self.server is not None:
            self.server.resolve_approval(client_id, bool(approved))
        self._set_host_note(f"已{'批准' if approved else '拒绝'} {name} 的连接请求。", T.GREEN if approved else T.AMBER)

    def _open_host_chat(self) -> None:
        if self._host_chat_window is not None:
            try:
                self._host_chat_window.lift()
            except tk.TclError:
                pass
            return
        win = tk.Toplevel(self.root)
        win.title("聊天 · 被控端")
        win.configure(bg=T.BG)
        win.geometry("420x360")
        win.protocol("WM_DELETE_WINDOW", self._close_host_chat)
        text = tk.Text(win, bg=T.FIELD, fg=T.TEXT, insertbackground=T.TEXT, relief="flat", font=T.font(9), wrap="word")
        text.pack(fill="both", expand=True, padx=10, pady=(10, 6))
        text.configure(state="disabled")
        entry = tk.Entry(win, bg=T.FIELD, fg=T.TEXT, insertbackground=T.TEXT, relief="flat", font=T.font(10))
        entry.pack(fill="x", padx=10, pady=(0, 10), ipady=6)
        def send(_event=None):
            value = entry.get().strip()
            if value and self.server is not None:
                self.server.send_chat(value)
                self._append_host_chat({"from": "被控端", "text": value})
                entry.delete(0, tk.END)
        entry.bind("<Return>", send)
        self._host_chat_window = win
        self._host_chat_text = text
        self._host_chat_entry = entry

    def _close_host_chat(self) -> None:
        if self._host_chat_window is not None:
            try:
                self._host_chat_window.destroy()
            except tk.TclError:
                pass
        self._host_chat_window = None
        self._host_chat_text = None
        self._host_chat_entry = None

    def _append_host_chat(self, payload: dict) -> None:
        if self._host_chat_window is None:
            self._open_host_chat()
        if self._host_chat_text is None:
            return
        try:
            self._host_chat_text.configure(state="normal")
            self._host_chat_text.insert(tk.END, f"{payload.get('from', '控制端')}: {payload.get('text', '')}\n")
            self._host_chat_text.see(tk.END)
            self._host_chat_text.configure(state="disabled")
        except tk.TclError:
            pass

    def _open_host_terminal(self) -> None:
        if self._host_terminal_window is not None:
            try:
                self._host_terminal_window.lift()
            except tk.TclError:
                pass
            return
        win = tk.Toplevel(self.root)
        win.title("终端执行记录 · 被控端")
        win.configure(bg=T.BG)
        win.geometry("620x420")
        win.protocol("WM_DELETE_WINDOW", self._close_host_terminal)
        output = tk.Text(win, bg="#020617", fg="#E2E8F0", relief="flat", font=("Consolas", 10), wrap="word")
        output.pack(fill="both", expand=True, padx=10, pady=10)
        output.configure(state="disabled")
        self._host_terminal_window = win
        self._host_terminal_text = output

    def _close_host_terminal(self) -> None:
        if self._host_terminal_window is not None:
            try:
                self._host_terminal_window.destroy()
            except tk.TclError:
                pass
        self._host_terminal_window = None
        self._host_terminal_text = None

    def _append_host_terminal(self, payload: dict) -> None:
        if self._host_terminal_window is None:
            self._open_host_terminal()
        if self._host_terminal_text is None:
            return
        try:
            self._host_terminal_text.configure(state="normal")
            command = payload.get("command") or ""
            output = payload.get("output") or payload.get("error") or ""
            self._host_terminal_text.insert(tk.END, f"> {command}\n{output}\n")
            self._host_terminal_text.see(tk.END)
            self._host_terminal_text.configure(state="disabled")
        except tk.TclError:
            pass

    def _open_host_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("被控端 · 安全与高级设置")
        win.configure(bg=T.BG)
        win.geometry("640x720")
        win.minsize(600, 620)
        notebook = ttk.Notebook(win)
        notebook.pack(fill="both", expand=True, padx=12, pady=(12, 8))
        tabs = {}
        for key, title in (("security", "安全"), ("privacy", "隐私与自动化"), ("permissions", "权限"), ("files", "文件与集成")):
            frame = tk.Frame(notebook, bg=T.CARD)
            notebook.add(frame, text=title)
            tabs[key] = frame

        def row(parent, label, widget):
            frame = tk.Frame(parent, bg=T.CARD)
            frame.pack(fill="x", pady=5)
            T.make_label(frame, label, size=9, fg=T.MUTED, bg=T.CARD).pack(side="left")
            widget.pack(side="right")
            return frame

        def check(parent, text, value):
            var = tk.BooleanVar(value=bool(value))
            tk.Checkbutton(
                parent, text=text, variable=var, bg=T.CARD, fg=T.TEXT,
                activebackground=T.CARD, activeforeground=T.TEXT, selectcolor=T.FIELD,
                highlightthickness=0, bd=0, font=T.font(10), cursor="hand2",
            ).pack(anchor="w", pady=3)
            return var

        sec = tabs["security"]
        pw_var = tk.StringVar(value=str(self.cfg.get("password") or ""))
        pw_entry = T.make_entry(sec, pw_var, width=26, show="*")
        row(sec, "访问密码（留空则无需密码）", pw_entry)
        totp_var = tk.StringVar(value=str(self.cfg.get("totp_secret") or ""))
        totp_entry = T.make_entry(sec, totp_var, width=26)
        row(sec, "TOTP 两步验证密钥（留空关闭）", totp_entry)
        totp_btns = tk.Frame(sec, bg=T.CARD)
        totp_btns.pack(fill="x", pady=(0, 6))
        def gen_totp():
            totp_var.set(generate_totp_secret())
            self._set_host_note("已生成新的 TOTP 密钥，保存后生效。", T.ACCENT)
        def show_totp():
            code = totp_code(totp_var.get().strip())
            messagebox.showinfo("当前验证码", f"{code}\n30 秒内有效" if code else "未设置 TOTP 密钥", parent=win)
        T.make_button(totp_btns, "生成新密钥", gen_totp, kind="secondary", small=True).pack(side="left")
        T.make_button(totp_btns, "显示当前验证码", show_totp, kind="ghost", small=True).pack(side="left", padx=(6, 0))
        approval_var = check(sec, "新连接需要本机手动批准", self.cfg.get("require_approval", False))
        tls_var = check(sec, "启用 TLS 加密（自签证书，修改后需重启被控）", self.cfg.get("tls", False))
        multi_var = check(sec, "允许多个控制端同时控制", self.cfg.get("allow_multi_control", False))
        autostart_var = check(sec, "开机自动启动 LanDesk", self.cfg.get("autostart", False))
        fp = ""
        if self.server is not None:
            fp = self.server.cert_fingerprint
        if fp:
            T.make_label(sec, f"当前证书指纹：{fp}", size=8, fg=T.MUTED, bg=T.CARD, wraplength=560, justify="left").pack(anchor="w", pady=(6, 0))

        priv = tabs["privacy"]
        privacy_var = check(priv, "隐私屏（本机黑屏，远程仍可见）", self.cfg.get("privacy_screen", False))
        mute_var = check(priv, "被控期间静音本机", self.cfg.get("host_mute", False))
        autolock_var = check(priv, "最后一个连接断开后自动锁屏", self.cfg.get("auto_lock", False))
        lock_var = check(priv, "被控期间锁定本机物理键鼠", self.cfg.get("physical_input_lock", False))
        wallpaper_var = check(priv, "被控期间隐藏本机壁纸", self.cfg.get("hide_wallpaper", False))
        sleep_var = check(priv, "被控期间阻止本机休眠", self.cfg.get("prevent_sleep", True))
        rec_var = check(priv, "被控期间自动录制会话到 MP4", self.cfg.get("recording", False))
        wm_var = tk.StringVar(value=str(self.cfg.get("watermark") or ""))
        row(priv, "画面水印文字（留空关闭）", T.make_entry(priv, wm_var, width=28))

        perm = tabs["permissions"]
        perm_vars = {}
        perm_labels = {
            "input": "鼠标键盘控制", "clipboard": "剪贴板同步", "files": "文件上传与下载",
            "audio": "远程音频", "mic": "远程麦克风", "terminal": "终端 / CMD",
            "power": "电源操作（锁屏/重启/关机等）", "recording": "会话录制",
            "annotation": "屏幕批注", "chat": "聊天", "wol": "WOL 远程开机",
        }
        current_perms = normalize_permissions(self.cfg.get("permissions"))
        for key in DEFAULT_PERMISSIONS:
            perm_vars[key] = check(perm, perm_labels.get(key, key), current_perms.get(key, True))

        files = tabs["files"]
        roots_var = tk.StringVar(value=";".join(str(x) for x in (self.cfg.get("file_roots") or [])))
        row(files, "允许下载的目录（分号分隔，留空=用户主目录）", T.make_entry(files, roots_var, width=32))
        alias_var = tk.StringVar(value=str(self.cfg.get("device_alias") or ""))
        row(files, "设备别名（留空使用计算机名）", T.make_entry(files, alias_var, width=28))
        web_var = check(files, "启用浏览器 Web 控制端（局域网内打开 http://本机IP:端口）", self.cfg.get("web_client", False))
        web_port_var = tk.StringVar(value=str(self.cfg.get("web_port") or 8767))
        row(files, "Web 控制端端口", T.make_entry(files, web_port_var, width=8))
        info = tk.Label(
            files,
            text=f"审计日志：{logs_dir() / 'audit.jsonl'}\n录制目录：{recordings_dir()}",
            bg=T.CARD, fg=T.MUTED, font=T.font(9), justify="left", wraplength=560,
        )
        info.pack(anchor="w", pady=(10, 4))
        btns = tk.Frame(files, bg=T.CARD)
        btns.pack(fill="x", pady=(6, 0))
        def open_audit():
            path = logs_dir() / "audit.jsonl"
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                if not path.exists():
                    path.write_text("", encoding="utf-8")
                os.startfile(str(path))
            except Exception as exc:
                messagebox.showinfo("审计日志", f"无法打开：{exc}\n{path}", parent=win)
        def open_recordings():
            try:
                recordings_dir().mkdir(parents=True, exist_ok=True)
                os.startfile(str(recordings_dir()))
            except Exception as exc:
                messagebox.showinfo("录制目录", f"无法打开：{exc}", parent=win)
        T.make_button(btns, "打开审计日志", open_audit, kind="secondary", small=True).pack(side="left")
        T.make_button(btns, "打开录制目录", open_recordings, kind="secondary", small=True).pack(side="left", padx=(6, 0))
        T.make_button(btns, "显示连接二维码", self._show_qr_dialog, kind="primary", small=True).pack(side="left", padx=(6, 0))
        T.make_button(btns, "检查更新", self._open_releases, kind="ghost", small=True).pack(side="right")

        footer = tk.Frame(win, bg=T.BG)
        footer.pack(fill="x", padx=12, pady=(0, 12))
        def save():
            old_tls = bool(self.cfg.get("tls", False))
            password = pw_var.get()
            totp_secret = totp_var.get().strip()
            permissions = {key: bool(var.get()) for key, var in perm_vars.items()}
            roots = [item.strip() for item in roots_var.get().split(";") if item.strip()]
            try:
                web_port = int(web_port_var.get().strip() or 8767)
            except ValueError:
                web_port = 8767
            if not (1 <= web_port <= 65535):
                web_port = 8767
            self.cfg.update({
                "password": password,
                "totp_secret": totp_secret,
                "require_approval": bool(approval_var.get()),
                "tls": bool(tls_var.get()),
                "allow_multi_control": bool(multi_var.get()),
                "autostart": bool(autostart_var.get()),
                "privacy_screen": bool(privacy_var.get()),
                "host_mute": bool(mute_var.get()),
                "auto_lock": bool(autolock_var.get()),
                "physical_input_lock": bool(lock_var.get()),
                "hide_wallpaper": bool(wallpaper_var.get()),
                "prevent_sleep": bool(sleep_var.get()),
                "recording": bool(rec_var.get()),
                "watermark": wm_var.get().strip(),
                "permissions": permissions,
                "file_roots": roots,
                "device_alias": alias_var.get().strip(),
                "web_client": bool(web_var.get()),
                "web_port": web_port,
            })
            save_config(self.cfg)
            set_autostart(bool(autostart_var.get()))
            server = self.server
            if server is not None:
                server.set_password(password)
                server.set_totp_secret(totp_secret)
                server.set_require_approval(bool(approval_var.get()))
                server.set_allow_multi_control(bool(multi_var.get()))
                server.set_permissions(permissions)
                server.set_auto_lock(bool(autolock_var.get()))
                server.set_watermark(wm_var.get().strip())
                server.set_file_roots(roots)
                server.set_web_port(web_port)
                server.set_web_client(bool(web_var.get()))
                server.set_host_mute(bool(mute_var.get()))
                server.set_physical_input_lock(bool(lock_var.get()))
                server.set_hide_wallpaper(bool(wallpaper_var.get()))
                server.set_prevent_sleep(bool(sleep_var.get()))
                if rec_var.get() and not server.recording:
                    server.start_recording()
                elif not rec_var.get() and server.recording:
                    server.stop_recording()
            self._update_privacy_overlay(bool(self._clients_snapshot))
            self._set_host_note("设置已保存。" + (" TLS 修改需重启被控后生效。" if bool(tls_var.get()) != old_tls else ""), T.GREEN)
            win.destroy()
        T.make_button(footer, "取消", win.destroy, kind="ghost").pack(side="right")
        T.make_button(footer, "保存设置", save, kind="primary").pack(side="right", padx=(0, 8))

    def _open_client_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("控制端 · 连接设置")
        win.configure(bg=T.BG)
        win.geometry("600x680")
        body = tk.Frame(win, bg=T.CARD)
        body.pack(fill="both", expand=True, padx=14, pady=14)
        def row(label, widget):
            frame = tk.Frame(body, bg=T.CARD)
            frame.pack(fill="x", pady=5)
            T.make_label(frame, label, size=9, fg=T.MUTED, bg=T.CARD).pack(side="left")
            widget.pack(side="right")
        def check(text, value):
            var = tk.BooleanVar(value=bool(value))
            tk.Checkbutton(
                body, text=text, variable=var, bg=T.CARD, fg=T.TEXT,
                activebackground=T.CARD, activeforeground=T.TEXT, selectcolor=T.FIELD,
                highlightthickness=0, bd=0, font=T.font(10), cursor="hand2",
            ).pack(anchor="w", pady=3)
            return var
        pw_var = tk.StringVar(value=str(self.cfg.get("password") or ""))
        row("访问密码", T.make_entry(body, pw_var, width=26, show="*"))
        totp_var = tk.StringVar(value=str(self.cfg.get("totp_code") or ""))
        row("TOTP 验证码（6 位，可留空）", T.make_entry(body, totp_var, width=16))
        tls_var = check("使用 TLS 加密连接（wss）", self.cfg.get("tls", False))
        fp_var = tk.StringVar(value=str(self.cfg.get("fingerprint") or ""))
        row("证书指纹（留空不校验）", T.make_entry(body, fp_var, width=30))
        codec_var = tk.StringVar(value=normalize_codec(self.cfg.get("codec"), "h264"))
        row("视频编码", tk.OptionMenu(body, codec_var, *CODECS))
        quality_var = tk.StringVar(value=normalize_quality(self.cfg.get("quality"), "high"))
        row("画质预设", tk.OptionMenu(body, quality_var, *QUALITY_PRESETS))
        resolution_var = tk.StringVar(value=normalize_resolution(self.cfg.get("resolution"), "native"))
        row("分辨率", tk.OptionMenu(body, resolution_var, *RESOLUTION_PRESETS))
        color_var = tk.StringVar(value=normalize_color_mode(self.cfg.get("color_mode"), "420"))
        row("色彩模式", tk.OptionMenu(body, color_var, "420", "444"))
        hw_var = check("启用硬件编码（NVENC / QSV / AMF 自动回退）", self.cfg.get("hardware", True))
        bitrate_var = tk.StringVar(value=str(self.cfg.get("bitrate_kbps") or 0))
        row("码率上限 kbps（0=自动）", T.make_entry(body, bitrate_var, width=10))
        monitor_var = tk.StringVar(value=str(self.cfg.get("monitor") or 0))
        row("显示器编号（从 0 开始）", T.make_entry(body, monitor_var, width=6))
        audio_var = check("连接后接收远端音频", self.cfg.get("audio", False))
        mic_var = check("连接后发送本机麦克风", self.cfg.get("mic", False))
        latency_var = tk.StringVar(value=str(self.cfg.get("high_latency_input_block_ms") or 0))
        row("高延迟屏蔽输入阈值 ms（0=关闭）", T.make_entry(body, latency_var, width=10))
        footer = tk.Frame(win, bg=T.BG)
        footer.pack(fill="x", padx=14, pady=(0, 14))
        def save():
            def as_int(value, default=0):
                try:
                    return max(0, int(str(value).strip() or default))
                except ValueError:
                    return default
            self.cfg.update({
                "password": pw_var.get(),
                "totp_code": totp_var.get().strip(),
                "tls": bool(tls_var.get()),
                "fingerprint": fp_var.get().strip(),
                "codec": normalize_codec(codec_var.get(), "h264"),
                "quality": normalize_quality(quality_var.get(), "high"),
                "resolution": normalize_resolution(resolution_var.get(), "native"),
                "color_mode": normalize_color_mode(color_var.get(), "420"),
                "hardware": bool(hw_var.get()),
                "bitrate_kbps": as_int(bitrate_var.get()),
                "monitor": as_int(monitor_var.get()),
                "audio": bool(audio_var.get()),
                "mic": bool(mic_var.get()),
                "high_latency_input_block_ms": as_int(latency_var.get()),
            })
            save_config(self.cfg)
            self._set_connect_status("连接设置已保存，下次连接生效。", T.GREEN)
            win.destroy()
        T.make_button(footer, "取消", win.destroy, kind="ghost").pack(side="right")
        T.make_button(footer, "保存设置", save, kind="primary").pack(side="right", padx=(0, 8))

    def _show_qr_dialog(self) -> None:
        ips = get_local_ips()
        host = ips[0] if ips else "127.0.0.1"
        try:
            port = int(self.host_port_var.get().strip())
        except ValueError:
            port = DEFAULT_PORT
        password = str(self.cfg.get("password") or "")
        tls = bool(self.cfg.get("tls", False))
        uri = make_connection_uri(host, port, password, tls)
        path = Path(tempfile.gettempdir()) / "landesk_connect_qr.png"
        result = make_qr_png(uri, path)
        win = tk.Toplevel(self.root)
        win.title("连接二维码")
        win.configure(bg=T.BG)
        win.geometry("360x440")
        if result is None:
            T.make_label(win, "二维码生成失败，请检查 qrcode 模块是否安装。", size=10, fg=T.RED, bg=T.BG).pack(padx=16, pady=16)
            return
        try:
            image = Image.open(result).convert("RGB")
            photo = ImageTk.PhotoImage(image)
            win._photo = photo
            tk.Label(win, image=photo, bg=T.BG).pack(padx=16, pady=(16, 8))
        except Exception as exc:
            T.make_label(win, f"无法显示二维码：{exc}", size=9, fg=T.RED, bg=T.BG).pack(padx=16, pady=16)
        T.make_label(win, uri, size=9, fg=T.TEXT, bg=T.BG, wraplength=320, justify="center").pack(padx=16, pady=(0, 8))
        T.make_label(win, "二维码包含访问密码，请勿公开分享。", size=8, fg=T.MUTED, bg=T.BG).pack(padx=16, pady=(0, 12))

    def _open_releases(self) -> None:
        try:
            webbrowser.open("https://github.com/dreamrooe/landesk/releases")
        except Exception:
            pass

    # -------------------------------------------------------------------- close
    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._discovery_stop.set()
        self._discovery_wake.set()
        for closer in (self._close_host_chat, self._close_host_terminal):
            try:
                closer()
            except Exception:
                pass
        try:
            self._privacy.hide()
        except Exception:
            pass
        viewer = self.viewer
        if viewer is not None:
            try:
                viewer.close()
            except Exception:
                pass
        client = self.client
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
        server = self.server
        if server is not None:
            try:
                server.stop()
            except Exception:
                pass
        self.server = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass
