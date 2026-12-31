"""Main Tkinter window for LanDesk on Windows."""

from __future__ import annotations

import ipaddress
import os
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from urllib.parse import unquote
import webbrowser
from tkinter import messagebox, simpledialog, ttk
from typing import Optional

from PIL import Image, ImageDraw, ImageTk

from . import edition as E
from . import ui_theme as T
from .address_mask import mask_address
from .client import RemoteClient
from .config import host_name, load_config, logs_dir, receive_dir, recordings_dir, save_config
from .discovery import discover_hosts
from .host_server import HostServer
from .password_policy import POLICY_LABELS, ensure_password, rotate_on_disconnect, share_text
from .protocol import (
    CODECS,
    CODEC_LABELS,
    COLOR_LABELS,
    DEFAULT_FPS,
    DEFAULT_PERMISSIONS,
    DEFAULT_PORT,
    QUALITY_LABELS,
    QUALITY_PRESETS,
    RESOLUTION_LABELS,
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
    send_magic_packet,
    set_autostart,
    totp_code,
)
from .snap_layout import (
    MAIN_WINDOW_ZONES,
    SNAP_EDGE_PX,
    ZONE_MAXIMIZE,
    is_maximized_zone,
    restore_drag_rect,
    snap_zone_at,
    zone_rect,
)
from .snap_ui import SnapPreview
from .tray import TrayIcon
from .ui_viewer import ViewerWindow
from .virtual_display import VirtualDisplayManager, detect_summary as detect_virtual_displays, preference_enabled
from .updater import (
    RELEASES_PAGE,
    WINDOWS_ASSET,
    UpdateCancelled,
    UpdateError,
    Updater,
    spawn_apply_update,
    target_directory_writable,
)
from .winapi import (
    ensure_taskbar_window,
    flash_window,
    format_host_port,
    get_clipboard_text,
    get_local_ips,
    get_monitor_work_rect_at,
    get_local_ipv6,
    minimize_window_native,
    move_window_native,
    set_clipboard_text,
    set_window_corner_preference,
)


CLOSE_ACTION_LABELS = {
    "ask": "每次询问",
    "tray": "最小化到托盘",
    "exit": "直接退出",
}
CLOSE_LABEL_TO_ACTION = {v: k for k, v in CLOSE_ACTION_LABELS.items()}


def _format_size(size: int) -> str:
    value = float(max(0, size))
    for unit in ("字节", "千字节", "兆字节", "吉字节"):
        if value < 1024.0 or unit == "吉字节":
            if unit == "字节":
                return f"{int(value)} 字节"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} 吉字节"


def resource_path(relative: str) -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, relative)
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), relative)

class _NavPill(tk.Canvas):
    def __init__(self, parent, text: str, command, bg: str = "#F6F8FC"):
        super().__init__(parent, height=42, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._active = False
        self._hover = False
        self.bind("<Button-1>", lambda _e: self._command())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Configure>", lambda _e: self._draw())

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._draw()

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._draw()

    def _round_rect(self, x1, y1, x2, y2, r, **kwargs) -> None:
        r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        self.create_polygon(points, smooth=True, splinesteps=24, **kwargs)

    def _draw(self) -> None:
        try:
            self.delete("all")
        except tk.TclError:
            return
        w = max(1, self.winfo_width())
        h = max(1, self.winfo_height())
        if w <= 1:
            w = 200
        if self._active:
            self._round_rect(0, 0, w, h, 12, fill=T.ACCENT, outline="")
            fg = "#FFFFFF"
            weight = "bold"
        elif self._hover:
            self._round_rect(0, 0, w, h, 12, fill="#EAF3FF", outline="")
            fg = T.ACCENT
            weight = "normal"
        else:
            fg = T.TEXT
            weight = "normal"
        self.create_text(16, h // 2, text=self._text, anchor="w", fill=fg, font=T.font(10, weight))



class LanDeskApp:
    def __init__(self, root: tk.Tk, bind_host: Optional[str] = None, enable_discovery: bool = True, startup_from_autostart: bool = False):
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
        self._pending_clients: dict = {}
        self._client_panes: dict = {}
        self._pending_frames: dict = {}
        self.host_running = False
        self._connecting = False
        self._closing = False
        self._in_tray = False
        self._tray: Optional[TrayIcon] = None
        self._tray_after_id = None
        self._startup_from_autostart = bool(startup_from_autostart)
        self._update_checking = False
        self._update_info = None
        self._update_download_in_progress = False
        self._update_cancel_event = None
        self._clients_snapshot: list[dict] = []
        self._host_status = {"fps": 0, "target_fps": DEFAULT_FPS, "quality": 90, "clients": 0, "controller": "", "kbps": 0, "capture_backend": "", "capture_ms": 0.0}
        self._discovered: list[dict] = []
        self._self_filter = (self.host_name, int(self.cfg.get("port", DEFAULT_PORT)))
        self._host_events: queue.Queue = queue.Queue()
        self._client_events: queue.Queue = queue.Queue()
        self._discovery_queue: queue.Queue = queue.Queue()
        self._manual_scan_queue: queue.Queue = queue.Queue()
        self._manual_scanning = False
        self._pending_power_action: Optional[str] = None
        self._pending_power_target: Optional[tuple[str, int]] = None
        self._uu_expanded_device: Optional[str] = None
        self._connect_password_override: Optional[str] = None
        self._uu_reminder_visible = False
        self._had_host_clients = False
        self._discovery_stop = threading.Event()
        self._discovery_wake = threading.Event()
        self._privacy = PrivacyScreen(root)
        self._host_chat_window = None
        self._host_chat_text = None
        self._host_chat_entry = None
        self._host_terminal_window = None
        self._host_terminal_text = None
        self._recent_hosts: list[dict] = []
        self._device_entries: list[dict] = []
        self._last_connect_target: tuple[str, int] = ("", DEFAULT_PORT)

        if ensure_password(self.cfg):
            save_config(self.cfg)
        self._setup_window()
        self._build_ui()
        self._refresh_host_ui()
        self.root.after(15000, self._uu_password_policy_tick)
        self._update_addr_label()
        self._on_mode_change(save=False)
        self._poll_events()
        self._init_tray()
        try:
            self.root.after(2500, self._auto_check_updates)
        except tk.TclError:
            pass
        if self._startup_from_autostart:
            try:
                self.root.withdraw()
                self._in_tray = True
                self.root.after(60, self._run_autostart_startup)
            except tk.TclError:
                pass

        self._discovery_thread: Optional[threading.Thread] = None
        if self._enable_discovery:
            self._discovery_thread = threading.Thread(target=self._discovery_loop, name="LanDeskDiscoveryScan", daemon=True)
            self._discovery_thread.start()
        else:
            self.discovery_status_label.configure(text="未发现电脑，可手动输入网络地址或点击刷新。", fg=T.MUTED)

    # ----------------------------------------------------------------- window
    def _setup_window(self) -> None:
        self.root.title(E.APP_TITLE)
        self.root.configure(bg="#F5F6F8")
        self.root.minsize(960, 640)
        self.center_window(self.root, 1180, 840)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if self.icon_path:
            try:
                self.root.iconbitmap(self.icon_path)
            except tk.TclError:
                pass
        self._maximized = False
        self._normal_geometry = None
        self._normal_rect = None
        self._snap_zone = None
        self._main_snap_target = None
        self._main_pending_restore = None
        self._move_offset = None
        self._resize_start = None
        self._restore_borderless = False
        self._snap_preview = SnapPreview(self.root)
        self._golden_after = None
        self._main_geom_after = None
        self._main_geom_pending = None
        self._last_root_size = None
        self._last_golden_width = None
        try:
            self.root.overrideredirect(True)
        except tk.TclError:
            pass
        set_window_corner_preference(self.root, 1)
        self.root.bind("<Map>", self._on_root_map, add="+")
        try:
            self.root.after(120, lambda: ensure_taskbar_window(self.root))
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
        self._connect_status_labels: list[tk.Label] = []
        self._mode_desc_labels: list[tk.Label] = []
        self._connect_buttons: list[tk.Button] = []
        self._pages: dict[str, T.ScrollableFrame] = {}
        self._nav_buttons: dict[str, tk.Button] = {}
        self._nav_rows: dict[str, tuple] = {}
        self._current_page: Optional[str] = None
        self.ipv6_label = None
        self.copy_v6_btn = None
        self.ip_var = tk.StringVar(value="")
        self.port_var = tk.StringVar(value=str(self.cfg.get("last_port", DEFAULT_PORT)))
        self.mode_var = tk.StringVar(value=normalize_mode(self.cfg.get("last_mode", "control")))

        self._build_topbar()

        body = tk.Frame(self.root, bg="#F5F6F8")
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self._body = body

        self.sidebar = tk.Frame(body, bg="#FFFFFF", width=380)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.pack_propagate(False)
        self.content = tk.Frame(body, bg="#F5F6F8")
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_propagate(False)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(1, weight=1)

        page_head = tk.Frame(self.content, bg="#F5F6F8")
        page_head.grid(row=0, column=0, sticky="ew", padx=22, pady=(18, 10))
        head_row = tk.Frame(page_head, bg="#F5F6F8")
        head_row.pack(fill="x")
        self.page_accent_bar = tk.Frame(head_row, bg=T.ACCENT, width=0, height=0)
        self.page_title_label = T.make_label(head_row, "", size=19, weight="bold", bg="#F5F6F8")
        self.page_title_label.pack(side="left")
        self.page_subtitle_label = T.make_label(page_head, "", size=9, fg=T.MUTED, bg="#F5F6F8", wraplength=560, justify="left")
        self.page_subtitle_label.pack(anchor="w", pady=(4, 0))

        page_host = tk.Frame(self.content, bg="#F5F6F8")
        page_host.grid(row=1, column=0, sticky="nsew", padx=(22, 18), pady=(0, 12))
        page_host.grid_columnconfigure(0, weight=1)
        page_host.grid_rowconfigure(0, weight=1)

        self._build_nav_sidebar(self.sidebar)
        page_meta: list[tuple[str, str, str]] = []
        if E.SUPPORTS_PUBLIC_IPV6:
            page_meta.append(("public", "远程控制", "通过 IPv4 / IPv6 地址连接另一台电脑；支持同时连接多台电脑，在标签页切换；未开启 TLS 加密时会提醒确认。"))
        else:
            page_meta.append(("lan", "局域网远控", "发现并连接同一局域网内的电脑，使用 IPv4 地址直连；支持同时连接多台电脑，在标签页切换。"))
        page_meta.extend([
            ("assist", "远程求助", "本机被控：开启后把下面的地址发给对方，让对方远程协助你。"),
            ("history", "远控历史", "最近连接、收藏和设备别名/备注；按设备名识别同一台设备。"),
            ("settings", "功能设置", "本机被控端、已连接设备、安全与连接参数。"),
        ])
        self._page_meta = {key: (title, subtitle) for key, title, subtitle in page_meta}
        for key, _title, _subtitle in page_meta:
            scroll = T.ScrollableFrame(page_host, bg="#F5F6F8")
            scroll.grid(row=0, column=0, sticky="nsew")
            self._pages[key] = scroll
            if key == "public":
                self._build_public_page(scroll.body)
            elif key == "lan":
                self._build_lan_page(scroll.body)
            elif key == "assist":
                self._build_assist_page(scroll.body)
            elif key == "history":
                self._build_history_page(scroll.body)
            else:
                self._build_settings_page(scroll.body)
        self._show_page("public" if E.SUPPORTS_PUBLIC_IPV6 else "lan")
        self._build_uu_shell()
        self._build_main_grips()
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        try:
            self.root.after(50, self._layout_golden)
        except tk.TclError:
            pass

    def _build_topbar(self) -> None:
        self.topbar = tk.Frame(self.root, bg="#FFFFFF", height=44)
        self.topbar.pack(fill="x", side="top")
        self.topbar.pack_propagate(False)
        logo_path = resource_path(os.path.join("assets", "landesk.png"))
        logo_widget = None
        if os.path.exists(logo_path):
            try:
                logo = Image.open(logo_path).convert("RGBA").resize((24, 24), Image.Resampling.LANCZOS)
                self._header_logo = ImageTk.PhotoImage(logo)
                logo_widget = tk.Label(self.topbar, image=self._header_logo, bg="#FFFFFF")
                logo_widget.pack(side="left", padx=(14, 8))
            except Exception:
                logo_widget = None
        title_col = tk.Frame(self.topbar, bg="#FFFFFF")
        title_col.pack(side="left", pady=3)
        title_label = T.make_label(title_col, "蓝桌 LanDesk", size=12, weight="bold", fg=T.TEXT, bg="#FFFFFF")
        title_label.pack(anchor="w")
        tagline_label = T.make_label(title_col, "局域网远控 · 远程协助 · 手机控制端", size=8, fg=T.MUTED, bg="#FFFFFF")
        tagline_label.pack(anchor="w", pady=(0, 0))

        right = tk.Frame(self.topbar, bg="#FFFFFF")
        right.pack(side="right", fill="y", padx=0, pady=0)
        self._topbar_right = right
        self.main_close_btn = self._main_window_button("×", self._on_close, "关闭", hover_bg="#E81123", hover_fg="#FFFFFF")
        self.main_max_btn = self._main_window_button("□", self._toggle_maximize_main, "最大化")
        self.main_min_btn = self._main_window_button("−", self._minimize_main, "最小化")
        self.main_settings_btn = tk.Button(
            right, text="⚙", command=lambda: self._show_page("settings"),
            bg="#FFFFFF", fg=T.MUTED, activebackground="#E5E7EB", activeforeground=T.TEXT,
            relief="flat", bd=0, highlightthickness=0, font=T.font(11), cursor="hand2",
            padx=8, pady=0, takefocus=0,
        )
        self.main_settings_btn.pack(side="right", padx=(0, 2), pady=7)
        self.main_settings_btn.bind("<Enter>", lambda _e: self.main_settings_btn.configure(bg="#E5E7EB"))
        self.main_settings_btn.bind("<Leave>", lambda _e: self.main_settings_btn.configure(bg="#FFFFFF"))
        self._attach_tooltip(self.main_settings_btn, "设置")
        T.make_label(right, f"v{VERSION} · {E.EDITION_LABEL}", size=8, fg=T.MUTED, bg="#FFFFFF").pack(side="right", padx=(0, 10))
        self.header_pill = tk.Label(right, text="被控未开启", font=T.font(8, "bold"), fg=T.MUTED, bg="#F2F2F7", padx=10, pady=4)
        self.header_pill.pack(side="right", padx=(0, 10))

        for widget in (self.topbar, title_col, title_label, tagline_label, right):
            self._bind_main_drag(widget)
        if logo_widget is not None:
            self._bind_main_drag(logo_widget)
        tk.Frame(self.root, bg=T.BORDER, height=1).pack(fill="x", side="top")

    def _main_window_button(self, text: str, command, tooltip: str = "", hover_bg: str = "#D1D5DB", hover_fg: str = T.TEXT) -> tk.Button:
        holder = tk.Frame(getattr(self, "_topbar_right", self.topbar), bg="#FFFFFF", width=46, height=44)
        holder.pack(side="right", padx=(0, 0), pady=0)
        holder.pack_propagate(False)
        button = tk.Button(
            holder, text=text, command=command,
            bg="#FFFFFF", fg=T.TEXT, activebackground=hover_bg, activeforeground=hover_fg,
            relief="flat", bd=0, highlightthickness=0, font=T.font(11), cursor="hand2",
            padx=0, pady=0, takefocus=0,
        )
        button.place(x=0, y=0, relwidth=1.0, relheight=1.0)
        button.bind("<Enter>", lambda _e: button.configure(bg=hover_bg, fg=hover_fg))
        button.bind("<Leave>", lambda _e: button.configure(bg="#FFFFFF", fg=T.TEXT))
        if tooltip:
            self._attach_tooltip(button, tooltip)
        return button

    def _attach_tooltip(self, widget, text: str) -> None:
        state = {"after": None, "tip": None}

        def show() -> None:
            state["after"] = None
            try:
                if state["tip"] is not None or not widget.winfo_exists():
                    return
                tip = tk.Toplevel(widget)
                tip.wm_overrideredirect(True)
                tip.configure(bg="#2B2F36")
                tk.Label(tip, text=text, bg="#2B2F36", fg="#FFFFFF", font=T.font(8), padx=8, pady=3).pack()
                x = widget.winfo_rootx() + widget.winfo_width() // 2
                y = widget.winfo_rooty() + widget.winfo_height() + 6
                tip.wm_geometry(f"+{max(0, x - 24)}+{y}")
                state["tip"] = tip
            except tk.TclError:
                state["tip"] = None

        def enter(_event=None) -> None:
            if state["after"] is None and state["tip"] is None:
                try:
                    state["after"] = widget.after(350, show)
                except tk.TclError:
                    state["after"] = None

        def leave(_event=None) -> None:
            if state["after"] is not None:
                try:
                    widget.after_cancel(state["after"])
                except tk.TclError:
                    pass
                state["after"] = None
            tip = state["tip"]
            state["tip"] = None
            if tip is not None:
                try:
                    tip.destroy()
                except tk.TclError:
                    pass

        widget.bind("<Enter>", enter, add="+")
        widget.bind("<Leave>", leave, add="+")
        widget.bind("<ButtonPress>", leave, add="+")

    def _bind_main_drag(self, widget) -> None:
        widget.bind("<ButtonPress-1>", self._start_main_move, add="+")
        widget.bind("<B1-Motion>", self._on_main_move, add="+")
        widget.bind("<ButtonRelease-1>", self._end_main_move, add="+")
        widget.bind("<Double-Button-1>", lambda _e: self._toggle_maximize_main(), add="+")

    def _main_window_rect(self) -> tuple[int, int, int, int]:
        return (
            int(self.root.winfo_x()),
            int(self.root.winfo_y()),
            max(1, int(self.root.winfo_width())),
            max(1, int(self.root.winfo_height())),
        )

    def _set_main_max_button(self) -> None:
        try:
            self.main_max_btn.configure(text="❐" if (self._maximized or self._snap_zone) else "□")
        except (AttributeError, tk.TclError):
            pass

    def _apply_main_snap(self, zone: str, cursor: Optional[tuple[int, int]] = None) -> None:
        if cursor is None:
            try:
                cursor = self.root.winfo_pointerxy()
            except tk.TclError:
                cursor = (0, 0)
        work = get_monitor_work_rect_at(int(cursor[0]), int(cursor[1]))
        if not self._snap_zone and not self._maximized:
            self._normal_rect = self._main_window_rect()
        x, y, w, h = zone_rect(zone, work)
        self._snap_zone = zone
        self._maximized = is_maximized_zone(zone)
        self._set_main_max_button()
        self._queue_main_geometry(w, h, x, y)
        self._flush_main_geometry()
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass

    def _start_main_move(self, event) -> None:
        self._main_snap_target = None
        if self._maximized or self._snap_zone:
            self._main_pending_restore = (self._normal_rect, self._main_window_rect(), event.x_root, event.y_root)
            self._move_offset = None
        else:
            self._main_pending_restore = None
            self._move_offset = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _queue_main_geometry(self, w, h, x, y) -> None:
        self._main_geom_pending = (w, h, x, y)
        if self._main_geom_after is None:
            try:
                self._main_geom_after = self.root.after(16, self._apply_main_geometry)
            except tk.TclError:
                self._main_geom_after = None

    def _apply_main_geometry(self) -> None:
        self._main_geom_after = None
        pending = self._main_geom_pending
        self._main_geom_pending = None
        if pending is None:
            return
        w, h, x, y = pending
        try:
            if w is None:
                if not move_window_native(self.root, x, y):
                    self.root.geometry(f"+{x}+{y}")
            else:
                if not move_window_native(self.root, x, y, w, h):
                    self.root.geometry(f"{w}x{h}+{x}+{y}")
        except tk.TclError:
            pass

    def _flush_main_geometry(self) -> None:
        if self._main_geom_after is not None:
            try:
                self.root.after_cancel(self._main_geom_after)
            except tk.TclError:
                pass
            self._main_geom_after = None
        self._apply_main_geometry()

    def _on_main_move(self, event) -> None:
        if self._main_pending_restore is not None:
            normal, snapped, px, py = self._main_pending_restore
            if abs(event.x_root - px) < 3 and abs(event.y_root - py) < 3:
                return
            self._main_pending_restore = None
            normal = normal or (snapped[0], snapped[1], 1180, 840)
            ratio = (px - snapped[0]) / float(max(1, snapped[2]))
            grab_y = py - snapped[1]
            rx, ry, rw, rh = restore_drag_rect(normal, px, py, ratio, grab_y)
            self._snap_zone = None
            self._maximized = False
            self._normal_rect = None
            self._set_main_max_button()
            self._queue_main_geometry(rw, rh, rx, ry)
            self._flush_main_geometry()
            self._move_offset = (px - rx, py - ry)
        if self._move_offset is None:
            return
        x = event.x_root - self._move_offset[0]
        y = event.y_root - self._move_offset[1]
        self._queue_main_geometry(None, None, x, y)
        work = get_monitor_work_rect_at(event.x_root, event.y_root)
        zone = snap_zone_at(event.x_root, event.y_root, work, SNAP_EDGE_PX, allowed=MAIN_WINDOW_ZONES)
        self._main_snap_target = zone
        preview = getattr(self, "_snap_preview", None)
        if preview is not None:
            if zone:
                preview.show(zone_rect(zone, work))
            else:
                preview.hide()

    def _end_main_move(self, _event=None) -> None:
        self._move_offset = None
        self._main_pending_restore = None
        preview = getattr(self, "_snap_preview", None)
        if preview is not None:
            preview.hide()
        zone = self._main_snap_target
        self._main_snap_target = None
        if zone:
            self._apply_main_snap(zone)
        else:
            self._flush_main_geometry()
        self._layout_golden()

    def _minimize_main(self) -> None:
        if minimize_window_native(self.root):
            return
        try:
            self._restore_borderless = True
            self.root.overrideredirect(False)
            self.root.iconify()
        except tk.TclError:
            pass

    def _on_root_map(self, _event=None) -> None:
        if self._restore_borderless:
            self._restore_borderless = False
            try:
                self.root.overrideredirect(True)
            except tk.TclError:
                pass
        try:
            self.root.after(60, lambda: ensure_taskbar_window(self.root))
        except tk.TclError:
            pass

    def _toggle_maximize_main(self) -> None:
        try:
            if self._maximized or self._snap_zone:
                rect = self._normal_rect
                self._maximized = False
                self._snap_zone = None
                self._normal_rect = None
                self._set_main_max_button()
                if rect:
                    self._queue_main_geometry(rect[2], rect[3], rect[0], rect[1])
                    self._flush_main_geometry()
            else:
                self._normal_rect = self._main_window_rect()
                cx = int(self.root.winfo_x()) + max(1, int(self.root.winfo_width())) // 2
                cy = int(self.root.winfo_y()) + max(1, int(self.root.winfo_height())) // 2
                work = get_monitor_work_rect_at(cx, cy)
                x, y, w, h = zone_rect(ZONE_MAXIMIZE, work)
                self._maximized = True
                self._snap_zone = ZONE_MAXIMIZE
                self._set_main_max_button()
                self._queue_main_geometry(w, h, x, y)
                self._flush_main_geometry()
        except tk.TclError:
            pass
        self._layout_golden()

    def _build_main_grips(self) -> None:
        for grip in getattr(self, "_main_grips", []):
            try:
                grip.destroy()
            except tk.TclError:
                pass
        self._main_grips = []
        specs = [
            ("left", 0.0, 0.5, "w", 6, 0, "size_we"),
            ("right", 1.0, 0.5, "e", 6, 0, "size_we"),
            ("top", 0.5, 0.0, "n", 0, 4, "size_ns"),
            ("bottom", 0.5, 1.0, "s", 0, 6, "size_ns"),
            ("nw", 0.0, 0.0, "nw", 9, 9, "size_nw_se"),
            ("sw", 0.0, 1.0, "sw", 9, 9, "size_ne_sw"),
            ("se", 1.0, 1.0, "se", 9, 9, "size_nw_se"),
        ]
        for edge, rx, ry, anchor, w, h, cursor in specs:
            grip = tk.Frame(self.root, bg="#FFFFFF", cursor=cursor)
            if edge == "left":
                grip.place(relx=0.0, rely=0.0, y=44, anchor="nw", width=6, relheight=1.0, height=-44)
            elif edge == "right":
                grip.place(relx=1.0, rely=0.0, y=44, anchor="ne", width=6, relheight=1.0, height=-44)
            elif edge == "top":
                grip.place(relx=0.0, rely=0.0, anchor="nw", relwidth=1.0, width=-220, height=4)
            elif edge == "bottom":
                grip.place(relx=0.0, rely=1.0, anchor="sw", relwidth=1.0, height=6)
            else:
                grip.configure(width=w, height=h)
                grip.place(relx=rx, rely=ry, anchor=anchor, width=w, height=h)
            grip.bind("<ButtonPress-1>", lambda e, ed=edge: self._start_main_resize(e, ed))
            grip.bind("<B1-Motion>", self._on_main_resize)
            grip.bind("<ButtonRelease-1>", self._end_main_resize)
            self._main_grips.append(grip)

    def _start_main_resize(self, event, edge: str) -> None:
        if self._maximized:
            return
        if self._snap_zone:
            self._snap_zone = None
            self._normal_rect = None
            self._set_main_max_button()
        self._resize_start = (event.x_root, event.y_root, self.root.winfo_width(), self.root.winfo_height(), self.root.winfo_x(), self.root.winfo_y(), edge)

    def _on_main_resize(self, event) -> None:
        if not self._resize_start or self._maximized:
            return
        sx, sy, sw, sh, wx, wy, edge = self._resize_start
        dx = event.x_root - sx
        dy = event.y_root - sy
        min_w, min_h = 960, 640
        x, y, w, h = wx, wy, sw, sh
        if edge in ("right", "ne", "se"):
            w = max(min_w, sw + dx)
        if edge in ("bottom", "sw", "se"):
            h = max(min_h, sh + dy)
        if edge in ("left", "nw", "sw"):
            w = max(min_w, sw - dx)
            x = wx + (sw - w)
        if edge in ("top", "nw", "ne"):
            h = max(min_h, sh - dy)
            y = wy + (sh - h)
        self._queue_main_geometry(w, h, x, y)

    def _end_main_resize(self, _event=None) -> None:
        self._resize_start = None
        self._flush_main_geometry()
        self._layout_golden()

    def _on_root_configure(self, event) -> None:
        if event.widget is not self.root:
            return
        if self._move_offset is not None or self._resize_start is not None:
            return
        size = (event.width, event.height)
        if size == self._last_root_size:
            return
        self._last_root_size = size
        if self._golden_after is not None:
            try:
                self.root.after_cancel(self._golden_after)
            except tk.TclError:
                pass
        try:
            self._golden_after = self.root.after(30, self._layout_golden)
        except tk.TclError:
            self._golden_after = None

    def _layout_golden(self) -> None:
        self._golden_after = None
        try:
            width = self._body.winfo_width()
        except (AttributeError, tk.TclError):
            return
        if width > 200:
            if width == self._last_golden_width:
                return
            self._last_golden_width = width
            side = max(300, int(width * 0.382))
            try:
                self._body.grid_columnconfigure(0, minsize=side)
                self._body.grid_columnconfigure(1, weight=1, minsize=0)
                self.sidebar.configure(width=side)
            except tk.TclError:
                pass

    def _draw_header(self, event=None) -> None:
        canvas = getattr(self, "header_canvas", None)
        if canvas is None:
            return
        try:
            w = max(1, event.width if event is not None else canvas.winfo_width())
            h = 112
            gradient = Image.new("RGB", (256, 1))
            pixels = gradient.load()
            start = (10, 132, 255)
            mid = (50, 173, 230)
            end = (90, 200, 250)
            for x in range(256):
                t = x / 255.0
                if t < 0.55:
                    u = t / 0.55
                    color = tuple(int(start[i] + (mid[i] - start[i]) * u) for i in range(3))
                else:
                    u = (t - 0.55) / 0.45
                    color = tuple(int(mid[i] + (end[i] - mid[i]) * u) for i in range(3))
                pixels[x, 0] = color
            gradient = gradient.resize((w, h), Image.Resampling.BILINEAR)
            self._header_bg = ImageTk.PhotoImage(gradient)
            canvas.delete("all")
            canvas.create_image(0, 0, anchor="nw", image=self._header_bg)
            canvas.create_oval(w - 260, -80, w + 40, 220, outline="#FFFFFF", width=2)
            canvas.create_oval(w - 180, -30, w + 20, 170, outline="#FFFFFF", width=1)
            logo_path = resource_path(os.path.join("assets", "landesk.png"))
            if os.path.exists(logo_path):
                try:
                    logo = Image.open(logo_path).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                    self._header_logo = ImageTk.PhotoImage(logo)
                    canvas.create_image(24, 56, anchor="w", image=self._header_logo)
                except Exception:
                    pass
            canvas.create_text(104, 34, text=f"{E.APP_NAME}  {E.APP_SUBTITLE}", fill="#FFFFFF", font=T.font(22, "bold"), anchor="w")
            canvas.create_text(104, 68, text=E.APP_TAGLINE, fill="#EAF4FF", font=T.font(10), anchor="w")
            canvas.create_text(w - 22, 82, text=f"v{VERSION} · {E.EDITION_LABEL}", fill="#EAF4FF", font=T.font(9), anchor="e")
        except Exception:
            pass

    def _build_nav_sidebar(self, parent: tk.Frame) -> None:
        side_bg = "#FFFFFF"
        head = tk.Frame(parent, bg=side_bg)
        head.pack(fill="x", padx=16, pady=(16, 6))
        T.make_label(head, "我的设备", size=13, weight="bold", fg=T.TEXT, bg=side_bg).pack(side="left")
        T.make_button(head, "刷新", self._on_refresh, kind="secondary", small=True).pack(side="right")
        self._selected_host_key = None
        self.hosts_list = tk.Listbox(
            parent,
            height=6,
            bg="#F7F8FA",
            fg=T.TEXT,
            selectbackground=T.ACCENT,
            selectforeground="#FFFFFF",
            highlightthickness=2,
            highlightbackground=T.BORDER,
            highlightcolor=T.ACCENT,
            relief="flat",
            bd=0,
            font=T.font(9),
            activestyle="none",
            exportselection=False,
            cursor="hand2",
            selectborderwidth=0,
        )
        self.hosts_list.pack(fill="x", padx=14, pady=(0, 4))
        self.hosts_list.bind("<<ListboxSelect>>", self._on_host_select)
        self.hosts_list.bind("<Double-Button-1>", self._on_host_double_click)
        self.host_hint_label = T.make_label(parent, "提示：双击设备即可快速开启远控", size=8, fg=T.ACCENT, bg=side_bg, wraplength=320, justify="left")
        self.host_hint_label.pack(anchor="w", padx=16, pady=(0, 2))
        self.selected_host_label = T.make_label(parent, "未选择设备", size=8, fg=T.MUTED, bg=side_bg, wraplength=320, justify="left")
        self.selected_host_label.pack(anchor="w", padx=16, pady=(0, 4))
        self.discovery_status_label = T.make_label(parent, "正在搜索局域网内的电脑…", size=8, fg=T.MUTED, bg=side_bg, wraplength=320, justify="left")
        self.discovery_status_label.pack(anchor="w", padx=16, pady=(0, 10))

        T.make_label(parent, "远控中心", size=9, weight="bold", fg=T.MUTED, bg=side_bg).pack(anchor="w", padx=18, pady=(6, 6))
        nav_items: list[tuple[str, str, str]] = []
        if E.SUPPORTS_PUBLIC_IPV6:
            nav_items.append(("public", "远程控制", "◉"))
        else:
            nav_items.append(("lan", "局域网远控", "⌂"))
        nav_items.extend([("assist", "远程求助", "☎"), ("history", "远控历史", "◷"), ("settings", "功能设置", "⚙")])
        for key, label, icon in nav_items:
            row = tk.Frame(parent, bg=side_bg)
            row.pack(fill="x", padx=10, pady=3)
            pill = _NavPill(row, f"{icon}  {label}", lambda k=key: self._show_page(k), bg=side_bg)
            pill.pack(fill="x")
            self._nav_buttons[key] = pill
            self._nav_rows[key] = (row, None, pill)


    # ------------------------------------------------------ UU-style shell
    def _uu_card(self, parent: tk.Misc, bg: str = "#FFFFFF", **kwargs) -> tk.Frame:
        frame = tk.Frame(
            parent, bg=bg, highlightbackground="#E7EAF0", highlightcolor="#E7EAF0",
            highlightthickness=1, bd=0, **kwargs,
        )
        return frame

    def _uu_flat_button(self, parent: tk.Misc, text: str, command, fg: str = "#1C1C1E", bg: str = "#FFFFFF", hover: str = "#F3F4F6", size: int = 9, weight: str = "normal", padx: int = 10, pady: int = 6) -> tk.Label:
        label = tk.Label(parent, text=text, fg=fg, bg=bg, font=T.font(size, weight), padx=padx, pady=pady, cursor="hand2")
        label.bind("<Button-1>", lambda _e: command() if command else None)
        label.bind("<Enter>", lambda _e: label.configure(bg=hover))
        label.bind("<Leave>", lambda _e: label.configure(bg=bg))
        return label

    def _uu_set_cfg_bool(self, key: str, var: tk.BooleanVar):
        def apply():
            value = bool(var.get())
            self.cfg[key] = value
            save_config(self.cfg)
            if key == "allow_control":
                try:
                    self._on_allow_control_toggle()
                except Exception:
                    pass
            elif key == "autostart":
                try:
                    set_autostart(value)
                except Exception:
                    pass
            elif key == "web_client" and self.server is not None:
                try:
                    self.server.set_web_client(value)
                except Exception:
                    pass
        return apply

    def _uu_toggle_row(self, parent: tk.Frame, title: str, desc: str, var: tk.BooleanVar, command=None) -> tk.Frame:
        row = tk.Frame(parent, bg="#FFFFFF")
        row.pack(fill="x", padx=18, pady=0)
        tk.Frame(row, bg="#F0F2F5", height=1).pack(fill="x")
        inner = tk.Frame(row, bg="#FFFFFF")
        inner.pack(fill="x", pady=11)
        left = tk.Frame(inner, bg="#FFFFFF")
        left.pack(side="left", fill="x", expand=True)
        T.make_label(left, title, size=10, weight="bold", fg="#1C1C1E", bg="#FFFFFF").pack(anchor="w")
        if desc:
            T.make_label(left, desc, size=8, fg="#7C8494", bg="#FFFFFF", wraplength=520, justify="left").pack(anchor="w", pady=(3, 0))
        T.ToggleSwitch(inner, var, command=command, bg="#FFFFFF").pack(side="right", anchor="center")
        return row

    def _build_uu_shell(self) -> None:
        self._uu_demo = os.environ.get("LANDESK_UI_DEMO") == "1"
        if self._uu_demo:
            now = time.time()
            if not self.cfg.get("devices"):
                self.cfg["devices"] = [
                    {"name": "DESKTOP-DEMO01", "host": "192.168.1.20", "port": 8765, "alias": "办公室电脑", "note": "", "last_time": now - 120, "connect_count": 6, "mac": "00:11:22:33:44:55", "last_result": "已连接"},
                    {"name": "DESKTOP-DEMO02", "host": "192.168.1.21", "port": 8765, "alias": "家里电脑", "note": "", "last_time": now - 86400 * 2, "connect_count": 2, "mac": "", "last_result": "已连接"},
                ]
            if not self.cfg.get("history"):
                self.cfg["history"] = [
                    {"name": "办公室电脑", "host": "192.168.1.20", "port": 8765, "time": now - 120, "result": "已连接", "duration": 428},
                    {"name": "家里电脑", "host": "192.168.1.21", "port": 8765, "time": now - 86400 * 2, "result": "已连接", "duration": 96},
                ]
            self.cfg["password_enabled"] = True
            self.cfg["password_mode"] = "random"
            self.cfg["password_policy"] = "disconnect"
            self.cfg["password"] = "Ab3xK9Qp"
            self.cfg["password_updated"] = now
        self._uu_device = "DESKTOP-DEMO01" if self._uu_demo else (self.host_name or "本机")
        self._uu_ip = "192.168.1.20" if self._uu_demo else (self.cfg.get("last_host") or "127.0.0.1")
        local_ip = "192.168.1.20" if self._uu_demo else ""
        if not local_ip:
            try:
                local_ip = next((ip for ip in get_local_ips() if ":" not in str(ip)), "127.0.0.1")
            except Exception:
                local_ip = "127.0.0.1"
        self._uu_local_ip = str(local_ip)
        self._uu_assist_show_ip = False
        self._uu_assist_ip_label = None
        self._uu_password_visible = bool(self._uu_demo)
        self._uu_settings_tab = "general"
        self._uu_nav_items: dict[str, tuple[tk.Frame, tk.Label]] = {}
        self._uu_pages: dict[str, tk.Frame] = {}
        self.uu_body = tk.Frame(self.root, bg="#F5F6F8")
        self.uu_body.place(x=0, y=45, relwidth=1.0, height=1)
        self.uu_reminder = tk.Frame(self.root, bg="#FFF3CD", height=38)
        self.uu_reminder_label = tk.Label(self.uu_reminder, text="", bg="#FFF3CD", fg="#92400E", font=T.font(10, "bold"), anchor="w")
        self.uu_reminder_label.pack(side="left", padx=16, pady=6, fill="x", expand=True)
        self.uu_reminder_btn = T.make_button(self.uu_reminder, "断开连接", self._uu_disconnect_reminder, kind="danger", small=True)
        self.uu_reminder_btn.pack(side="right", padx=12, pady=4)
        try:
            self.root.after(0, self._uu_sync_body)
            self.root.bind("<Configure>", lambda _e: self._uu_sync_body(), add="+")
        except tk.TclError:
            pass
        self.uu_sidebar = tk.Frame(self.uu_body, bg="#FFFFFF", width=240)
        self.uu_sidebar.pack(side="left", fill="y")
        self.uu_sidebar.pack_propagate(False)
        tk.Frame(self.uu_body, bg="#E7EAF0", width=1).pack(side="left", fill="y")
        right = tk.Frame(self.uu_body, bg="#F5F6F8")
        right.pack(side="left", fill="both", expand=True)
        self._build_uu_sidebar(self.uu_sidebar)
        self.uu_pages_host = tk.Frame(right, bg="#F5F6F8")
        self.uu_pages_host.pack(fill="both", expand=True)
        self.uu_pages_host.grid_rowconfigure(0, weight=1)
        self.uu_pages_host.grid_columnconfigure(0, weight=1)
        builders = (
            ("devices", self._build_uu_devices),
            ("all", self._build_uu_all_devices),
            ("assist", self._build_uu_assist),
            ("history", self._build_uu_history),
            ("settings", self._build_uu_settings),
        )
        for key, builder in builders:
            page = tk.Frame(self.uu_pages_host, bg="#F5F6F8")
            page.grid(row=0, column=0, sticky="nsew")
            self._uu_pages[key] = page
            builder(page)
        self._uu_show_page("devices")

    def _build_uu_sidebar(self, parent: tk.Frame) -> None:
        brand = tk.Frame(parent, bg="#FFFFFF")
        brand.pack(fill="x", padx=16, pady=(16, 10))
        logo_path = resource_path(os.path.join("assets", "landesk.png"))
        if os.path.exists(logo_path):
            try:
                logo = Image.open(logo_path).convert("RGBA").resize((26, 26), Image.Resampling.LANCZOS)
                self._uu_logo = ImageTk.PhotoImage(logo)
                tk.Label(brand, image=self._uu_logo, bg="#FFFFFF").pack(side="left", padx=(0, 8))
            except Exception:
                pass
        T.make_label(brand, "蓝桌 LanDesk", size=11, weight="bold", fg="#1C1C1E", bg="#FFFFFF").pack(side="left")

        def section(text: str) -> None:
            T.make_label(parent, text, size=8, fg="#9AA3B2", bg="#FFFFFF").pack(anchor="w", padx=18, pady=(12, 4))

        def item(key: str, icon: str, label: str, indent: bool = False) -> None:
            row = tk.Frame(parent, bg="#FFFFFF", cursor="hand2")
            row.pack(fill="x", padx=10, pady=1)
            inner = tk.Frame(row, bg="#FFFFFF")
            inner.pack(fill="x", padx=12 if not indent else 30, pady=7)
            icon_label = tk.Label(inner, text=icon, fg="#6B7280", bg="#FFFFFF", font=T.font(10), width=2, anchor="w", cursor="hand2")
            icon_label.pack(side="left")
            text_label = tk.Label(inner, text=label, fg="#1C1C1E", bg="#FFFFFF", font=T.font(10, "normal"), anchor="w", cursor="hand2")
            text_label.pack(side="left", padx=(6, 0))
            for widget in (row, inner, icon_label, text_label):
                widget.bind("<Button-1>", lambda _e, k=key: self._uu_show_page(k))
                widget.bind("<Enter>", lambda _e, r=row, i=inner, il=icon_label, tl=text_label: self._uu_nav_hover(r, i, il, tl, True))
                widget.bind("<Leave>", lambda _e, r=row, i=inner, il=icon_label, tl=text_label, k=key: self._uu_nav_hover(r, i, il, tl, self._uu_nav_is_active(k)))
            self._uu_nav_items[key] = (inner, text_label)

        section("我的设备")
        item("devices", "▦", "我的设备")
        item("all", "▤", "全部设备")
        section("远程协助")
        item("assist", "✚", "开始协助")
        item("history", "◷", "连接历史")
        bottom = tk.Frame(parent, bg="#FFFFFF")
        bottom.pack(side="bottom", fill="x", pady=(0, 8))
        tk.Frame(bottom, bg="#E7EAF0", height=1).pack(fill="x", padx=16, pady=(0, 6))
        row = tk.Frame(bottom, bg="#FFFFFF", cursor="hand2")
        row.pack(fill="x", padx=10)
        inner = tk.Frame(row, bg="#FFFFFF")
        inner.pack(fill="x", padx=12, pady=7)
        il = tk.Label(inner, text="⚙", fg="#6B7280", bg="#FFFFFF", font=T.font(10), width=2, cursor="hand2")
        il.pack(side="left")
        tl = tk.Label(inner, text="设置", fg="#1C1C1E", bg="#FFFFFF", font=T.font(10), cursor="hand2")
        tl.pack(side="left", padx=(6, 0))
        for widget in (row, inner, il, tl):
            widget.bind("<Button-1>", lambda _e: self._uu_show_page("settings"))
            widget.bind("<Enter>", lambda _e: self._uu_nav_hover(row, inner, il, tl, True))
            widget.bind("<Leave>", lambda _e: self._uu_nav_hover(row, inner, il, tl, self._uu_nav_is_active("settings")))
        self._uu_nav_items["settings"] = (inner, tl)

    def _uu_sync_body(self) -> None:
        try:
            offset = 45 + (38 if getattr(self, "_uu_reminder_visible", False) else 0)
            if getattr(self, "_uu_reminder_visible", False) and hasattr(self, "uu_reminder"):
                self.uu_reminder.place(x=0, y=45, relwidth=1.0, height=38)
            elif hasattr(self, "uu_reminder"):
                self.uu_reminder.place_forget()
            h = max(120, int(self.root.winfo_height()) - offset)
            self.uu_body.place_configure(x=0, y=offset, relwidth=1.0, height=h)
        except tk.TclError:
            pass

    def _uu_disconnect_reminder(self) -> None:
        if self.server is not None:
            self.server.disconnect_all()
            self._set_host_note("已断开全部控制端连接。", T.AMBER)

    def _update_uu_reminder(self) -> None:
        clients = list(getattr(self, "_clients_snapshot", []) or [])
        if not clients:
            if getattr(self, "_uu_reminder_visible", False):
                self._uu_reminder_visible = False
                self._uu_sync_body()
                try:
                    self.root.title(E.APP_TITLE)
                except tk.TclError:
                    pass
            return
        controllers = [c for c in clients if str(c.get("mode") or "") == "control"]
        lead = controllers[0] if controllers else clients[0]
        try:
            start_text = time.strftime("%H:%M:%S", time.localtime(float(lead.get("connected_at") or time.time())))
        except Exception:
            start_text = time.strftime("%H:%M:%S")
        verb = "正在被远控中" if controllers else "正在被观看中"
        text = f"当前设备{verb} · 控制端 {lead.get('name') or '未知设备'} · 开始时间 {start_text}"
        if len(clients) > 1:
            text += f" · 共 {len(clients)} 个连接"
        try:
            self.uu_reminder_label.configure(text=text)
        except tk.TclError:
            return
        if not getattr(self, "_uu_reminder_visible", False):
            self._uu_reminder_visible = True
            self._uu_sync_body()
        try:
            base = E.APP_TITLE
            self.root.title(f"● {verb} - {base}")
        except tk.TclError:
            pass
        try:
            if self.root.state() == "iconic":
                flash_window(self.root.winfo_id())
        except Exception:
            pass

    def _uu_nav_is_active(self, key: str) -> bool:
        return getattr(self, "_uu_current_page", "") == key

    def _uu_nav_hover(self, row, inner, icon_label, text_label, active: bool) -> None:
        bg = "#EEF5FF" if active else ("#F6F8FB" if not active else "#F6F8FB")
        try:
            row.configure(bg=bg)
            inner.configure(bg=bg)
            icon_label.configure(bg=bg, fg="#0A84FF" if active else "#6B7280")
            text_label.configure(bg=bg, fg="#0A84FF" if active else "#1C1C1E")
        except tk.TclError:
            pass

    def _uu_show_page(self, key: str) -> None:
        page = self._uu_pages.get(key)
        if page is None:
            return
        page.tkraise()
        self._uu_current_page = key
        for nav_key, (inner, label) in self._uu_nav_items.items():
            active = nav_key == key
            bg = "#EEF5FF" if active else "#FFFFFF"
            fg = "#0A84FF" if active else "#1C1C1E"
            try:
                inner.configure(bg=bg)
                label.configure(bg=bg, fg=fg, font=T.font(10, "bold" if active else "normal"))
                for child in inner.winfo_children():
                    try:
                        child.configure(bg=bg, fg="#0A84FF" if active else "#6B7280")
                    except tk.TclError:
                        pass
            except tk.TclError:
                pass

    def _uu_page_title(self, parent: tk.Frame, title: str, subtitle: str = "") -> tk.Frame:
        head = tk.Frame(parent, bg="#F5F6F8")
        head.pack(fill="x", padx=26, pady=(20, 10))
        T.make_label(head, title, size=16, weight="bold", fg="#1C1C1E", bg="#F5F6F8").pack(anchor="w")
        if subtitle:
            T.make_label(head, subtitle, size=9, fg="#7C8494", bg="#F5F6F8").pack(anchor="w", pady=(4, 0))
        return head

    def _uu_preview_gradient(self, canvas: tk.Canvas, width: int, height: int) -> None:
        for y in range(height):
            t = y / max(1, height - 1)
            r = int(26 + 12 * t)
            g = int(92 + 40 * t)
            b = int(182 + 40 * t)
            canvas.create_line(0, y, width, y, fill=f"#{r:02x}{g:02x}{b:02x}")

    @staticmethod
    def _format_time_text(ts) -> str:
        try:
            value = float(ts or 0)
        except (TypeError, ValueError):
            value = 0.0
        if value <= 0:
            return "从未连接"
        try:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(value))
        except Exception:
            return "未知时间"

    def _device_online(self, device: dict) -> bool:
        if self._uu_demo:
            host = str(device.get("host") or "")
            return host == "192.168.1.20"
        host = str(device.get("host") or "")
        port = int(device.get("port") or DEFAULT_PORT)
        for item in self._discovered:
            if str(item.get("ip") or "") == host and int(item.get("port") or DEFAULT_PORT) == port:
                return True
        return False

    def _saved_devices(self) -> list[dict]:
        devices = [d for d in self.cfg.get("devices", []) if isinstance(d, dict) and str(d.get("name") or "").strip()]
        devices.sort(key=lambda d: float(d.get("last_time") or 0), reverse=True)
        return devices

    def _uu_rebuild_page(self, key: str) -> None:
        page = self._uu_pages.get(key)
        if page is None:
            return
        for child in list(page.winfo_children()):
            try:
                child.destroy()
            except tk.TclError:
                pass
        builders = {
            "devices": self._build_uu_devices,
            "all": self._build_uu_all_devices,
            "assist": self._build_uu_assist,
            "history": self._build_uu_history,
            "settings": self._build_uu_settings,
        }
        builder = builders.get(key)
        if builder is not None:
            builder(page)
            self._uu_show_page(key)

    def _uu_delete_device(self, device: dict) -> None:
        name = str(device.get("name") or "").strip()
        host = str(device.get("host") or "").strip()
        port = int(device.get("port") or DEFAULT_PORT)
        devices = [d for d in self.cfg.get("devices", []) if isinstance(d, dict)]
        self.cfg["devices"] = [
            d for d in devices
            if not (str(d.get("name") or "").strip() == name and str(d.get("host") or "").strip() == host and int(d.get("port") or DEFAULT_PORT) == port)
        ]
        save_config(self.cfg)
        self._set_connect_status(f"已删除设备记录：{name}。", T.MUTED)
        self._uu_rebuild_page("devices")

    def _uu_connect_device(self, device: dict, mode: str = "control") -> None:
        host = str(device.get("host") or "").strip()
        port = int(device.get("port") or DEFAULT_PORT)
        if not host:
            self._set_connect_status("该设备没有保存地址，请重新扫描或手动添加。", T.AMBER)
            return
        self.ip_var.set(host)
        self.port_var.set(str(port))
        self.connect_to(host, port, mode)

    def _uu_device_power(self, device: dict, action: Optional[str] = None) -> None:
        name = str(device.get("alias") or device.get("name") or "远端电脑")
        actions = [
            ("lock", "锁定"), ("reboot", "重启"), ("shutdown", "关机"),
            ("sleep", "睡眠"), ("logoff", "注销"), ("wol", "远程开机(WOL)"),
        ]
        if action is None:
            win = tk.Toplevel(self.root)
            win.title(f"电源操作 · {name}")
            win.configure(bg=T.BG)
            win.geometry("360x300")
            body = tk.Frame(win, bg=T.CARD)
            body.pack(fill="both", expand=True, padx=14, pady=14)
            T.make_label(body, f"对 {name} 执行电源操作", size=11, weight="bold").pack(anchor="w", pady=(0, 4))
            T.make_label(body, "关机、重启会在确认后 5 秒执行；远程开机使用已保存的物理地址。", size=9, fg=T.MUTED, wraplength=310, justify="left").pack(anchor="w", pady=(0, 10))
            for key, label in actions:
                def run(k=key):
                    win.destroy()
                    self._uu_device_power(device, k)
                T.make_button(body, label, run, kind="secondary").pack(fill="x", pady=3)
            T.make_button(body, "取消", win.destroy, kind="ghost").pack(fill="x", pady=(8, 0))
            return
        if action == "wol":
            mac = str(device.get("mac") or "").strip()
            if not mac:
                mac = simpledialog.askstring("远程开机", "请输入该电脑的 MAC 地址（例如 00:11:22:33:44:55）：", parent=self.root) or ""
            if not mac:
                return
            ok = send_magic_packet(mac)
            if ok:
                device["mac"] = mac
                save_config(self.cfg)
                self._set_connect_status(f"已向 {name} 发送远程开机包。", T.GREEN)
            else:
                self._set_connect_status("远程开机包发送失败，请检查网络和 MAC 地址。", T.RED)
            return
        label = dict(actions).get(action, action)
        if action in ("shutdown", "reboot"):
            confirmed = messagebox.askyesno(
                "确认电源操作",
                f"确定要{label}远程电脑“{name}”吗？\n\n将在 5 秒倒计时后执行，请确认已保存工作。",
                parent=self.root,
            )
            if not confirmed:
                return
        self._pending_power_action = action
        self._pending_power_target = (str(device.get("host") or "").strip(), int(device.get("port") or DEFAULT_PORT))
        self._uu_connect_device(device, "control")

    def _build_uu_devices(self, page: tk.Frame) -> None:
        wrap = T.ScrollableFrame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        body = wrap.body
        top = tk.Frame(body, bg="#F5F6F8")
        top.pack(fill="x", padx=26, pady=(18, 10))
        T.make_label(top, "我的设备", size=16, weight="bold", fg="#111827", bg="#F5F6F8").pack(side="left")
        T.make_label(top, f"  ·  已保存 {len(self._saved_devices())} 台", size=9, fg="#7C8494", bg="#F5F6F8").pack(side="left")
        T.make_button(top, "扫描局域网", lambda: self._uu_scan_lan(), kind="secondary", small=True).pack(side="right")

        devices = self._saved_devices()
        if not devices:
            empty = self._uu_card(body)
            empty.pack(fill="both", expand=True, padx=26, pady=(10, 20))
            canvas = tk.Canvas(empty, height=200, bg="#FFFFFF", highlightthickness=0)
            canvas.pack(fill="x", pady=(26, 0))
            self._uu_draw_empty_devices(canvas)
            T.make_label(empty, "还没有连接过的设备，去全部设备添加或扫描局域网", size=10, fg="#4B5563", bg="#FFFFFF").pack(pady=(8, 6))
            T.make_label(empty, "成功连接后的设备会自动保存在这里，可展开查看地址和快捷操作。", size=8, fg="#7C8494", bg="#FFFFFF").pack(pady=(0, 10))
            T.make_button(empty, "去全部设备", lambda: self._uu_show_page("all"), kind="primary", small=True).pack(pady=(0, 28))
            return

        if self._uu_demo and self._uu_expanded_device is None:
            first = devices[0]
            self._uu_expanded_device = f"{first.get('name')}|{first.get('host')}|{first.get('port')}"
        for device in devices[:30]:
            key = f"{device.get('name')}|{device.get('host')}|{device.get('port')}"
            expanded = key == self._uu_expanded_device
            name = str(device.get("alias") or device.get("name") or "未知设备")
            raw_addr = format_host_port(str(device.get("host") or ""), int(device.get("port") or DEFAULT_PORT))
            masked_addr = mask_address(raw_addr)
            last_time = self._format_time_text(device.get("last_time"))
            online = self._device_online(device)
            card = self._uu_card(body)
            card.pack(fill="x", padx=26, pady=4)
            row = tk.Frame(card, bg="#FFFFFF", cursor="hand2")
            row.pack(fill="x", padx=14, pady=10)
            left = tk.Frame(row, bg="#FFFFFF")
            left.pack(side="left", fill="x", expand=True)
            title_row = tk.Frame(left, bg="#FFFFFF")
            title_row.pack(anchor="w")
            icon = tk.Label(title_row, text="▣", fg="#0A84FF", bg="#FFFFFF", font=T.font(11))
            icon.pack(side="left", padx=(0, 6))
            T.make_label(title_row, name, size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(side="left")
            status_text = "在线" if online else "离线"
            status_color = "#16A34A" if online else "#9AA3B2"
            status_bg = "#EAF8EF" if online else "#F2F4F7"
            tk.Label(title_row, text=status_text, fg=status_color, bg=status_bg, font=T.font(8, "bold"), padx=6, pady=1).pack(side="left", padx=(8, 0))
            info_text = f"{masked_addr}  ·  最近连接 {last_time}"
            T.make_label(left, info_text, size=8, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", pady=(3, 0))
            arrow = tk.Label(row, text="收起" if expanded else "展开", fg="#0A84FF", bg="#FFFFFF", font=T.font(9, "bold"), width=4, cursor="hand2")
            arrow.pack(side="right")
            def toggle(_e=None, k=key):
                self._uu_expanded_device = None if self._uu_expanded_device == k else k
                self._uu_rebuild_page("devices")
            for w in (card, row, left, title_row, icon, arrow):
                w.bind("<Button-1>", toggle)
            if not expanded:
                continue
            detail = tk.Frame(card, bg="#F8FAFC")
            detail.pack(fill="x", padx=10, pady=(0, 10))
            addr_row = tk.Frame(detail, bg="#F8FAFC")
            addr_row.pack(fill="x", padx=10, pady=(8, 2))
            T.make_label(addr_row, "地址", size=8, fg="#7C8494", bg="#F8FAFC").pack(side="left")
            addr_label = tk.Label(addr_row, text=masked_addr, fg="#111827", bg="#F8FAFC", font=T.font(10, "bold"))
            addr_label.pack(side="left", padx=(8, 4))
            shown = {"v": False}
            def toggle_addr(lbl=addr_label, raw=raw_addr, st=shown):
                st["v"] = not st["v"]
                lbl.configure(text=raw if st["v"] else mask_address(raw))
            self._uu_flat_button(addr_row, "显示", toggle_addr, fg="#0A84FF", bg="#F8FAFC", hover="#EEF2F8", padx=4, pady=0).pack(side="left")
            def copy_addr(raw=raw_addr):
                try:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(raw)
                    self.root.update_idletasks()
                except Exception:
                    pass
                self._set_connect_status("完整地址已复制到剪贴板。", T.GREEN)
            self._uu_flat_button(addr_row, "复制", copy_addr, fg="#0A84FF", bg="#F8FAFC", hover="#EEF2F8", padx=4, pady=0).pack(side="left")
            meta = f"端口 {int(device.get('port') or DEFAULT_PORT)}   ·   最近连接 {last_time}   ·   已连接 {int(device.get('connect_count') or 0)} 次"
            T.make_label(detail, meta, size=8, fg="#7C8494", bg="#F8FAFC").pack(anchor="w", padx=10, pady=(4, 6))
            act = tk.Frame(detail, bg="#F8FAFC")
            act.pack(fill="x", padx=10, pady=(0, 8))
            for label_text, cb in (
                ("进入桌面", lambda d=device: self._uu_connect_device(d, "control")),
                ("仅观看", lambda d=device: self._uu_connect_device(d, "view")),
                ("文件传输", lambda d=device: self._uu_connect_device(d, "control")),
                ("终端", lambda d=device: self._uu_connect_device(d, "control")),
                ("电源", lambda d=device: self._uu_device_power(d)),
            ):
                T.make_button(act, label_text, cb, kind="secondary", small=True).pack(side="left", padx=(0, 6), pady=2)
            T.make_button(act, "删除记录", lambda d=device: self._uu_delete_device(d), kind="ghost", small=True).pack(side="right", padx=(6, 0), pady=2)

    def _uu_draw_empty_devices(self, canvas: tk.Canvas) -> None:
        canvas.delete("all")
        canvas.create_rectangle(160, 54, 330, 154, outline="#A8CCFF", width=2, fill="#F2F8FF")
        canvas.create_rectangle(183, 76, 307, 132, outline="#8DC4FF", width=2, fill="#DFEEFF")
        canvas.create_rectangle(197, 88, 239, 120, fill="#BFDDFF", outline="")
        canvas.create_line(258, 88, 294, 88, fill="#8DC4FF", width=5)
        canvas.create_line(258, 102, 288, 102, fill="#8DC4FF", width=5)
        canvas.create_line(258, 116, 280, 116, fill="#8DC4FF", width=5)
        canvas.create_oval(286, 126, 314, 154, fill="#0A84FF", outline="")
        canvas.create_line(300, 134, 300, 146, fill="#FFFFFF", width=3)
        canvas.create_line(294, 140, 306, 140, fill="#FFFFFF", width=3)

    def _uu_scan_lan(self) -> None:
        if self._manual_scanning:
            return
        self._manual_scanning = True
        try:
            if hasattr(self, "_uu_scan_status"):
                self._uu_scan_status.configure(text="正在扫描局域网…", fg=T.ACCENT)
            if hasattr(self, "_uu_scan_btn"):
                self._uu_scan_btn.configure(state="disabled")
        except tk.TclError:
            pass
        def worker():
            try:
                hosts = discover_hosts(timeout=1.5)
            except Exception:
                hosts = []
            self._manual_scan_queue.put(hosts)
        threading.Thread(target=worker, name="LanDeskManualScan", daemon=True).start()

    def _uu_apply_scan_result(self, hosts: list[dict]) -> None:
        self._manual_scanning = False
        self._discovered = hosts
        self._uu_last_scan_time = time.time()
        if hasattr(self, "_uu_scan_btn"):
            try:
                self._uu_scan_btn.configure(state="normal")
            except tk.TclError:
                pass
        if hasattr(self, "_uu_scan_status"):
            try:
                self._uu_scan_status.configure(text=f"共发现 {len(hosts)} 台设备 · 最近扫描 {time.strftime('%H:%M:%S')}", fg=T.MUTED)
            except tk.TclError:
                pass
        if hasattr(self, "_uu_scan_results") and hasattr(self, "_uu_scan_results_frame"):
            frame = self._uu_scan_results_frame
            for child in list(frame.winfo_children()):
                try:
                    child.destroy()
                except tk.TclError:
                    pass
            if not hosts:
                T.make_label(frame, "未发现在线设备，请确认同一局域网、被控端已开启并允许远程控制。", size=9, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", padx=8, pady=12)
                return
            for host in hosts:
                self._uu_add_scan_row(frame, host)

    def _uu_add_scan_row(self, parent: tk.Frame, host: dict) -> None:
        name = str(host.get("name") or "未知设备")
        ip = str(host.get("ip") or "")
        port = int(host.get("port") or DEFAULT_PORT)
        raw = format_host_port(ip, port)
        masked = mask_address(raw)
        allow = bool(host.get("allow_control", True))
        row = tk.Frame(parent, bg="#FFFFFF", cursor="hand2")
        row.pack(fill="x", padx=8, pady=2)
        left = tk.Frame(row, bg="#FFFFFF")
        left.pack(side="left", fill="x", expand=True)
        T.make_label(left, f"{name}  ·  端口 {port}  ·  {'可控制' if allow else '仅观看'}", size=9, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w")
        addr_row = tk.Frame(left, bg="#FFFFFF")
        addr_row.pack(anchor="w")
        lbl = tk.Label(addr_row, text=masked, fg="#4B5563", bg="#FFFFFF", font=T.font(8))
        lbl.pack(side="left")
        st = {"v": False}
        def toggle(lbl=lbl, raw=raw, st=st):
            st["v"] = not st["v"]
            lbl.configure(text=raw if st["v"] else mask_address(raw))
        self._uu_flat_button(addr_row, "显示", toggle, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=3, pady=0).pack(side="left", padx=(6, 0))
        def copy(raw=raw):
            try:
                self.root.clipboard_clear(); self.root.clipboard_append(raw); self.root.update_idletasks()
            except Exception:
                pass
            self._set_connect_status("完整地址已复制到剪贴板。", T.GREEN)
        self._uu_flat_button(addr_row, "复制", copy, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=3, pady=0).pack(side="left")
        def connect(_e=None, ip=ip, port=port, allow=allow):
            self.connect_to(ip, port, "control" if allow else "view")
        for w in (row, left, lbl):
            w.bind("<Double-Button-1>", connect)
        T.make_button(row, "连接", connect, kind="secondary", small=True).pack(side="right")

    def _uu_action_hover(self, item, icon_label, text_label, active: bool) -> None:
        bg = "#F5F8FF" if active else "#FFFFFF"
        try:
            item.configure(bg=bg)
            icon_label.configure(bg=bg, fg="#0A84FF" if active else "#6B7280")
            text_label.configure(bg=bg, fg="#2563EB" if active else "#4B5563")
        except tk.TclError:
            pass

    def _uu_enter_device(self) -> None:
        target = self.ip_var.get().strip()
        if not target:
            self._set_connect_status("请先在“全部设备”中填写设备地址。", T.MUTED)
            self._uu_show_page("all")
            return
        self._uu_show_page("devices")
        try:
            self._on_connect()
        except Exception:
            pass

    def _uu_watch_mode(self) -> None:
        self.mode_var.set("view")
        try:
            self._on_mode_change()
        except Exception:
            pass
        if self.viewer is not None:
            self.viewer.set_mode("view") if hasattr(self.viewer, "set_mode") else None
        self._set_connect_status("已切换到观看模式。", T.MUTED)

    def _uu_addr_row(self, parent: tk.Frame, title: str, raw: str, bg: str = "#FFFFFF") -> None:
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", padx=16, pady=(4, 0))
        T.make_label(row, title, size=9, fg="#7C8494", bg=bg, width=10, anchor="w").pack(side="left")
        masked = mask_address(raw)
        lbl = tk.Label(row, text=masked, fg="#111827", bg=bg, font=T.font(10, "bold"))
        lbl.pack(side="left", padx=(8, 4))
        st = {"shown": False}
        def toggle(lbl=lbl, raw=raw, st=st):
            st["shown"] = not st["shown"]
            lbl.configure(text=raw if st["shown"] else mask_address(raw))
        self._uu_flat_button(row, "显示", toggle, fg="#0A84FF", bg=bg, hover="#F3F4F6", padx=4, pady=0).pack(side="left")
        def copy(raw=raw):
            try:
                self.root.clipboard_clear(); self.root.clipboard_append(raw); self.root.update_idletasks()
            except Exception:
                pass
            self._set_connect_status("完整地址已复制到剪贴板。", T.GREEN)
        self._uu_flat_button(row, "复制", copy, fg="#0A84FF", bg=bg, hover="#F3F4F6", padx=4, pady=0).pack(side="left")

    def _uu_guide_canvas(self, parent: tk.Frame) -> None:
        c = tk.Canvas(parent, height=92, bg="#FFFFFF", highlightthickness=0)
        c.pack(fill="x", padx=12, pady=(6, 2))
        labels = ["开启允许远控", "查看地址/密码", "输入地址连接", "扫描并双击"]
        for i in range(4):
            x = 20 + i * 155
            c.create_oval(x, 6, x + 28, 34, fill="#0A84FF", outline="")
            c.create_text(x + 14, 20, text=str(i + 1), fill="#FFFFFF", font=T.font(9, "bold"))
            bx, by = x + 38, 4
            c.create_rectangle(bx, by, bx + 66, by + 44, outline="#BFDBFE", width=2, fill="#F0F7FF")
            if i == 0:
                c.create_oval(bx + 23, by + 10, bx + 43, by + 30, outline="#2563EB", width=3)
                c.create_line(bx + 33, by + 8, bx + 33, by + 20, fill="#2563EB", width=3)
            elif i == 1:
                c.create_rectangle(bx + 14, by + 9, bx + 52, by + 30, outline="#2563EB", width=2, fill="#FFFFFF")
                c.create_line(bx + 33, by + 33, bx + 33, by + 37, fill="#2563EB", width=2)
                c.create_line(bx + 24, by + 37, bx + 42, by + 37, fill="#2563EB", width=2)
            elif i == 2:
                c.create_rectangle(bx + 10, by + 12, bx + 56, by + 32, outline="#2563EB", width=2, fill="#FFFFFF")
                for r in range(2):
                    for col in range(4):
                        c.create_rectangle(bx + 15 + col * 9, by + 16 + r * 7, bx + 21 + col * 9, by + 21 + r * 7, fill="#93C5FD", outline="")
            else:
                c.create_oval(bx + 19, by + 8, bx + 41, by + 30, outline="#2563EB", width=3)
                c.create_line(bx + 38, by + 27, bx + 50, by + 37, fill="#2563EB", width=3)
            c.create_text(x, 60, text=labels[i], anchor="w", fill="#4B5563", font=T.font(8, "bold"))
            if i < 3:
                c.create_line(x + 106, 26, x + 145, 26, fill="#A8CCFF", width=2, arrow=tk.LAST)
        c.configure(scrollregion=(0, 0, 660, 84))

    def _build_uu_all_devices(self, page: tk.Frame) -> None:
        wrap = T.ScrollableFrame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        body = wrap.body
        self._uu_page_title(body, "全部设备")

        local = self._uu_card(body)
        local.pack(fill="x", padx=26, pady=(0, 10))
        T.make_label(local, "本机地址", size=11, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w", padx=16, pady=(12, 2))
        T.make_label(local, "把本机地址发给对方，或在另一台设备输入该地址。地址默认隐藏，点“显示”查看完整地址，点“复制”复制完整地址。", size=8, fg="#7C8494", bg="#FFFFFF", wraplength=900, justify="left").pack(anchor="w", padx=16, pady=(0, 4))
        port = int(self.cfg.get("port", DEFAULT_PORT))
        ipv4_raw = format_host_port(self._uu_local_ip, port)
        self._uu_addr_row(local, "局域网 IPv4", ipv4_raw)
        if E.SUPPORTS_PUBLIC_IPV6:
            v6 = self._uu_ipv6_list()
            if v6:
                self._uu_addr_row(local, "公网 IPv6", format_host_port(v6[0], port))
            else:
                T.make_label(local, "公网 IPv6", size=9, fg="#7C8494", bg="#FFFFFF", width=10, anchor="w").pack(anchor="w", padx=16, pady=(4, 0))
                T.make_label(local, "未检测到公网 IPv6 地址", size=9, fg="#9AA3B2", bg="#FFFFFF").pack(anchor="w", padx=48, pady=(0, 0))
        T.make_label(local, "", size=2, bg="#FFFFFF").pack()

        guide = self._uu_card(body)
        guide.pack(fill="x", padx=26, pady=(0, 10))
        ghead = tk.Frame(guide, bg="#FFFFFF")
        ghead.pack(fill="x", padx=16, pady=(10, 0))
        T.make_label(ghead, "如何添加设备", size=11, weight="bold", fg="#111827", bg="#FFFFFF").pack(side="left")
        guide_open = {"v": True}
        guide_body = tk.Frame(guide, bg="#FFFFFF")
        def toggle_guide():
            guide_open["v"] = not guide_open["v"]
            if guide_open["v"]:
                guide_body.pack(fill="x")
                guide_btn.configure(text="收起")
            else:
                guide_body.pack_forget()
                guide_btn.configure(text="展开")
        guide_btn = T.make_button(ghead, "收起", toggle_guide, kind="secondary", small=True)
        guide_btn.pack(side="right")
        guide_body.pack(fill="x", pady=(0, 8))
        self._uu_guide_canvas(guide_body)
        steps = [
            "① 被控端打开蓝桌，在“开始协助”页开启“允许他人远程协助”。",
            "② 被控端查看本机地址（IPv4 / IPv6 或 landesk:// 链接）与访问密码。",
            "③ 主控端输入地址:端口，或粘贴 landesk:// 链接，点击“连接”。",
            "④ 同一局域网可点“扫描局域网”自动发现并双击连接；地址默认掩码，可通过“显示/复制”查看完整地址。",
        ]
        for line in steps:
            T.make_label(guide_body, line, size=9, fg="#4B5563", bg="#FFFFFF", wraplength=950, justify="left").pack(anchor="w", padx=16, pady=1)

        scan = self._uu_card(body)
        scan.pack(fill="x", padx=26, pady=(0, 12))
        shead = tk.Frame(scan, bg="#FFFFFF")
        shead.pack(fill="x", padx=16, pady=(12, 2))
        T.make_label(shead, "局域网设备扫描", size=11, weight="bold", fg="#111827", bg="#FFFFFF").pack(side="left")
        self._uu_scan_btn = T.make_button(shead, "扫描局域网", self._uu_scan_lan, kind="primary", small=True)
        self._uu_scan_btn.pack(side="right")
        self._uu_scan_status = T.make_label(scan, "尚未扫描。点击“扫描局域网”查找同一局域网内已开启被控的电脑。", size=8, fg="#7C8494", bg="#FFFFFF")
        self._uu_scan_status.pack(anchor="w", padx=16, pady=(0, 4))
        results_outer = tk.Frame(scan, bg="#FFFFFF")
        results_outer.pack(fill="x", padx=10, pady=(2, 10))
        scan_canvas = tk.Canvas(results_outer, height=210, bg="#FFFFFF", highlightthickness=0)
        scan_scroll = tk.Scrollbar(results_outer, orient="vertical", command=scan_canvas.yview)
        scan_canvas.configure(yscrollcommand=scan_scroll.set)
        scan_scroll.pack(side="right", fill="y")
        scan_canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(scan_canvas, bg="#FFFFFF")
        win_id = scan_canvas.create_window((0, 0), window=inner, anchor="nw")
        def on_inner(_e=None):
            scan_canvas.configure(scrollregion=scan_canvas.bbox("all"))
        def on_canvas(event):
            scan_canvas.itemconfigure(win_id, width=event.width)
        inner.bind("<Configure>", on_inner)
        scan_canvas.bind("<Configure>", on_canvas)
        self._uu_scan_results = scan_canvas
        self._uu_scan_results_frame = inner
        T.make_label(inner, "扫描结果会显示在这里，设备较多时可在框内滚动。", size=9, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", padx=8, pady=12)
        if self._uu_demo:
            demo_hosts = [
                {"name": "DESKTOP-DEMO01", "ip": "192.168.1.20", "port": 8765, "allow_control": True},
                {"name": "DESKTOP-DEMO02", "ip": "192.168.1.21", "port": 8765, "allow_control": True},
                {"name": "DESKTOP-DEMO03", "ip": "192.168.1.22", "port": 8765, "allow_control": False},
            ]
            self.root.after(0, lambda: self._uu_apply_scan_result(demo_hosts))

        manual = self._uu_card(body)
        manual.pack(fill="x", padx=26, pady=(4, 18))
        T.make_label(manual, "手动连接", size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w", padx=16, pady=(12, 6))
        form = tk.Frame(manual, bg="#FFFFFF")
        form.pack(fill="x", padx=16, pady=(0, 12))
        T.make_label(form, "地址", size=9, fg="#7C8494", bg="#FFFFFF").pack(side="left")
        ip_entry = T.make_entry(form, self.ip_var, width=28)
        ip_entry.pack(side="left", padx=(8, 6), ipady=4)
        T.make_label(form, "端口", size=9, fg="#7C8494", bg="#FFFFFF").pack(side="left")
        port_entry = T.make_entry(form, self.port_var, width=7)
        port_entry.pack(side="left", padx=(8, 8), ipady=4)
        T.make_button(form, "粘贴", self._on_paste_addr, kind="secondary", small=True).pack(side="left", padx=(0, 6))
        T.make_button(form, "连接", self._on_connect, kind="primary", small=True).pack(side="left")
        if not self._saved_devices():
            T.make_label(body, "把常连的电脑保存到“我的设备”，下次打开可直接展开进入桌面。", size=8, fg="#9AA3B2", bg="#F5F6F8").pack(anchor="w", padx=28, pady=(0, 18))

    def _uu_device_row(self, parent: tk.Frame, icon: str, name: str, tag: str, address) -> None:
        card = self._uu_card(parent)
        card.pack(fill="x", padx=26, pady=3)
        inner = tk.Frame(card, bg="#FFFFFF", cursor="hand2")
        inner.pack(fill="x", padx=12, pady=9)
        badge = tk.Label(inner, text=icon, bg="#E8F1FF", fg="#0A84FF", font=T.font(12), width=2, height=1)
        badge.pack(side="left", padx=(0, 10), ipadx=3, ipady=4)
        T.make_label(inner, name, size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(side="left")
        if tag:
            color = "#0A84FF" if tag == "本机" else "#16A34A"
            bg = "#E8F1FF" if tag == "本机" else "#EAF8EF"
            tk.Label(inner, text=tag, fg=color, bg=bg, font=T.font(8), padx=6, pady=2).pack(side="left", padx=(8, 0))
        T.make_label(inner, "ⓘ", size=10, fg="#9AA3B2", bg="#FFFFFF").pack(side="right", padx=(8, 4))
        T.make_label(inner, "›", size=14, fg="#9AA3B2", bg="#FFFFFF").pack(side="right")
        if address and isinstance(address, str):
            state = {"shown": False}
            address_label = tk.Label(inner, text=mask_address(address), fg="#7C8494", bg="#FFFFFF", font=T.font(9))
            address_label.pack(side="left", padx=(12, 0))
            def toggle_addr(lbl=address_label, raw=address, st=state):
                st["shown"] = not st["shown"]
                lbl.configure(text=raw if st["shown"] else mask_address(raw))
            def copy_addr(raw=address):
                try:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(raw)
                    self.root.update_idletasks()
                except Exception:
                    pass
                self._set_connect_status("设备地址已复制到剪贴板。", T.GREEN)
            self._uu_flat_button(inner, "显示", toggle_addr, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=4, pady=0).pack(side="left", padx=(8, 0))
            self._uu_flat_button(inner, "复制", copy_addr, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=4, pady=0).pack(side="left")

            def choose(a=address):
                self.ip_var.set(a)
                self.port_var.set(str(self.cfg.get("port", DEFAULT_PORT)))
                self._uu_show_page("devices")
            for widget in (card, inner):
                widget.bind("<Button-1>", lambda _e: choose())

    def _uu_ipv6_list(self) -> list[str]:
        if self._uu_demo:
            return ["240e:3b:2f00:1234:5678:9abc:def0:1"]
        try:
            return [ip for ip in get_local_ipv6() if self._is_public_ipv6(ip)]
        except Exception:
            return []

    def _uu_password_policy_tick(self) -> None:
        if self._closing:
            return
        try:
            if ensure_password(self.cfg):
                save_config(self.cfg)
                if self.server is not None:
                    self.server.set_password(str(self.cfg.get("password") or ""))
                self._uu_refresh_password_label()
                self._schedule_password_clock()
        except Exception:
            pass
        try:
            self.root.after(30000, self._uu_password_policy_tick)
        except tk.TclError:
            pass

    def _schedule_password_clock(self) -> None:
        try:
            if getattr(self, "_password_clock_after", None):
                self.root.after_cancel(self._password_clock_after)
        except Exception:
            pass
        next_ts = float(self.cfg.get("password_updated") or 0) + 3600
        delay = 3600
        policy = str(self.cfg.get("password_policy") or "disconnect")
        if policy in ("12h", "24h"):
            delay = 12 * 3600 if policy == "12h" else 24 * 3600
            next_ts = float(self.cfg.get("password_updated") or 0) + delay
        elif policy == "hourly":
            delay = 3600
            next_ts = float(self.cfg.get("password_updated") or 0) + delay
        else:
            return
        ms = max(1000, int((next_ts - time.time()) * 1000))
        try:
            self._password_clock_after = self.root.after(ms, self._uu_password_policy_tick)
        except Exception:
            pass

    def _uu_password_text(self) -> str:
        code = str(self.cfg.get("password") or "")
        if not bool(self.cfg.get("password_enabled")):
            return "未开启"
        if not code:
            return "未设置"
        if not self._uu_password_visible:
            return "••••••"
        return code

    def _uu_refresh_password_label(self) -> None:
        if hasattr(self, "_uu_password_value"):
            self._uu_password_value.configure(text=self._uu_password_text())
        try:
            if hasattr(self, "_uu_password_enabled"):
                self._uu_password_enabled.set(bool(self.cfg.get("password_enabled")))
            if hasattr(self, "_uu_password_policy_var"):
                self._uu_password_policy_var.set(POLICY_LABELS.get(str(self.cfg.get("password_policy") or "disconnect"), POLICY_LABELS["disconnect"]))
            if hasattr(self, "_uu_password_mode_label"):
                mode_name = "自定义密码" if str(self.cfg.get("password_mode") or "random") == "custom" else "随机密码"
                self._uu_password_mode_label.configure(text=mode_name)
        except tk.TclError:
            pass

    def _uu_toggle_password(self) -> None:
        self._uu_password_visible = not self._uu_password_visible
        self._uu_refresh_password_label()

    def _uu_toggle_password_enabled(self) -> None:
        enabled = bool(self._uu_password_enabled.get())
        self.cfg["password_enabled"] = enabled
        if enabled:
            custom = str(self.cfg.get("password_custom") or "").strip()
            if str(self.cfg.get("password_mode") or "random") == "custom" and custom:
                self.cfg["password"] = custom
            else:
                ensure_password(self.cfg, force=True)
            self._schedule_password_clock()
        else:
            self.cfg["password"] = ""
        save_config(self.cfg)
        if self.server is not None:
            self.server.set_password(str(self.cfg.get("password") or ""))
        self._uu_password_visible = False
        self._uu_refresh_password_label()
        self._set_connect_status("访问密码已开启。" if enabled else "访问密码已关闭，局域网内可直接连接。", T.GREEN if enabled else T.MUTED)

    def _uu_refresh_code(self) -> None:
        if str(self.cfg.get("password_mode") or "random") == "custom":
            self._set_connect_status("当前为自定义密码，不会自动刷新。", T.AMBER)
            return
        if not bool(self.cfg.get("password_enabled")):
            self._uu_password_enabled.set(True)
            self._uu_toggle_password_enabled()
            return
        ensure_password(self.cfg, force=True)
        save_config(self.cfg)
        if self.server is not None:
            self.server.set_password(str(self.cfg.get("password") or ""))
        self._uu_password_visible = True
        self._uu_refresh_password_label()
        self._schedule_password_clock()
        self._set_connect_status("已生成新的访问密码，旧密码立即失效。", T.ACCENT)

    def _uu_on_password_policy_change(self, _value=None) -> None:
        label = self._uu_password_policy_var.get()
        policy = next((k for k, v in POLICY_LABELS.items() if v == label), "disconnect")
        self.cfg["password_policy"] = policy
        if bool(self.cfg.get("password_enabled")) and str(self.cfg.get("password_mode") or "random") == "random":
            self.cfg["password_updated"] = time.time()
            if not self.cfg.get("password"):
                ensure_password(self.cfg, force=True)
        save_config(self.cfg)
        if self.server is not None:
            self.server.set_password(str(self.cfg.get("password") or ""))
        self._uu_refresh_password_label()
        self._schedule_password_clock()

    def _uu_custom_password(self) -> None:
        current = str(self.cfg.get("password") or "")
        value = simpledialog.askstring("自定义密码", "请输入访问密码（4–32 位，建议字母和数字混合）：", initialvalue=current, parent=self.root)
        if value is None:
            return
        value = value.strip()
        if len(value) < 4 or len(value) > 32:
            messagebox.showwarning("密码长度不符", "访问密码长度需为 4–32 位。", parent=self.root)
            return
        self.cfg["password_enabled"] = True
        self.cfg["password_mode"] = "custom"
        self.cfg["password_custom"] = value
        self.cfg["password"] = value
        self.cfg["password_updated"] = time.time()
        save_config(self.cfg)
        if self.server is not None:
            self.server.set_password(value)
        self._uu_password_visible = True
        self._uu_refresh_password_label()
        self._set_connect_status("已保存自定义访问密码。", T.GREEN)

    def _uu_share_address(self) -> str:
        host = str(self._uu_local_ip or self.host_name)
        if E.SUPPORTS_PUBLIC_IPV6:
            v6 = self._uu_ipv6_list()
            if v6:
                host = v6[0]
        port = int(self.cfg.get("port", DEFAULT_PORT))
        return format_host_port(host, port)

    def _uu_copy_share(self) -> None:
        address = self._uu_share_address()
        password = str(self.cfg.get("password") or "")
        enabled = bool(self.cfg.get("password_enabled"))
        text = share_text(address, password, enabled)
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
        except Exception:
            pass
        self._set_connect_status("已复制完整地址" + ("和访问密码。" if enabled and password else "。"), T.GREEN)

    def _build_uu_assist(self, page: tk.Frame) -> None:
        wrap = T.ScrollableFrame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        body = wrap.body
        self._uu_page_title(body, "远程协助")

        card = self._uu_card(body)
        card.pack(fill="x", padx=26, pady=(0, 12))
        head = tk.Frame(card, bg="#FFFFFF")
        head.pack(fill="x", padx=16, pady=(12, 4))
        T.make_label(head, "本设备", size=11, weight="bold", fg="#111827", bg="#FFFFFF").pack(side="left")
        T.make_label(head, "允许他人远程协助", size=9, fg="#7C8494", bg="#FFFFFF").pack(side="right", padx=(0, 8))
        self._uu_assist_enabled = tk.BooleanVar(value=bool(self.host_running))
        try:
            T.ToggleSwitch(head, self._uu_assist_enabled, command=self._uu_toggle_assist_host, bg="#FFFFFF").pack(side="right")
        except Exception:
            pass
        info = tk.Frame(card, bg="#FFFFFF")
        info.pack(fill="x", padx=16, pady=(4, 12))
        info.grid_columnconfigure(1, weight=1)
        T.make_label(info, "本机地址", size=9, fg="#7C8494", bg="#FFFFFF").grid(row=0, column=0, sticky="w", pady=(0, 2))
        idrow = tk.Frame(info, bg="#FFFFFF")
        idrow.grid(row=1, column=0, sticky="w")
        self._uu_assist_ip_label = tk.Label(
            idrow, text=mask_address(self._uu_local_ip), fg="#111827", bg="#FFFFFF",
            font=T.font(14, "bold"),
        )
        self._uu_assist_ip_label.pack(side="left")
        self._uu_flat_button(idrow, "显示", self._uu_toggle_assist_ip, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=4, pady=0).pack(side="left", padx=(8, 0))
        self._uu_flat_button(idrow, "复制", self._uu_copy_assist_ip, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=4, pady=0).pack(side="left")
        pwd = tk.Frame(card, bg="#FFFFFF")
        pwd.pack(fill="x", padx=16, pady=(0, 12))
        phead = tk.Frame(pwd, bg="#FFFFFF")
        phead.pack(fill="x")
        T.make_label(phead, "访问密码", size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(side="left")
        T.make_label(phead, "允许使用访问密码", size=9, fg="#7C8494", bg="#FFFFFF").pack(side="right", padx=(0, 8))
        self._uu_password_enabled = tk.BooleanVar(value=bool(self.cfg.get("password_enabled")))
        try:
            T.ToggleSwitch(phead, self._uu_password_enabled, command=self._uu_toggle_password_enabled, bg="#FFFFFF").pack(side="right")
        except Exception:
            pass
        prow = tk.Frame(pwd, bg="#FFFFFF")
        prow.pack(fill="x", pady=(8, 0))
        self._uu_password_value = tk.Label(prow, text=self._uu_password_text(), fg="#111827", bg="#FFFFFF", font=T.font(12, "bold"))
        self._uu_password_value.pack(side="left")
        self._uu_flat_button(prow, "显示", self._uu_toggle_password, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=4, pady=0).pack(side="left", padx=(8, 0))
        self._uu_flat_button(prow, "刷新", self._uu_refresh_code, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=4, pady=0).pack(side="left", padx=(2, 0))
        T.make_button(prow, "自定义密码", self._uu_custom_password, kind="secondary", small=True).pack(side="left", padx=(8, 0))
        self._uu_password_mode_label = tk.Label(prow, text="自定义密码" if str(self.cfg.get("password_mode") or "random") == "custom" else "随机密码", fg="#7C8494", bg="#FFFFFF", font=T.font(8))
        self._uu_password_mode_label.pack(side="left", padx=(8, 0))
        policy_row = tk.Frame(pwd, bg="#FFFFFF")
        policy_row.pack(fill="x", pady=(8, 0))
        T.make_label(policy_row, "随机密码刷新策略", size=9, fg="#7C8494", bg="#FFFFFF").pack(side="left")
        self._uu_password_policy_var = tk.StringVar(value=POLICY_LABELS.get(str(self.cfg.get("password_policy") or "disconnect"), POLICY_LABELS["disconnect"]))
        policy_menu = tk.OptionMenu(policy_row, self._uu_password_policy_var, *POLICY_LABELS.values(), command=self._uu_on_password_policy_change)
        policy_menu.configure(bg="#F3F4F6", fg="#1C1C1E", activebackground="#E5E7EB", relief="flat", highlightthickness=0, font=T.font(9))
        policy_menu.pack(side="right")
        share_row = tk.Frame(pwd, bg="#FFFFFF")
        share_row.pack(fill="x", pady=(8, 0))
        T.make_label(share_row, "复制内容始终包含完整地址" + ("与访问密码" if bool(self.cfg.get("password_enabled")) else ""), size=8, fg="#7C8494", bg="#FFFFFF").pack(side="left")
        T.make_button(share_row, "复制并分享", self._uu_copy_share, kind="primary", small=True).pack(side="right")
        if E.SUPPORTS_PUBLIC_IPV6:
            v6raw = "240e:3b:2f00:1234:5678:9abc:def0:1" if self._uu_demo else next(
                (ip for ip in get_local_ipv6() if self._is_public_ipv6(ip)), ""
            )
            if v6raw:
                v6row = tk.Frame(card, bg="#FFFFFF")
                v6row.pack(fill="x", padx=16, pady=(0, 12))
                T.make_label(v6row, "公网 IPv6", size=9, fg="#7C8494", bg="#FFFFFF").pack(side="left")
                self._uu_ipv6_label = tk.Label(v6row, text=mask_address(v6raw), fg="#111827", bg="#FFFFFF", font=T.font(10, "bold"))
                self._uu_ipv6_label.pack(side="left", padx=(10, 8))
                v6state = {"shown": False}
                def toggle_v6(lbl=None, raw=v6raw, st=v6state):
                    st["shown"] = not st["shown"]
                    if lbl is not None:
                        lbl.configure(text=raw if st["shown"] else mask_address(raw))
                def copy_v6(raw=v6raw):
                    try:
                        self.root.clipboard_clear()
                        self.root.clipboard_append(raw)
                        self.root.update_idletasks()
                    except Exception:
                        pass
                    self._set_connect_status("公网 IPv6 地址已复制到剪贴板。", T.GREEN)
                self._uu_flat_button(v6row, "显示", lambda: toggle_v6(self._uu_ipv6_label), fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=4, pady=0).pack(side="left")
                self._uu_flat_button(v6row, "复制", copy_v6, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=4, pady=0).pack(side="left")

        partner = self._uu_card(body)
        partner.pack(fill="x", padx=26, pady=(0, 12))
        T.make_label(partner, "连接其他设备", size=11, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w", padx=16, pady=(12, 0))
        T.make_label(partner, "输入对方地址（IP 或 landesk:// 链接），以及对方设置的访问密码。", size=8, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", padx=16, pady=(2, 4))
        T.make_label(partner, "输入对方 IP 地址（IPv4 / [IPv6]:端口）或粘贴 landesk:// 链接", size=8, fg="#9AA3B2", bg="#FFFFFF").pack(anchor="w", padx=16, pady=(0, 6))
        target_row = tk.Frame(partner, bg="#FFFFFF")
        target_row.pack(fill="x", padx=16, pady=(0, 12))
        self._uu_assist_target = tk.StringVar(value="")
        entry = T.make_entry(target_row, self._uu_assist_target, width=26)
        entry.pack(side="left", ipady=5)
        T.make_button(target_row, "连接", self._uu_assist_connect, kind="primary", small=True).pack(side="left", padx=(10, 0))
        T.make_label(partner, "最近连接", size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w", padx=16, pady=(2, 6))
        recent = tk.Frame(partner, bg="#FFFFFF")
        recent.pack(fill="x", padx=16, pady=(0, 12))
        history = [e for e in self.cfg.get("history", []) if isinstance(e, dict)][:8]
        if history:
            for idx, item in enumerate(history):
                label = mask_address(f"{item.get('host')}:{item.get('port', DEFAULT_PORT)}")
                chip = tk.Label(recent, text=label, fg="#4B5563", bg="#F7F8FA", font=T.font(8), padx=10, pady=4, cursor="hand2")
                chip.grid(row=idx // 4, column=idx % 4, sticky="w", padx=(0, 8), pady=3)
                chip.bind("<Button-1>", lambda _e, h=item.get("host"), p=item.get("port", DEFAULT_PORT): self._uu_assist_pick(h, p))
        else:
            T.make_label(recent, "暂无最近连接", size=8, fg="#9AA3B2", bg="#FFFFFF").pack(anchor="w")

    def _uu_toggle_assist_host(self) -> None:
        want = bool(self._uu_assist_enabled.get())
        if want != bool(self.host_running):
            self._on_host_toggle()
        try:
            self._uu_assist_enabled.set(bool(self.host_running))
        except tk.TclError:
            pass

    def _uu_assist_pick(self, host, port) -> None:
        if host:
            self.ip_var.set(str(host))
            self.port_var.set(str(port or DEFAULT_PORT))
            self._uu_assist_target.set(f"{host}:{port or DEFAULT_PORT}")

    def _uu_assist_connect(self) -> None:
        value = self._uu_assist_target.get().strip()
        if not value:
            self._set_connect_status("请输入对方 IP 地址或 landesk:// 链接。", T.MUTED)
            return
        self.ip_var.set(value)
        try:
            self._on_connect()
        except Exception:
            pass

    def _uu_toggle_assist_ip(self) -> None:
        self._uu_assist_show_ip = not self._uu_assist_show_ip
        if self._uu_assist_ip_label is not None:
            text = self._uu_local_ip if self._uu_assist_show_ip else mask_address(self._uu_local_ip)
            self._uu_assist_ip_label.configure(text=text)

    def _uu_copy_assist_ip(self) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._uu_local_ip)
            self.root.update_idletasks()
        except Exception:
            pass
        self._set_connect_status("本机地址已复制到剪贴板。", T.GREEN)

    def _build_uu_history(self, page: tk.Frame) -> None:
        wrap = T.ScrollableFrame(page, bg="#F5F6F8")
        wrap.pack(fill="both", expand=True)
        body = wrap.body
        head = tk.Frame(body, bg="#F5F6F8")
        head.pack(fill="x", padx=26, pady=(20, 10))
        T.make_label(head, "连接历史", size=16, weight="bold", fg="#111827", bg="#F5F6F8").pack(side="left")
        entries = [e for e in self.cfg.get("history", []) if isinstance(e, dict) and str(e.get("host") or "").strip()]
        entries = sorted(entries, key=lambda e: float(e.get("time") or 0), reverse=True)
        if entries:
            T.make_button(head, "清空历史", self._uu_clear_history, kind="ghost", small=True).pack(side="right")
        if not entries:
            empty = self._uu_card(body)
            empty.pack(fill="both", expand=True, padx=26, pady=(10, 20))
            canvas = tk.Canvas(empty, height=230, bg="#FFFFFF", highlightthickness=0)
            canvas.pack(fill="x", pady=(26, 0))
            self._uu_draw_empty_folder(canvas)
            T.make_label(empty, "暂无连接历史", size=10, fg="#7C8494", bg="#FFFFFF").pack(pady=(0, 6))
            T.make_label(empty, "成功连接过的设备会记录在这里，双击条目可再次发起连接。", size=8, fg="#9AA3B2", bg="#FFFFFF").pack(pady=(0, 26))
            return
        for idx, item in enumerate(entries[:50]):
            host = str(item.get("host") or "")
            port = int(item.get("port") or DEFAULT_PORT)
            raw = format_host_port(host, port)
            masked = mask_address(raw)
            name = str(item.get("name") or host)
            when = self._format_time_text(item.get("time"))
            result = str(item.get("result") or "已连接")
            duration = item.get("duration")
            meta = f"{when}  ·  {result}"
            if duration not in (None, ""):
                try:
                    meta += f"  ·  时长 {int(float(duration))} 秒"
                except (TypeError, ValueError):
                    pass
            card = self._uu_card(body)
            card.pack(fill="x", padx=26, pady=4)
            row = tk.Frame(card, bg="#FFFFFF", cursor="hand2")
            row.pack(fill="x", padx=14, pady=10)
            left = tk.Frame(row, bg="#FFFFFF")
            left.pack(side="left", fill="x", expand=True)
            T.make_label(left, name, size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w")
            addr_row = tk.Frame(left, bg="#FFFFFF")
            addr_row.pack(anchor="w", pady=(2, 0))
            lbl = tk.Label(addr_row, text=masked, fg="#4B5563", bg="#FFFFFF", font=T.font(9))
            lbl.pack(side="left")
            st = {"v": False}
            def toggle(lbl=lbl, raw=raw, st=st):
                st["v"] = not st["v"]
                lbl.configure(text=raw if st["v"] else mask_address(raw))
            self._uu_flat_button(addr_row, "显示", toggle, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=3, pady=0).pack(side="left", padx=(6, 0))
            def copy(raw=raw):
                try:
                    self.root.clipboard_clear(); self.root.clipboard_append(raw); self.root.update_idletasks()
                except Exception:
                    pass
                self._set_connect_status("完整地址已复制到剪贴板。", T.GREEN)
            self._uu_flat_button(addr_row, "复制", copy, fg="#0A84FF", bg="#FFFFFF", hover="#F3F4F6", padx=3, pady=0).pack(side="left")
            T.make_label(left, meta, size=8, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", pady=(2, 0))
            T.make_button(row, "删除", lambda i=idx: self._uu_delete_history(i), kind="ghost", small=True).pack(side="right")
            def reconnect(_e=None, e=item):
                self._uu_history_reconnect(e)
            for w in (card, row, left, lbl):
                w.bind("<Double-Button-1>", reconnect)

    def _uu_history_reconnect(self, entry: dict) -> None:
        host = str(entry.get("host") or "").strip()
        if not host:
            return
        try:
            port = int(entry.get("port") or DEFAULT_PORT)
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        pwd = simpledialog.askstring(
            "重新连接",
            "该设备如需访问密码，请输入密码；没有密码可直接留空：",
            parent=self.root,
            show="*",
        )
        if pwd is None:
            return
        self._connect_password_override = pwd.strip() or None
        self.ip_var.set(host)
        self.port_var.set(str(port))
        self.connect_to(host, port, "control")

    def _uu_delete_history(self, index: int) -> None:
        entries = [e for e in self.cfg.get("history", []) if isinstance(e, dict)]
        entries = sorted(entries, key=lambda e: float(e.get("time") or 0), reverse=True)
        if 0 <= index < len(entries):
            target = entries[index]
            entries = [e for e in entries if e is not target]
            self.cfg["history"] = entries
            save_config(self.cfg)
            self._uu_rebuild_page("history")

    def _uu_clear_history(self) -> None:
        if not messagebox.askyesno("清空连接历史", "确定清空全部连接历史吗？", parent=self.root):
            return
        self.cfg["history"] = []
        save_config(self.cfg)
        self._uu_rebuild_page("history")

    def _uu_draw_empty_folder(self, canvas: tk.Canvas) -> None:
        canvas.delete("all")
        canvas.create_polygon(100, 82, 142, 82, 154, 96, 228, 96, 228, 150, 100, 150, fill="#BFDDFF", outline="#A8CCFF", width=2)
        canvas.create_polygon(112, 96, 214, 96, 214, 140, 112, 140, fill="#8DC4FF", outline="")
        canvas.create_text(164, 117, text="★", fill="#FFFFFF", font=T.font(26, "bold"))
        canvas.configure(scrollregion=(0, 0, 330, 170))

    def _uu_connect_host(self, host: str, port) -> None:
        self.ip_var.set(host)
        self.port_var.set(str(port or DEFAULT_PORT))
        self._uu_show_page("devices")
        try:
            self._on_connect()
        except Exception:
            pass

    def _build_uu_settings(self, page: tk.Frame) -> None:
        body = tk.Frame(page, bg="#F5F6F8")
        body.pack(fill="both", expand=True)
        self._uu_page_title(body, "设置")
        tabs = tk.Frame(body, bg="#F5F6F8")
        tabs.pack(fill="x", padx=26, pady=(0, 6))
        self._uu_settings_tabs = {}
        self._uu_settings_frames = {}
        for key, label in (("general", "常规"), ("security", "安全"), ("keyboard", "键盘"), ("network", "网络")):
            lbl = tk.Label(tabs, text=label, fg="#7C8494", bg="#F5F6F8", font=T.font(9), padx=4, pady=8, cursor="hand2")
            lbl.pack(side="left", padx=(0, 22))
            lbl.bind("<Button-1>", lambda _e, k=key: self._uu_set_settings_tab(k))
            self._uu_settings_tabs[key] = lbl
        tk.Frame(body, bg="#E7EAF0", height=1).pack(fill="x", padx=26)
        self._uu_settings_host = tk.Frame(body, bg="#F5F6F8")
        self._uu_settings_host.pack(fill="both", expand=True, padx=26, pady=(12, 18))
        def make_panel(key: str) -> tk.Frame:
            card = self._uu_card(self._uu_settings_host)
            card.place(x=0, y=0, relwidth=1.0, relheight=1.0)
            inner = T.ScrollableFrame(card, bg="#FFFFFF")
            inner.pack(fill="both", expand=True)
            self._uu_settings_frames[key] = card
            return inner.body

        general = make_panel("general")
        autostart_var = tk.BooleanVar(value=bool(self.cfg.get("autostart")))
        self._uu_toggle_row(general, "开机自动启动", "开机后自动启动蓝桌 LanDesk；启动后默认最小化到系统托盘，不弹出主窗口。", autostart_var, command=self._uu_set_cfg_bool("autostart", autostart_var))
        autostart_host_var = tk.BooleanVar(value=bool(self.cfg.get("autostart_open_host")))
        self._uu_toggle_row(general, "开机自启后打开远控", "开机自启时同时开启被控服务，无需手动点击“开启允许远程协助”。", autostart_host_var, command=self._uu_set_cfg_bool("autostart_open_host", autostart_host_var))
        close_row = tk.Frame(general, bg="#FFFFFF")
        close_row.pack(fill="x", padx=18, pady=0)
        tk.Frame(close_row, bg="#F0F2F5", height=1).pack(fill="x")
        close_inner = tk.Frame(close_row, bg="#FFFFFF")
        close_inner.pack(fill="x", pady=11)
        close_left = tk.Frame(close_inner, bg="#FFFFFF")
        close_left.pack(side="left", fill="x", expand=True)
        T.make_label(close_left, "关闭主窗口时", size=10, weight="bold", fg="#1C1C1E", bg="#FFFFFF").pack(anchor="w")
        T.make_label(close_left, "选择每次询问、最小化到系统托盘或直接退出；首次关闭时也会弹出选择。", size=8, fg="#7C8494", bg="#FFFFFF", wraplength=520, justify="left").pack(anchor="w", pady=(3, 0))
        close_var = tk.StringVar(value=CLOSE_ACTION_LABELS.get(str(self.cfg.get("close_action") or "ask"), "每次询问"))
        close_combo = ttk.Combobox(close_inner, textvariable=close_var, values=list(CLOSE_ACTION_LABELS.values()), state="readonly", width=17)
        close_combo.pack(side="right", anchor="center")
        def on_close_action(_event=None):
            self.cfg["close_action"] = CLOSE_LABEL_TO_ACTION.get(close_var.get(), "ask")
            save_config(self.cfg)
        close_combo.bind("<<ComboboxSelected>>", on_close_action)
        for key, title, desc in (
            ("prevent_sleep", "防止电脑休眠", "休眠将导致电脑无法远程控制（强烈推荐开启）。"),
            ("audio", "远程音频回传", "允许控制端听取本机系统声音。"),
            ("recording", "允许会话录制", "允许控制端录制远程会话。"),
        ):
            var = tk.BooleanVar(value=bool(self.cfg.get(key)))
            self._uu_toggle_row(general, title, desc, var, command=self._uu_set_cfg_bool(key, var))
        virtual_info = detect_virtual_displays()
        virtual_names = [str(item.get("name") or "虚拟显示器") for item in virtual_info.get("virtual_displays", [])]
        virtual_name = next((name for name in virtual_names if name), "虚拟显示器")
        if virtual_info.get("available"):
            virtual_desc = f"默认自动优先使用 {virtual_name}。连接时启用为独立远程扩展屏，断开或退出后恢复原显示拓扑；不会影响物理屏。"
        else:
            virtual_desc = "未检测到虚拟显示适配器，自动回退到物理屏采集。可安装 GameViewer / ToDesk / 向日葵等虚拟显示适配器后使用。"
        virtual_var = tk.BooleanVar(value=preference_enabled(self.cfg.get("virtual_display", "auto")))
        def on_virtual_display_toggle():
            enabled = bool(virtual_var.get())
            if enabled and not virtual_info.get("available"):
                virtual_var.set(False)
                self.cfg["virtual_display"] = "off"
                save_config(self.cfg)
                messagebox.showinfo("虚拟显示器", "未检测到可用的虚拟显示适配器，已保持物理屏采集。请先安装 GameViewer、ToDesk 或向日葵等虚拟显示适配器。", parent=self.root)
                return
            self.cfg["virtual_display"] = "auto" if enabled else "off"
            save_config(self.cfg)
            if self.server is not None:
                try:
                    self.server.set_virtual_display(enabled)
                except Exception:
                    pass
        self._uu_toggle_row(general, "虚拟显示器（远程专用）", virtual_desc, virtual_var, command=on_virtual_display_toggle)
        virt_row = tk.Frame(general, bg="#FFFFFF")
        virt_row.pack(fill="x", padx=18, pady=(0, 10))
        T.make_label(virt_row, "虚拟屏分辨率", size=9, fg="#4B5563", bg="#FFFFFF").pack(side="left", anchor="center")
        virt_res_var = tk.StringVar(value=str(self.cfg.get("virtual_display_resolution") or "1920x1080"))
        virt_res_combo = ttk.Combobox(virt_row, textvariable=virt_res_var, values=("1920x1080", "2560x1440"), state="readonly", width=12)
        virt_res_combo.pack(side="left", padx=(8, 0), anchor="center")
        def on_virtual_resolution(_event=None):
            value = str(virt_res_var.get() or "1920x1080")
            self.cfg["virtual_display_resolution"] = value
            save_config(self.cfg)
            if self.server is not None:
                try:
                    self.server.set_virtual_display_options(resolution=value)
                except Exception:
                    pass
        virt_res_combo.bind("<<ComboboxSelected>>", on_virtual_resolution)
        def restore_virtual_topology():
            result = {"ok": True, "restored": False}
            try:
                if self.server is not None:
                    result = self.server.restore_virtual_display_topology()
                else:
                    result = VirtualDisplayManager().disable(restore=True)
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
            if result.get("ok"):
                messagebox.showinfo("虚拟显示器", "已恢复原显示拓扑。", parent=self.root)
            else:
                messagebox.showwarning("虚拟显示器", (result.get("error") or "恢复显示拓扑失败") + "\n\n请在 Windows“设置 → 系统 → 显示”中重新选择“扩展这些显示器”。", parent=self.root)
        T.make_button(virt_row, "恢复原显示设置", restore_virtual_topology, kind="secondary", small=True).pack(side="right", anchor="center")
        save_row = tk.Frame(general, bg="#FFFFFF")
        save_row.pack(fill="x", padx=18, pady=(10, 12))
        T.make_label(save_row, "移动设备传输文件存储路径", size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w")
        T.make_label(save_row, str(receive_dir()), size=8, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", pady=(3, 0))
        self._build_update_section(general)

        security = make_panel("security")
        self._uu_toggle_row(security, "允许远程控制", "关闭后，新的连接只能观看，无法操作本机。", self.allow_control_var, command=self._on_allow_control_toggle)
        for key, title, desc in (
            ("require_approval", "连接前需要确认", "每次有人连接时在本机弹出确认提示。"),
            ("tls", "TLS 加密", "使用 TLS 加密远程控制连接，未开启时仅适合局域网。"),
            ("allow_multi_control", "允许多个控制端", "允许同时有多个控制端操作本机。"),
        ):
            var = tk.BooleanVar(value=bool(self.cfg.get(key)))
            self._uu_toggle_row(security, title, desc, var, command=self._uu_set_cfg_bool(key, var))
        pwcard = tk.Frame(security, bg="#FFFFFF")
        pwcard.pack(fill="x", padx=18, pady=(8, 12))
        T.make_label(pwcard, "访问密码 / 验证码", size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w")
        T.make_label(pwcard, "可留空；留空时局域网连接无需密码。", size=8, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", pady=(3, 0))
        T.make_button(pwcard, "更多安全设置（TOTP / 审批 / 权限）", self._open_host_settings, kind="secondary", small=True).pack(anchor="w", pady=(8, 0))

        keyboard = make_panel("keyboard")
        for key, title, desc in (
            ("viewer_shortcuts_enabled", "启用远控快捷键", "允许在远程会话内使用菜单和断开快捷键。"),
        ):
            var = tk.BooleanVar(value=bool(self.cfg.get(key)))
            self._uu_toggle_row(keyboard, title, desc, var, command=self._uu_set_cfg_bool(key, var))
        shortcut_row = tk.Frame(keyboard, bg="#FFFFFF")
        shortcut_row.pack(fill="x", padx=18, pady=(8, 12))
        T.make_label(shortcut_row, f"打开菜单：{self.cfg.get('viewer_shortcut_menu', 'F10')}    断开连接：{self.cfg.get('viewer_shortcut_disconnect', 'Ctrl+Shift+Q')}", size=9, fg="#4B5563", bg="#FFFFFF").pack(anchor="w")

        network = make_panel("network")
        port_row = tk.Frame(network, bg="#FFFFFF")
        port_row.pack(fill="x", padx=18, pady=12)
        left = tk.Frame(port_row, bg="#FFFFFF")
        left.pack(side="left")
        T.make_label(left, "监听端口", size=10, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w")
        T.make_label(left, "默认 8765；修改后需重启被控服务。", size=8, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", pady=(3, 0))
        T.make_entry(port_row, self.host_port_var, width=7).pack(side="right", ipady=4)
        for key, title, desc in (
            ("adaptive_bitrate", "自适应码率", "网络拥塞时自动降低帧率和码率，恢复后缓慢回升。"),
            ("web_client", "网页控制端", "开启后可用浏览器访问本机。"),
        ):
            var = tk.BooleanVar(value=bool(self.cfg.get(key)))
            self._uu_toggle_row(network, title, desc, var, command=self._uu_set_cfg_bool(key, var))
        web_row = tk.Frame(network, bg="#FFFFFF")
        web_row.pack(fill="x", padx=18, pady=(0, 12))
        T.make_label(web_row, f"网页控制端端口：{self.cfg.get('web_port', 8767)}", size=9, fg="#4B5563", bg="#FFFFFF").pack(anchor="w")
        T.make_button(web_row, "连接设置（编码 / 帧率 / 画质 / TLS）", self._open_client_settings, kind="secondary", small=True).pack(anchor="w", pady=(8, 0))
        for panel in self._uu_settings_frames.values():
            panel.place_forget()
        self._uu_set_settings_tab("general")

    def _uu_set_settings_tab(self, key: str) -> None:
        for name, lbl in self._uu_settings_tabs.items():
            active = name == key
            lbl.configure(fg="#0A84FF" if active else "#7C8494", font=T.font(9, "bold" if active else "normal"))
        for name, panel in self._uu_settings_frames.items():
            if name == key:
                panel.place(x=0, y=0, relwidth=1.0, relheight=1.0)
                panel.lift()
            else:
                panel.place_forget()

    def _show_page(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        page.tkraise()
        self._current_page = key
        title, subtitle = self._page_meta.get(key, ("", ""))
        self.page_title_label.configure(text=title)
        self.page_subtitle_label.configure(text=subtitle)
        page_icons = {"public": "◉", "lan": "⌂", "assist": "☎", "history": "◷", "settings": "⚙"}
        self.page_title_label.configure(text=f"{page_icons.get(key, '')}  {title}".strip())
        for nav_key, button in self._nav_buttons.items():
            if hasattr(button, "set_active"):
                button.set_active(nav_key == key)
        if key == "assist":
            self._update_addr_label()
            self._refresh_hero()
        if key == "history":
            self._refresh_devices_list()
            self._refresh_recent_menu()
        if hasattr(self, "_uu_pages"):
            mapped = {"public": "devices", "lan": "devices"}.get(key, key)
            if mapped in self._uu_pages:
                self._uu_show_page(mapped)

    def _build_connect_form(self, parent: tk.Frame, kind: str) -> None:
        card = T.make_card(parent)
        card.pack(fill="x", pady=(0, 12))
        body = tk.Frame(card.body, bg=T.CARD)
        body.pack(fill="x", padx=6, pady=4)
        title_row = tk.Frame(body, bg=T.CARD)
        title_row.pack(fill="x")
        T.make_label(title_row, "快速连接", size=13, weight="bold").pack(side="left")
        T.make_button(title_row, "连接设置", self._open_client_settings, kind="secondary", small=True).pack(side="right")

        form = tk.Frame(body, bg=T.CARD)
        form.pack(fill="x", pady=(12, 0))
        form.grid_columnconfigure(1, weight=1)
        T.make_label(form, "IP 地址" if kind == "public" else "局域网 IP", size=9, fg=T.MUTED).grid(row=0, column=0, sticky="w", pady=4)
        ip_row = tk.Frame(form, bg=T.CARD)
        ip_row.grid(row=0, column=1, sticky="ew", padx=(12, 0), pady=4)
        entry = T.make_entry(ip_row, self.ip_var, width=22)
        entry.pack(side="left", fill="x", expand=True, ipady=4)
        paste = T.make_button(ip_row, "粘贴地址", self._on_paste_addr, kind="secondary", small=True)
        paste.pack(side="left", padx=(6, 0))
        T.make_label(ip_row, "端口", size=9, fg=T.MUTED).pack(side="left", padx=(8, 4))
        port_entry = T.make_entry(ip_row, self.port_var, width=6)
        port_entry.pack(side="left", ipady=4)
        if not hasattr(self, "ip_entry"):
            self.ip_entry = entry
        if not hasattr(self, "port_entry"):
            self.port_entry = port_entry
        if not hasattr(self, "paste_addr_btn"):
            self.paste_addr_btn = paste
        hint = (
            "支持 IPv4、IPv6、[IPv6]:端口、IPv4:端口 或 landesk:// 链接；点“粘贴地址”会自动填入地址和端口。"
            if kind == "public"
            else "支持局域网 IPv4 地址（例如 192.168.1.100:8765）；点“粘贴地址”会自动填入地址和端口。"
        )
        T.make_label(form, hint, size=9, fg=T.MUTED, wraplength=380, justify="left").grid(row=1, column=1, sticky="w", padx=(12, 0), pady=(0, 4))

        T.make_label(form, "连接模式", size=9, fg=T.MUTED).grid(row=2, column=0, sticky="nw", pady=6)
        mode_box = tk.Frame(form, bg=T.CARD)
        mode_box.grid(row=2, column=1, sticky="w", padx=(12, 0), pady=6)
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
        desc = T.make_label(form, "", size=9, fg=T.MUTED, wraplength=380, justify="left")
        desc.grid(row=3, column=1, sticky="w", padx=(12, 0), pady=(0, 4))
        self._mode_desc_labels.append(desc)
        if not hasattr(self, "mode_desc_label"):
            self.mode_desc_label = desc

        btn = T.make_button(body, "连接", self._on_connect, kind="primary")
        btn.pack(fill="x", pady=(12, 0), ipady=3)
        self._connect_buttons.append(btn)
        if not hasattr(self, "connect_btn"):
            self.connect_btn = btn
        status = T.make_label(body, "", size=9, fg=T.MUTED, wraplength=560, justify="left")
        status.pack(anchor="w", pady=(6, 0))
        self._connect_status_labels.append(status)
        if not hasattr(self, "connect_status_label"):
            self.connect_status_label = status

        tips = tk.Frame(body, bg="#F8FAFC", highlightbackground=T.BORDER, highlightthickness=1)
        tips.pack(fill="x", pady=(12, 0))
        T.make_label(tips, "连接提示", size=10, weight="bold", bg="#F8FAFC").pack(anchor="w", padx=12, pady=(10, 4))
        if kind == "public":
            tip_lines = [
                "· 支持 IPv4、IPv6、[IPv6]:端口、IPv4:端口 或 landesk:// 链接；点“粘贴地址”会自动填入地址和端口。",
                "· 使用公网 IPv6 且未开启 TLS 加密时，连接前会提醒确认；建议在“连接设置”中开启 TLS 加密。",
                "· 直接打字使用 Unicode 文字直送；手机端只能作为控制端，不能被控。",
            ]
        else:
            tip_lines = [
                "· 局域网版只接受局域网 IPv4 地址；公网 IPv6 请使用公网版。",
                "· 直接打字使用 Unicode 文字直送，中文、英文和符号不再错位；也可以点“发送文字”批量发送。",
                "· 手机端只能作为控制端，不能被控；输入这里显示的 IPv4 地址和端口即可连接。",
            ]
        for line in tip_lines:
            T.make_label(tips, line, size=9, fg=T.MUTED, bg="#F8FAFC", wraplength=560, justify="left").pack(anchor="w", padx=12, pady=(0, 4))
        tk.Frame(tips, bg="#F8FAFC", height=6).pack()

    def _build_hero_card(self, parent: tk.Frame) -> None:
        self.hero_canvas = tk.Canvas(parent, height=150, bg="#F5F6F8", highlightthickness=0, bd=0)
        self.hero_canvas.pack(fill="x", pady=(0, 12))
        self.hero_canvas.bind("<Configure>", lambda _e: self._draw_hero())
        self.hero_canvas.bind("<Button-1>", self._on_hero_click)
        self._hero_bg = None
        self._hero_btn_rect = None
        self._draw_hero()

    def _draw_hero(self) -> None:
        canvas = getattr(self, "hero_canvas", None)
        if canvas is None:
            return
        try:
            w = max(1, canvas.winfo_width())
            h = 150
            if w <= 1:
                w = 640
            gradient = Image.new("RGB", (256, 1))
            pixels = gradient.load()
            start = (10, 132, 255)
            end = (50, 173, 230)
            for x in range(256):
                t = x / 255.0
                pixels[x, 0] = tuple(int(start[i] + (end[i] - start[i]) * t) for i in range(3))
            gradient = gradient.resize((w, h), Image.Resampling.BILINEAR)
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=18, fill=255)
            gradient.putalpha(mask)
            self._hero_bg = ImageTk.PhotoImage(gradient)
            canvas.delete("all")
            canvas.create_image(0, 0, anchor="nw", image=self._hero_bg)
            canvas.create_rectangle(30, 38, 82, 80, outline="#FFFFFF", width=2)
            canvas.create_line(56, 80, 56, 90, fill="#FFFFFF", width=2)
            canvas.create_line(42, 90, 70, 90, fill="#FFFFFF", width=2)
            running = bool(self.host_running)
            viewer = getattr(self, "viewer", None)
            if viewer is not None:
                title = "已建立远程连接"
                subtitle = "正在远控其他电脑 · 点击显示远控窗口"
                action_text = "显示远控窗口"
                self._hero_action = "viewer"
            elif running:
                clients = len(self._clients_snapshot)
                title = "本机远控已开启"
                subtitle = f"正在被控 · {clients} 个连接" if clients else "等待其他设备连接"
                action_text = "停止远控"
                self._hero_action = "toggle"
            else:
                title = "本机远控未开启"
                subtitle = "开启后其他设备可通过 IP 地址连接本机"
                action_text = "开启远控"
                self._hero_action = "toggle"
            canvas.create_text(104, 48, text=title, anchor="w", fill="#FFFFFF", font=T.font(15, "bold"))
            canvas.create_text(104, 76, text=subtitle, anchor="w", fill="#EAF4FF", font=T.font(9))
            bx1, by1, bx2, by2 = 104, 98, 250, 130
            self._hero_btn_rect = (bx1, by1, bx2, by2)
            r = 12
            pts = [bx1 + r, by1, bx2 - r, by1, bx2, by1, bx2, by1 + r, bx2, by2 - r, bx2, by2, bx2 - r, by2, bx1 + r, by2, bx1, by2, bx1, by2 - r, bx1, by1 + r, bx1, by1]
            canvas.create_polygon(pts, smooth=True, splinesteps=18, fill="#FFFFFF", outline="", tags="hero_btn")
            canvas.create_text((bx1 + bx2) // 2, (by1 + by2) // 2, text=action_text, fill=T.ACCENT_DARK, font=T.font(10, "bold"), tags="hero_btn")
        except Exception:
            pass

    def _on_hero_click(self, event) -> None:
        rect = getattr(self, "_hero_btn_rect", None)
        if rect is None:
            return
        x1, y1, x2, y2 = rect
        if not (x1 <= event.x <= x2 and y1 <= event.y <= y2):
            return
        if getattr(self, "_hero_action", "toggle") == "viewer" and self.viewer is not None:
            try:
                self.viewer.win.deiconify()
                self.viewer.win.lift()
                self.viewer.win.focus_force()
            except tk.TclError:
                pass
        else:
            self._on_host_toggle()

    def _refresh_hero(self) -> None:
        if getattr(self, "hero_canvas", None) is not None:
            self._draw_hero()

    def _build_remote_page(self, parent: tk.Frame, kind: str) -> None:
        self._build_connect_form(parent, kind)

    def _build_assist_page(self, parent: tk.Frame) -> None:
        kind = "public" if E.SUPPORTS_PUBLIC_IPV6 else "lan"
        self._build_hero_card(parent)
        self._build_host_control_card(parent, kind)

    def _build_host_control_card(self, parent: tk.Frame, kind: str) -> None:
        card = T.make_card(parent)
        card.pack(fill="x", pady=(0, 12))
        body = tk.Frame(card.body, bg=T.CARD)
        body.pack(fill="x", padx=6, pady=4)
        title_row = tk.Frame(body, bg=T.CARD)
        title_row.pack(fill="x")
        T.make_label(title_row, "本机被控", size=13, weight="bold").pack(side="left")
        T.make_button(title_row, "被控端设置", self._open_host_settings, kind="secondary", small=True).pack(side="right")
        desc = (
            "开启后其他设备可通过局域网 IPv4 或公网 IPv6 连接本机；把下面的地址发给对方即可。"
            if kind == "public"
            else "开启后同一局域网内的设备可通过 IPv4 连接本机；把下面的地址发给对方即可。"
        )
        T.make_label(body, desc, size=9, fg=T.MUTED, wraplength=560, justify="left").pack(anchor="w", pady=(4, 8))

        if kind == "public":
            row6 = tk.Frame(body, bg=T.CARD)
            row6.pack(fill="x", pady=(0, 6))
            T.make_label(row6, "公网 IPv6", size=9, fg=T.MUTED, width=9, anchor="w").pack(side="left")
            self.ipv6_label = T.make_label(row6, "", size=10, weight="bold", fg=T.BLUE, justify="left", wraplength=360)
            self.ipv6_label.pack(side="left", anchor="w")
            self.copy_v6_btn = T.make_button(row6, "复制", self._on_copy_ipv6, kind="secondary", small=True)
            self.copy_v6_btn.pack(side="right")

        row4 = tk.Frame(body, bg=T.CARD)
        row4.pack(fill="x", pady=(0, 6))
        T.make_label(row4, "局域网 IPv4", size=9, fg=T.MUTED, width=9, anchor="w").pack(side="left")
        self.addr_label = T.make_label(row4, "", size=10, weight="bold", fg=T.ACCENT, justify="left", wraplength=360)
        self.addr_label.pack(side="left", anchor="w")
        self.copy_addr_btn = T.make_button(row4, "复制", self._on_copy_addr, kind="secondary", small=True)
        self.copy_addr_btn.pack(side="right")

        actions = tk.Frame(body, bg=T.CARD)
        actions.pack(fill="x", pady=(10, 0))
        if kind == "public":
            self.public_host_toggle_btn = T.make_button(actions, "开启远控", self._on_host_toggle, kind="primary", small=True)
            self.public_host_toggle_btn.pack(side="left")
            self.public_paste_btn = T.make_button(actions, "粘贴地址", self._on_paste_addr, kind="secondary", small=True)
            self.public_paste_btn.pack(side="left", padx=(6, 0))
        else:
            self.lan_host_toggle_btn = T.make_button(actions, "开启远控", self._on_host_toggle, kind="primary", small=True)
            self.lan_host_toggle_btn.pack(side="left")
            self.lan_paste_btn = T.make_button(actions, "粘贴地址", self._on_paste_addr, kind="secondary", small=True)
            self.lan_paste_btn.pack(side="left", padx=(6, 0))
        T.make_label(body, "把上面的地址发给对方，对方在“远程控制”里输入即可连接。", size=9, fg=T.MUTED, wraplength=560, justify="left").pack(anchor="w", pady=(8, 0))
        if kind == "public":
            T.make_label(body, "公网 IPv6 可直接连接；未开启 TLS 加密时数据不加密，建议在“功能设置 → 被控端设置”中开启 TLS 加密。", size=9, fg=T.AMBER, wraplength=560, justify="left").pack(anchor="w", pady=(6, 0))

    def _build_public_page(self, parent: tk.Frame) -> None:
        self._build_remote_page(parent, "public")

    def _build_lan_page(self, parent: tk.Frame) -> None:
        self._build_remote_page(parent, "lan")

    def _build_history_page(self, parent: tk.Frame) -> None:
        card = T.make_card(parent)
        card.pack(fill="x", pady=(0, 12))
        body = tk.Frame(card.body, bg=T.CARD)
        body.pack(fill="x", padx=6, pady=4)
        title_row = tk.Frame(body, bg=T.CARD)
        title_row.pack(fill="x")
        T.make_label(title_row, "连接过的设备", size=13, weight="bold").pack(side="left")
        T.make_label(title_row, "按设备名识别", size=9, fg=T.MUTED).pack(side="right")
        T.make_label(body, "同一台设备换了网络地址仍算同一台；可设置别名和备注，双击即可编辑。", size=9, fg=T.MUTED, wraplength=560, justify="left").pack(anchor="w", pady=(4, 6))
        self.devices_list = tk.Listbox(
            body,
            height=8,
            bg=T.FIELD,
            fg=T.TEXT,
            selectbackground="#DBEAFE",
            selectforeground=T.ACCENT_DARK,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.ACCENT,
            relief="flat",
            bd=0,
            font=T.font(9),
            activestyle="none",
            exportselection=False,
        )
        self.devices_list.pack(fill="x")
        self.devices_list.bind("<<ListboxSelect>>", self._on_device_select)
        self.devices_list.bind("<Double-Button-1>", lambda _e: self._on_edit_device())
        dev_btns = tk.Frame(body, bg=T.CARD)
        dev_btns.pack(fill="x", pady=(8, 0))
        T.make_button(dev_btns, "填入地址", self._on_device_select, kind="secondary", small=True).pack(side="left")
        T.make_button(dev_btns, "编辑别名/备注", self._on_edit_device, kind="secondary", small=True).pack(side="left", padx=(6, 0))
        self._refresh_devices_list()

        card2 = T.make_card(parent)
        card2.pack(fill="x", pady=(0, 12))
        body2 = tk.Frame(card2.body, bg=T.CARD)
        body2.pack(fill="x", padx=6, pady=4)
        T.make_label(body2, "最近 / 收藏", size=13, weight="bold").pack(anchor="w")
        T.make_label(body2, "快速选择最近连接过的地址，或收藏当前填写的地址。", size=9, fg=T.MUTED, wraplength=560, justify="left").pack(anchor="w", pady=(4, 8))
        self.recent_var = tk.StringVar(value="（暂无）")
        self.recent_menu = tk.OptionMenu(body2, self.recent_var, "（暂无）", command=self._on_recent_select)
        self.recent_menu.configure(
            bg=T.FIELD, fg=T.TEXT, activebackground=T.CARD_ALT, activeforeground=T.TEXT,
            highlightthickness=1, highlightbackground=T.BORDER, highlightcolor=T.ACCENT,
            relief="flat", bd=0, font=T.font(9), width=32, cursor="hand2",
        )
        self.recent_menu["menu"].configure(bg=T.CARD, fg=T.TEXT, activebackground=T.ACCENT_DARK, activeforeground=T.WHITE, font=T.font(9))
        self.recent_menu.pack(anchor="w")
        T.make_button(body2, "收藏当前地址", self._on_toggle_favorite, kind="ghost", small=True).pack(anchor="w", pady=(8, 0))
        self._refresh_recent_menu()

    def _build_settings_page(self, parent: tk.Frame) -> None:
        self._build_host_card(parent)
        self._build_clients_card(parent)
        card = T.make_card(parent)
        card.pack(fill="x", pady=(0, 12))
        body = tk.Frame(card.body, bg=T.CARD)
        body.pack(fill="x", padx=6, pady=4)
        T.make_label(body, "设置与关于", size=13, weight="bold").pack(anchor="w")
        T.make_label(body, "打开被控端设置、连接设置，或检查更新。", size=9, fg=T.MUTED, wraplength=560, justify="left").pack(anchor="w", pady=(4, 8))
        btns = tk.Frame(body, bg=T.CARD)
        btns.pack(fill="x")
        T.make_button(btns, "被控端设置", self._open_host_settings, kind="primary", small=True).pack(side="left")
        T.make_button(btns, "连接设置", self._open_client_settings, kind="secondary", small=True).pack(side="left", padx=(6, 0))
        T.make_button(btns, "检查更新", self._open_releases, kind="ghost", small=True).pack(side="left", padx=(6, 0))

    def _build_host_card(self, parent: tk.Frame) -> None:
        card = T.make_card(parent)
        card.pack(fill="x", pady=(0, 12))
        body = tk.Frame(card.body, bg=T.CARD)
        body.pack(fill="x", padx=6, pady=4)

        title_row = tk.Frame(body, bg=T.CARD)
        title_row.pack(fill="x")
        T.make_label(title_row, "本机被控端", size=13, weight="bold").pack(side="left")
        T.make_button(title_row, "被控端设置", self._open_host_settings, kind="secondary", small=True).pack(side="right")
        T.make_label(
            body,
            "开启后其他设备可通过局域网 IPv4 或公网 IPv6 连接本机。" if E.SUPPORTS_PUBLIC_IPV6 else "开启后同一局域网内的设备可通过 IPv4 连接本机。",
            size=9,
            fg=T.MUTED,
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(4, 8))

        info = tk.Frame(body, bg=T.CARD)
        info.pack(fill="x")
        info.grid_columnconfigure(1, weight=1)
        T.make_label(info, "本机名称", size=9, fg=T.MUTED).grid(row=0, column=0, sticky="w", pady=4)
        T.make_label(info, self.host_name, size=10, weight="bold").grid(row=0, column=1, sticky="w", padx=(12, 0), pady=4)
        T.make_label(info, "自定义名称", size=9, fg=T.MUTED).grid(row=1, column=0, sticky="w", pady=4)
        custom_row = tk.Frame(info, bg=T.CARD)
        custom_row.grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=4)
        self.custom_name_var = tk.StringVar(value=str(self.cfg.get("device_alias") or ""))
        self.custom_name_entry = T.make_entry(custom_row, self.custom_name_var, width=24)
        self.custom_name_entry.pack(side="left", fill="x", expand=True, ipady=4)
        T.make_button(custom_row, "保存", self._save_custom_name, kind="secondary", small=True).pack(side="left", padx=(6, 0))
        T.make_label(info, "控制端显示名称", size=9, fg=T.MUTED).grid(row=2, column=0, sticky="w", pady=4)
        self.effective_name_label = T.make_label(info, "", size=10, weight="bold", fg=T.ACCENT)
        self.effective_name_label.grid(row=2, column=1, sticky="w", padx=(12, 0), pady=4)
        T.make_label(info, "服务端口", size=9, fg=T.MUTED).grid(row=3, column=0, sticky="w", pady=4)
        port_row = tk.Frame(info, bg=T.CARD)
        port_row.grid(row=3, column=1, sticky="w", padx=(12, 0), pady=4)
        self.host_port_var = tk.StringVar(value=str(self.cfg.get("port", DEFAULT_PORT)))
        self.host_port_entry = T.make_entry(port_row, self.host_port_var, width=7)
        self.host_port_entry.pack(side="left", ipady=4)
        T.make_label(port_row, "修改端口需先停止被控", size=9, fg=T.MUTED).pack(side="left", padx=(8, 0))
        self.host_port_var.trace_add("write", lambda *_: self._update_addr_label())
        T.make_label(info, "访问方式", size=9, fg=T.MUTED).grid(row=4, column=0, sticky="w", pady=4)
        self.access_label = T.make_label(info, "无需密码，局域网内直接连接", size=10, weight="bold")
        self.access_label.grid(row=4, column=1, sticky="w", padx=(12, 0), pady=4)
        T.make_label(info, "当前状态", size=9, fg=T.MUTED).grid(row=5, column=0, sticky="w", pady=4)
        self.host_detail_status_label = T.make_label(info, "未开启", size=10, weight="bold", fg=T.MUTED)
        self.host_detail_status_label.grid(row=5, column=1, sticky="w", padx=(12, 0), pady=4)
        self.host_status_label = self.host_detail_status_label
        T.make_label(body, "自定义名称留空时，控制端显示本机电脑名称；填写后控制端优先显示自定义名称。", size=9, fg=T.MUTED, wraplength=560, justify="left").pack(anchor="w", pady=(6, 0))

        self.allow_control_var = tk.BooleanVar(value=bool(self.cfg.get("allow_control", True)))
        allow_row = tk.Frame(body, bg=T.CARD)
        allow_row.pack(fill="x", pady=(10, 0))
        allow_text = tk.Frame(allow_row, bg=T.CARD)
        allow_text.pack(side="left", fill="x", expand=True)
        T.make_label(allow_text, "允许控制端操作鼠标键盘", size=10, weight="bold").pack(anchor="w")
        T.make_label(allow_text, "关闭后，所有已连接和新建连接都会被强制降为仅观看；开启后控制端才能移动鼠标、点击和打字。", size=9, fg=T.MUTED, wraplength=480, justify="left").pack(anchor="w", pady=(2, 0))
        T.ToggleSwitch(allow_row, self.allow_control_var, command=self._on_allow_control_toggle, bg=T.CARD).pack(side="right", anchor="n", padx=(8, 0))
        T.make_label(
            body,
            "公网 IPv6 地址可直接连接；未开启 TLS 加密时数据不加密，建议在“被控端设置”中开启 TLS 加密。"
            if E.SUPPORTS_PUBLIC_IPV6
            else "局域网版仅监听局域网 IPv4 地址，不开放公网连接；其他设备需与本机连接在同一局域网。",
            size=9,
            fg=T.AMBER if E.SUPPORTS_PUBLIC_IPV6 else T.MUTED,
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(6, 0))
        self.host_note_label = T.make_label(body, "", size=9, fg=T.ACCENT, wraplength=560, justify="left")
        self.host_note_label.pack(anchor="w", pady=(4, 0))

    def _build_clients_card(self, parent: tk.Frame) -> None:
        card = T.make_card(parent)
        card.pack(fill="x", pady=(0, 12))
        body = tk.Frame(card.body, bg=T.CARD)
        body.pack(fill="x", padx=6, pady=4)
        title_row = tk.Frame(body, bg=T.CARD)
        title_row.pack(fill="x")
        T.make_label(title_row, "已连接设备", size=13, weight="bold").pack(side="left")
        self.clients_count_label = T.make_label(title_row, "0 台", size=9, fg=T.MUTED)
        self.clients_count_label.pack(side="left", padx=(8, 0))
        self.clients_list = tk.Listbox(
            body,
            height=4,
            bg=T.FIELD,
            fg=T.TEXT,
            selectbackground="#DBEAFE",
            selectforeground=T.ACCENT_DARK,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.ACCENT,
            relief="flat",
            bd=0,
            font=T.font(9),
            activestyle="none",
            exportselection=False,
        )
        self.clients_list.pack(fill="x", pady=(8, 0))
        self.clients_empty_label = T.make_label(body, "暂无设备连接", size=9, fg=T.MUTED)
        self.clients_empty_label.pack(anchor="w", pady=(4, 0))
        client_btns = tk.Frame(body, bg=T.CARD)
        client_btns.pack(fill="x", pady=(8, 0))
        self.kick_btn = T.make_button(client_btns, "断开所选", self._on_disconnect_selected, kind="danger", small=True)
        self.kick_btn.pack(side="left")
        self.kick_all_btn = T.make_button(client_btns, "全部断开", self._on_disconnect_all, kind="ghost", small=True)
        self.kick_all_btn.pack(side="left", padx=(6, 0))
        T.make_button(client_btns, "聊天", self._open_host_chat, kind="secondary", small=True).pack(side="left", padx=(6, 0))
        T.make_button(client_btns, "终端记录", self._open_host_terminal, kind="secondary", small=True).pack(side="left", padx=(6, 0))
        self.open_receive_btn = T.make_button(client_btns, "打开接收文件夹", self._on_open_receive_folder, kind="secondary", small=True)
        self.open_receive_btn.pack(side="right")
        self.receive_label = T.make_label(body, f"文件接收目录：{receive_dir()}", size=9, fg=T.MUTED, wraplength=560, justify="left")
        self.receive_label.pack(anchor="w", pady=(8, 0))
        T.make_label(
            body,
            "同一时间仅允许一个控制端，其余自动降为仅观看。剪贴板自动双向同步；文件保存到上面的接收目录。刷新率由控制端选择（默认 120 FPS，可选 60–240 FPS）；带宽不足时自动降低码率并跳帧，分辨率保持不变。",
            size=9,
            fg=T.MUTED,
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(6, 0))

    # ------------------------------------------------------------- host actions
    def _effective_host_name(self) -> str:
        return str(self.cfg.get("device_alias") or "").strip() or self.host_name

    def _save_custom_name(self) -> None:
        alias = self.custom_name_var.get().strip()
        self.cfg["device_alias"] = alias
        save_config(self.cfg)
        display_name = self._effective_host_name()
        try:
            port = int(self.host_port_var.get().strip())
        except ValueError:
            port = DEFAULT_PORT
        self._self_filter = (display_name, port)
        if self.server is not None:
            self.server.set_host_name(display_name)
        self._update_addr_label()
        self._set_host_note(f"控制端将显示：{display_name}。", T.GREEN)

    def _update_addr_label(self) -> None:
        ips = get_local_ips()
        ipv6s = [ip for ip in get_local_ipv6() if self._is_public_ipv6(ip)] if E.SUPPORTS_PUBLIC_IPV6 else []
        port_text = self.host_port_var.get().strip()
        try:
            port = int(port_text)
            if not (1 <= port <= 65535):
                port = DEFAULT_PORT
        except ValueError:
            port = DEFAULT_PORT
        display_name = self._effective_host_name()
        self._self_filter = (display_name, port)
        self._current_ipv6s = ipv6s
        try:
            self.effective_name_label.configure(text=display_name)
        except (AttributeError, tk.TclError):
            pass
        if ips:
            self.addr_label.configure(text="\n".join(format_host_port(ip, port) for ip in ips))
        else:
            self.addr_label.configure(text="未检测到局域网地址")
        if self.ipv6_label is not None:
            if ipv6s:
                self.ipv6_label.configure(text="\n".join(format_host_port(ip, port) for ip in ipv6s), fg=T.BLUE)
            else:
                self.ipv6_label.configure(text="未检测到公网 IPv6 地址", fg=T.MUTED)
        password = str(self.cfg.get("password") or "")
        tls = bool(self.cfg.get("tls", False))
        if password and tls:
            access = "需要访问密码 · 已开启 TLS 加密"
        elif password:
            access = "需要访问密码 · 未加密"
        elif tls:
            access = "无需密码 · 已开启 TLS 加密"
        else:
            access = "无需密码，局域网内直接连接"
        try:
            self.access_label.configure(text=access)
        except tk.TclError:
            pass
        if not self.host_running:
            self.cfg["port"] = port
            save_config(self.cfg)

    @staticmethod
    def _is_public_ipv6(ip: str) -> bool:
        value = str(ip or "").strip().split("%")[0].lower()
        if ":" not in value:
            return False
        if value in ("::", "::1") or value.startswith(("fe80:", "fc", "fd", "ff")):
            return False
        try:
            addr = ipaddress.ip_address(value)
        except ValueError:
            return False
        return addr.version == 6 and addr.is_global and not addr.is_loopback and not addr.is_link_local and not addr.is_multicast

    @staticmethod
    def _parse_address_text(text: str):
        raw = str(text or "").strip()
        if not raw:
            return None
        line = next((item.strip() for item in raw.splitlines() if item.strip()), "")
        if not line:
            return None
        tls = None
        password = None
        if "://" in line:
            scheme, rest = line.split("://", 1)
            scheme = scheme.lower()
            if scheme in ("landesk", "landesk+tls"):
                tls = scheme == "landesk+tls"
                if "?" in rest:
                    rest, query = rest.split("?", 1)
                    for part in query.split("&"):
                        if part.startswith("password="):
                            password = unquote(part[9:])
                line = rest.rstrip("/")
        line = line.split("/", 1)[0].strip()
        if not line:
            return None
        host = ""
        port = None
        if line.startswith("["):
            end = line.find("]")
            if end == -1:
                return None
            host = line[1:end].strip()
            rest = line[end + 1:].strip()
            if rest.startswith(":"):
                port = rest[1:].strip()
        else:
            try:
                ipaddress.ip_address(line)
                host = line
            except ValueError:
                if ":" in line:
                    head, tail = line.rsplit(":", 1)
                    if tail.isdigit():
                        host = head.strip().strip("[]")
                        port = tail
                    else:
                        host = line
                else:
                    host = line
        if not host:
            return None
        port_value = None
        if port:
            try:
                port_value = int(port)
            except ValueError:
                port_value = None
        return host, port_value, tls, password

    def _on_copy_ipv6(self) -> None:
        ipv6s = list(getattr(self, "_current_ipv6s", []) or [])
        if not ipv6s:
            self._set_host_note("未检测到公网 IPv6 地址，请确认路由器已开启 IPv6 网络。", T.AMBER)
            return
        try:
            port = int(self.host_port_var.get().strip())
        except ValueError:
            port = DEFAULT_PORT
        text = "\n".join(format_host_port(ip, port) for ip in ipv6s)
        if set_clipboard_text(text):
            self._set_host_note("已复制公网 IPv6 地址和端口，可直接发给对方粘贴。", T.ACCENT)
        else:
            self._set_host_note("复制失败，请手动记录地址。", T.RED)

    def _on_paste_addr(self) -> None:
        try:
            text = get_clipboard_text()
        except Exception:
            text = ""
        parsed = self._parse_address_text(text)
        if parsed is None:
            self._set_connect_status("剪贴板为空或没有可识别的地址，请先复制对方的地址和端口。", T.RED)
            return
        host, port, tls, _password = parsed
        if ":" in host and not E.SUPPORTS_PUBLIC_IPV6:
            self._set_connect_status("局域网版仅支持局域网 IPv4 地址，公网直连请使用公网版。", T.AMBER)
            return
        if ":" in host and E.SUPPORTS_PUBLIC_IPV6:
            self._show_page("public")
        elif ":" not in host and self._current_page == "public":
            self._show_page("lan")
        self.ip_var.set(host)
        if port and 1 <= port <= 65535:
            self.port_var.set(str(port))
        display = format_host_port(host, port or self.port_var.get().strip() or DEFAULT_PORT)
        if ":" in host and not bool(self.cfg.get("tls", False)):
            self._set_connect_status(f"已粘贴 {display}；这是公网 IPv6 地址，连接前会提醒是否开启 TLS 加密。", T.AMBER)
        elif tls:
            self._set_connect_status(f"已粘贴 {display}；该地址要求 TLS 加密，请确认连接设置已开启 TLS 加密。", T.ACCENT)
        else:
            self._set_connect_status(f"已粘贴地址和端口：{display}，点击连接即可。", T.ACCENT)

    def _set_host_note(self, text: str, fg: str = T.ACCENT) -> None:
        self.host_note_label.configure(text=text, fg=fg)

    def _refresh_host_ui(self) -> None:
        buttons = []
        for name in ("host_toggle_btn", "public_host_toggle_btn", "lan_host_toggle_btn"):
            button = getattr(self, name, None)
            if button is not None:
                buttons.append(button)
        if self.host_running:
            for button in buttons:
                T.set_button_enabled(button, True, "danger")
                button.configure(text="停止远控")
            self.host_port_entry.configure(state="disabled")
        else:
            for button in buttons:
                T.set_button_enabled(button, True, "primary")
                button.configure(text="开启远控")
            self.host_port_entry.configure(state="normal")
        self._refresh_host_status()
        self._refresh_clients_ui()

    def _refresh_host_status(self) -> None:
        assist_var = getattr(self, "_uu_assist_enabled", None)
        if assist_var is not None:
            try:
                assist_var.set(bool(self.host_running))
            except tk.TclError:
                pass

        def set_status(text: str, fg: str) -> None:
            label = getattr(self, "host_status_label", None)
            if label is not None:
                try:
                    label.configure(text=text, fg=fg)
                except tk.TclError:
                    pass
            dot = getattr(self, "host_status_dot", None)
            if dot is not None:
                try:
                    dot.configure(fg=fg)
                except tk.TclError:
                    pass
            detail = getattr(self, "host_detail_status_label", None)
            if detail is not None:
                try:
                    detail.configure(text=text, fg=fg)
                except tk.TclError:
                    pass

        if not self.host_running:
            set_status("未开启", T.MUTED)
            self.header_pill.configure(text="被控未开启", fg=T.MUTED, bg="#F1F5F9")
            self._refresh_hero()
            self._update_uu_reminder()
            return
        clients = len(self._clients_snapshot)
        controller = self._host_status.get("controller") or ""
        fps = float(self._host_status.get("fps") or 0)
        quality = int(self._host_status.get("quality") or 100)
        quality_text = f" · 画质 {quality}%" if quality < 100 else ""
        backend = str(self._host_status.get("capture_backend") or "")
        backend_text = ""
        if backend:
            backend_text = f" · 采集 {backend.upper()}"
            if backend != "dxgi":
                backend_text += "（兼容模式，可能卡顿/缺开始菜单）"
        if clients == 0:
            set_status("已开启 · 等待连接", T.ACCENT)
            self.header_pill.configure(text="被控中 · 等待连接", fg=T.ACCENT_DARK, bg="#DBEAFE")
        elif controller:
            set_status(f"正在被控 · {clients} 个连接 · {fps:.0f} FPS{quality_text}{backend_text}", T.GREEN if backend in ("", "dxgi") else T.ACCENT_DARK)
            self.header_pill.configure(text=f"正在被控 · {clients} 个连接", fg="#166534", bg="#DCFCE7")
        else:
            set_status(f"正在观看 · {clients} 个连接 · {fps:.0f} FPS{quality_text}{backend_text}", T.BLUE if backend in ("", "dxgi") else T.ACCENT_DARK)
            self.header_pill.configure(text=f"正在观看 · {clients} 个连接", fg=T.ACCENT_DARK, bg="#DBEAFE")
        self._refresh_hero()
        self._update_uu_reminder()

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
            self.clients_list.insert(tk.END, f"{client['name']}  ·  {client['ip']}  ·  {mode_text}  ·  {client_fps} FPS")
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
        display_name = self._effective_host_name()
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
        self._host_status = {"fps": 0, "target_fps": DEFAULT_FPS, "quality": 90, "clients": 0, "controller": "", "kbps": 0, "capture_backend": "", "capture_ms": 0.0}
        self._refresh_host_ui()
        self._set_host_note(
            "被控已开启。局域网 IPv4 和公网 IPv6 地址均可连接；若其他设备连不上，请在防火墙中允许蓝桌访问网络。"
            if E.SUPPORTS_PUBLIC_IPV6
            else "被控已开启。同一局域网内的设备可通过 IPv4 地址连接；若连不上，请在防火墙中允许蓝桌访问网络。",
            T.GREEN,
        )
        self._discovery_wake.set()
        self._sync_tray()

    def _stop_host(self) -> None:
        server = self.server
        self.server = None
        self.host_running = False
        self._clients_snapshot = []
        self._host_status = {"fps": 0, "target_fps": DEFAULT_FPS, "quality": 90, "clients": 0, "controller": "", "kbps": 0, "capture_backend": "", "capture_ms": 0.0}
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
        self._sync_tray()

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
                self._set_host_note("已复制 IPv4 地址。", T.ACCENT)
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
            if E.SUPPORTS_PUBLIC_IPV6:
                text = "可操作远端鼠标键盘、拖拽发送文件，剪贴板自动双向同步；支持同时连接多台电脑，在标签页间切换；若已有其他控制端，会自动降为仅观看。使用公网 IPv6 地址连接时会提醒开启 TLS 加密。"
            else:
                text = "可操作远端鼠标键盘、拖拽发送文件，剪贴板自动双向同步；支持同时连接多台电脑，在标签页间切换；若已有其他控制端，会自动降为仅观看。局域网版仅支持局域网 IPv4 地址。"
        else:
            text = "只接收远端画面和剪贴板，不向远端发送任何鼠标、键盘、文件或剪贴板操作。"
        for label in getattr(self, "_mode_desc_labels", []):
            try:
                label.configure(text=text)
            except tk.TclError:
                pass
        if save:
            self.cfg["last_mode"] = mode
            save_config(self.cfg)

    def _on_refresh(self) -> None:
        self.discovery_status_label.configure(text="正在搜索局域网内的电脑…", fg=T.ACCENT)
        self._discovery_wake.set()

    def _update_selected_host_label(self, host: Optional[dict] = None) -> None:
        label = getattr(self, "selected_host_label", None)
        if label is None:
            return
        try:
            if host:
                label.configure(
                    text=f"✓ 已选中：{host['name']} · {format_host_port(host['ip'], host['port'])}",
                    fg=T.ACCENT_DARK,
                )
            else:
                label.configure(text="未选择设备", fg=T.MUTED)
        except tk.TclError:
            pass

    def _on_host_select(self, _event=None) -> None:
        selection = self.hosts_list.curselection()
        if not selection:
            return
        index = selection[0]
        if 0 <= index < len(self._discovered):
            host = self._discovered[index]
            self._selected_host_key = (host.get("name"), host.get("ip"), host.get("port"))
            self.ip_var.set(host["ip"])
            self.port_var.set(str(host["port"]))
            self._set_connect_status(f"已选择 {host['name']}，双击或点击“连接”即可远控。", T.ACCENT)
            self._update_selected_host_label(host)

    def _on_host_double_click(self, event=None) -> None:
        if event is not None:
            try:
                index = self.hosts_list.nearest(event.y)
            except tk.TclError:
                index = -1
            if 0 <= index < len(self._discovered):
                self.hosts_list.selection_clear(0, tk.END)
                self.hosts_list.selection_set(index)
                self.hosts_list.activate(index)
        self._on_host_select()
        self._on_connect()

    def _set_connect_status(self, text: str, fg: str = T.MUTED) -> None:
        for label in getattr(self, "_connect_status_labels", []):
            try:
                label.configure(text=text, fg=fg)
            except tk.TclError:
                pass

    def _set_connect_enabled(self, enabled: bool, text: str = "连接") -> None:
        for button in getattr(self, "_connect_buttons", []):
            try:
                button.configure(text=text)
                T.set_button_enabled(button, enabled, "primary")
            except tk.TclError:
                pass

    def _on_connect(self) -> None:
        ip = self.ip_var.get().strip()
        if ip.startswith("[") and ip.endswith("]"):
            ip = ip[1:-1].strip()
        port_text = self.port_var.get().strip()
        if not ip:
            self._set_connect_status("请输入电脑的网络地址，或从左侧“我的设备”选择发现的电脑。", T.RED)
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
        self.connect_to(ip, port, mode)

    def connect_to(self, ip: str, port, mode: str = "control", tls_confirmed: bool = False) -> None:
        ip = str(ip or "").strip()
        if ip.startswith("[") and ip.endswith("]"):
            ip = ip[1:-1].strip()
        if not ip:
            self._set_connect_status("请输入电脑的网络地址，或从左侧“我的设备”选择发现的电脑。", T.RED)
            return
        try:
            port = int(port)
        except (TypeError, ValueError):
            self._set_connect_status("端口必须是 1-65535 的数字。", T.RED)
            return
        if not (1 <= port <= 65535):
            self._set_connect_status("端口必须是 1-65535 的数字。", T.RED)
            return
        is_ipv6 = ":" in ip
        if is_ipv6 and not E.SUPPORTS_PUBLIC_IPV6:
            self._set_connect_status("局域网版仅支持局域网 IPv4 地址，公网直连请使用公网版。", T.AMBER)
            return
        tls_enabled = bool(self.cfg.get("tls", False))
        if is_ipv6 and not tls_enabled and not tls_confirmed:
            confirmed = messagebox.askyesno(
                "公网连接安全提醒",
                "你正在通过公网 IPv6 地址连接，但当前没有开启 TLS 加密。\n\n"
                "画面、键盘输入、剪贴板和文件内容可能被网络中的其他人截获。\n"
                "建议先到“连接设置”中开启 TLS 加密。\n\n"
                "仍要继续连接吗？",
                parent=self.root,
            )
            if not confirmed:
                self._set_connect_status("已取消连接。建议先在“连接设置”中开启 TLS 加密。", T.AMBER)
                return
        mode = normalize_mode(mode)
        fps = normalize_fps(self.cfg.get("last_fps", DEFAULT_FPS), DEFAULT_FPS)
        self.cfg["last_host"] = ip
        self.cfg["last_port"] = port
        self.cfg["last_mode"] = mode
        self._last_connect_target = (ip, port)
        save_config(self.cfg)
        self._start_connection(ip, port, mode, fps)

    def _start_connection(self, ip: str, port: int, mode: str, fps: int) -> None:
        tls_enabled = bool(self.cfg.get("tls", False))
        display = format_host_port(ip, port)
        is_ipv6 = ":" in ip
        if is_ipv6 and E.SUPPORTS_PUBLIC_IPV6:
            if tls_enabled:
                self._set_connect_status(f"正在通过公网 IPv6 地址 TLS 加密连接 {display}…", T.ACCENT)
            else:
                self._set_connect_status(f"正在通过公网 IPv6 地址连接 {display}（未加密）…", T.AMBER)
        else:
            self._set_connect_status(f"正在连接 {display}…", T.ACCENT)
        client = RemoteClient(
            on_frame=lambda jpeg, width, height, seq: self._on_client_frame(client, jpeg, width, height, seq),
            on_image=lambda image, width, height, seq: self._on_client_image(client, image, width, height, seq),
            on_state=lambda state, message: self._client_events.put(("state", client, state, message)),
            on_stats=lambda fps, kbps: self._client_events.put(("stats", client, fps, kbps)),
            on_clipboard=lambda text: self._client_events.put(("clipboard", client, text)),
            on_toast=lambda text: self._client_events.put(("toast", client, text)),
            on_mode_changed=lambda mode, reason: self._client_events.put(("mode_changed", client, mode, reason)),
            on_file_event=lambda event, payload: self._client_events.put(("file", client, event, payload)),
            on_clipboard_image=lambda data: self._client_events.put(("clipboard_image", client, data)),
            on_chat=lambda payload: self._client_events.put(("chat", client, payload)),
            on_annotation=lambda payload: self._client_events.put(("annotation", client, payload)),
            on_terminal=lambda payload: self._client_events.put(("terminal", client, payload)),
            on_power=lambda payload: self._client_events.put(("power", client, payload)),
            on_wol=lambda payload: self._client_events.put(("wol", client, payload)),
            on_video_changed=lambda payload: self._client_events.put(("video_changed", client, payload)),
            on_monitor_changed=lambda monitor: self._client_events.put(("monitor_changed", client, monitor)),
            on_audio_changed=lambda enabled: self._client_events.put(("audio_changed", client, enabled)),
            on_mic_changed=lambda enabled: self._client_events.put(("mic_changed", client, enabled)),
            on_file_list=lambda payload: self._client_events.put(("file_list", client, payload)),
            on_latency=lambda ms: self._client_events.put(("latency", client, ms)),
            on_approval_pending=lambda message: self._client_events.put(("approval_pending", client, message)),
            on_cursor_state=lambda visible, relative: self._client_events.put(("cursor_state", client, visible, relative)),
            on_game_mode_changed=lambda payload: self._client_events.put(("game_mode_changed", client, payload)),
            on_host_stats=lambda payload: self._client_events.put(("host_stats", client, payload)),
            on_control_conflict=lambda current: self._ask_control_conflict(current),
        )
        self._pending_clients[client] = (ip, port, mode)
        self._connecting = True
        self.client = client
        self._set_connect_enabled(True, "连接")
        threading.Thread(
            target=self._connect_worker,
            args=(client, ip, port, mode, fps),
            name="LanDeskConnect",
            daemon=True,
        ).start()

    def _ask_control_conflict(self, current_name: str) -> str:
        result = {"choice": "view"}
        ready = threading.Event()
        def show():
            try:
                win = tk.Toplevel(self.root)
                win.title("控制冲突")
                win.configure(bg=T.BG)
                win.geometry("460x240")
                win.transient(self.root)
                win.grab_set()
                body = tk.Frame(win, bg=T.CARD)
                body.pack(fill="both", expand=True, padx=16, pady=16)
                T.make_label(body, "已有其他控制端正在操作", size=12, weight="bold").pack(anchor="w")
                T.make_label(body, f"当前控制端：{current_name}。请选择本次连接方式：", size=9, fg=T.MUTED, wraplength=410, justify="left").pack(anchor="w", pady=(4, 12))
                def choose(choice):
                    result["choice"] = choice
                    try:
                        win.grab_release(); win.destroy()
                    except tk.TclError:
                        pass
                    ready.set()
                T.make_button(body, "观看模式（不打断当前控制端）", lambda: choose("view"), kind="secondary").pack(fill="x", pady=4)
                T.make_button(body, "远控模式（踢掉当前控制端）", lambda: choose("takeover"), kind="primary").pack(fill="x", pady=4)
                T.make_button(body, "取消连接", lambda: choose("view"), kind="ghost").pack(fill="x", pady=(8, 0))
                win.protocol("WM_DELETE_WINDOW", lambda: choose("view"))
            except Exception:
                ready.set()
        try:
            self.root.after(0, show)
        except Exception:
            return "view"
        ready.wait(timeout=29.0)
        return result["choice"]

    def _connect_worker(self, client: RemoteClient, ip: str, port: int, mode: str, fps: int) -> None:
        try:
            cfg = self.cfg
            client_password = self._connect_password_override if self._connect_password_override is not None else str(cfg.get("password") or "")
            self._connect_password_override = None
            info = client.connect(
                ip,
                port,
                mode,
                self.host_name,
                timeout=70.0,
                fps=fps,
                password=str(client_password or ""),
                totp=str(cfg.get("totp_code") or ""),
                tls=bool(cfg.get("tls", False)),
                fingerprint=str(cfg.get("fingerprint") or ""),
                codec=normalize_codec(cfg.get("codec"), "h264"),
                quality=normalize_quality(cfg.get("quality"), "high"),
                resolution=normalize_resolution(cfg.get("resolution"), "native"),
                color_mode=normalize_color_mode(cfg.get("color_mode"), "444"),
                hardware=bool(cfg.get("hardware", True)),
                bitrate_kbps=int(cfg.get("bitrate_kbps") or 0),
                custom_crf=int(cfg.get("custom_crf") or 20),
                monitor=int(cfg.get("monitor") or 0),
                audio=bool(cfg.get("audio", False)),
                mic=bool(cfg.get("mic", False)),
            )
            self._client_events.put(("connected", client, info))
        except Exception as exc:
            self._client_events.put(("connect_error", client, str(exc)))

    def _on_client_frame(self, client, jpeg: bytes, width: int, height: int, seq: int) -> None:
        pane = self._client_panes.get(client)
        if pane is not None and not getattr(pane, "_closed", False):
            pane.push_frame(jpeg, width, height, seq)
        else:
            self._pending_frames[client] = (jpeg, width, height, seq)

    def _on_client_image(self, client, image, width: int, height: int, seq: int) -> None:
        pane = self._client_panes.get(client)
        if pane is not None and not getattr(pane, "_closed", False):
            pane.push_image(image, width, height, seq)
        else:
            self._pending_frames[client] = (image, width, height, seq)

    def on_active_session_changed(self, pane) -> None:
        if pane is not None:
            self.client = pane.client

    def on_session_closed(self, pane) -> None:
        for client, mapped in list(self._client_panes.items()):
            if mapped is pane:
                self._client_panes.pop(client, None)
                self._pending_frames.pop(client, None)
        if self.client is getattr(pane, "client", None):
            self.client = None
            if self.viewer is not None and getattr(self.viewer, "_active", None) is not None:
                self.client = self.viewer._active.client
        if self.viewer is not None:
            count = len(getattr(self.viewer, "_panes", []))
            if count > 0:
                self._set_connect_status(f"已断开与 {getattr(pane, 'host_name', '远端电脑')} 的连接，剩余 {count} 个会话。", T.MUTED)

    def on_viewer_closed(self, viewer: ViewerWindow) -> None:
        if self.viewer is not viewer:
            return
        self.viewer = None
        self._refresh_hero()
        self.client = None
        self._client_panes.clear()
        self._pending_frames.clear()
        self._connecting = bool(self._pending_clients)
        self._set_connect_enabled(True, "连接")
        if self._pending_clients:
            self._set_connect_status(f"正在连接 {len(self._pending_clients)} 个会话…", T.ACCENT)
        else:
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
                    was_clients = bool(self._clients_snapshot)
                    self._clients_snapshot = payload
                    if was_clients and not payload:
                        if rotate_on_disconnect(self.cfg):
                            save_config(self.cfg)
                            if self.server is not None:
                                self.server.set_password(str(self.cfg.get("password") or ""))
                            self._uu_refresh_password_label()
                            self._schedule_password_clock()
                            self._set_host_note("连接已断开，访问密码已自动刷新。", T.ACCENT)
                    self._refresh_clients_ui()
                    self._update_privacy_overlay(bool(payload))
                    self._update_uu_reminder()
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
        try:
            while True:
                hosts = self._manual_scan_queue.get_nowait()
                self._uu_apply_scan_result(hosts)
        except queue.Empty:
            pass
        self.root.after(80, self._poll_events)

    def _handle_client_event(self, event: tuple) -> None:
        kind = event[0]
        client = event[1] if len(event) > 1 else None
        if kind == "connected":
            _, client, info = event
            if client not in self._pending_clients:
                return
            self._pending_clients.pop(client, None)
            self._connecting = bool(self._pending_clients)
            is_new, device = self._remember_device(info)
            display_name = str(device.get("alias") or device.get("name") or info.get("host_name") or "远端电脑")
            target_host, target_port = getattr(self, "_last_connect_target", ("", DEFAULT_PORT))
            self._record_history(str(target_host or self.ip_var.get() or ""), int(target_port or self.port_var.get() or DEFAULT_PORT), name=display_name, result="已连接")
            self._uu_refresh_password_label()
            if self.viewer is None:
                self.viewer = ViewerWindow(self, client, info)
                self._refresh_hero()
                pane = self.viewer._active
            else:
                pane = self.viewer.add_session(client, info)
            self._client_panes[client] = pane
            self.client = client
            pending = self._pending_frames.pop(client, None)
            if pending is not None:
                payload, width, height, seq = pending
                if isinstance(payload, (bytes, bytearray)):
                    pane.push_frame(payload, width, height, seq)
                else:
                    pane.push_image(payload, width, height, seq)
            self._set_connect_enabled(True, "连接")
            if self._pending_power_action and self._pending_power_target == (str(getattr(self, "_last_connect_target", ("", 0))[0] or ""), int(getattr(self, "_last_connect_target", ("", 0))[1] or 0)):
                action = self._pending_power_action
                self._pending_power_action = None
                self._pending_power_target = None
                if normalize_mode(info.get("mode")) == "control":
                    delay = 5 if action in ("shutdown", "reboot") else 0
                    try:
                        client.send_power(action, delay=delay)
                        names = {"lock": "锁定", "reboot": "重启", "shutdown": "关机", "sleep": "睡眠", "logoff": "注销"}
                        if action in ("shutdown", "reboot"):
                            pane._show_toast(f"已发送{names.get(action, action)}指令，将在 {delay} 秒后执行")
                        else:
                            pane._show_toast(f"已发送电源操作：{names.get(action, action)}")
                    except Exception:
                        pass
                else:
                    pane._show_toast("当前为仅观看模式，无法执行电源操作")
            count = len(getattr(self.viewer, "_panes", []))
            mode_text = "控制模式" if normalize_mode(info.get("mode")) == "control" else "仅观看模式"
            device_text = "新设备" if is_new else "已连接过"
            suffix = f" · 当前共 {count} 个会话" if count > 1 else ""
            if info.get("ipv6") and E.SUPPORTS_PUBLIC_IPV6:
                if info.get("encrypted"):
                    self._set_connect_status(f"已通过公网 IPv6 地址 TLS 加密连接到 {display_name}（{mode_text}，{device_text}）{suffix}。", T.GREEN)
                else:
                    self._set_connect_status(f"已通过公网 IPv6 地址连接到 {display_name}（{mode_text}，{device_text}，未加密，请注意网络安全）{suffix}。", T.AMBER)
            else:
                self._set_connect_status(f"已连接到 {display_name}（{mode_text}，{device_text}）{suffix}。", T.GREEN)
            try:
                self.viewer.win.lift()
                self.viewer.win.focus_force()
            except tk.TclError:
                pass
        elif kind == "connect_error":
            _, client, message = event
            self._pending_clients.pop(client, None)
            self._pending_frames.pop(client, None)
            self._connecting = bool(self._pending_clients)
            if self.client is client:
                self.client = None
                if self.viewer is not None and getattr(self.viewer, "_active", None) is not None:
                    self.client = self.viewer._active.client
            self._set_connect_enabled(True, "连接")
            self._set_connect_status(f"连接失败：{message}", T.RED)
        else:
            pane = self._client_panes.get(client)
            if pane is None:
                if kind == "state" and len(event) > 2 and event[2] == "closed":
                    self._pending_clients.pop(client, None)
                    self._pending_frames.pop(client, None)
                    self._connecting = bool(self._pending_clients)
                return
            if kind == "state":
                state = event[2] if len(event) > 2 else ""
                message = event[3] if len(event) > 3 else ""
                if state == "closed":
                    pane.push_event("closed", message)
            elif kind == "stats":
                pane.push_event("stats", event[2], event[3])
            elif kind == "clipboard":
                pane.push_event("clipboard", event[2])
            elif kind == "toast":
                pane.push_event("toast", event[2])
            elif kind == "mode_changed":
                pane.push_event("mode_changed", event[2], event[3])
            elif kind == "file":
                pane.push_event("file", event[2], event[3])
            elif kind == "clipboard_image":
                pane.push_event("clipboard_image", event[2])
            elif kind == "cursor_state":
                pane.push_event("cursor_state", event[2], event[3])
            elif kind == "game_mode_changed":
                pane.push_event("game_mode_changed", event[2])
            elif kind == "host_stats":
                pane.push_event("host_stats", event[2])
            elif kind in (
                "chat", "annotation", "terminal", "power", "wol", "video_changed",
                "monitor_changed", "audio_changed", "mic_changed", "file_list", "latency", "approval_pending",
            ):
                pane.push_event(kind, event[2] if len(event) > 2 else None)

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
                self.hosts_list.insert(tk.END, f"{host['name']}  ·  {format_host_port(host['ip'], host['port'])}  ·  {control_text}{screen}")
            selected_key = getattr(self, "_selected_host_key", None)
            selected_index = None
            if selected_key:
                for idx, host in enumerate(hosts):
                    if (host.get("name"), host.get("ip"), host.get("port")) == selected_key:
                        selected_index = idx
                        break
            if selected_index is not None:
                self.hosts_list.selection_set(selected_index)
                self.hosts_list.activate(selected_index)
                self.hosts_list.see(selected_index)
                self._update_selected_host_label(hosts[selected_index])
            else:
                self._selected_host_key = None
                self._update_selected_host_label(None)
        if hosts:
            self.discovery_status_label.configure(text=f"发现 {len(hosts)} 台电脑，单击选中，双击快速开启远控。", fg=T.MUTED)
        else:
            self.discovery_status_label.configure(text="未发现电脑，可手动输入网络地址或点击刷新。", fg=T.MUTED)

    # ---------------------------------------------------------- recent/favorites
    def _record_history(self, ip: str, port: int, name: str = "", result: str = "已连接") -> None:
        if not ip:
            return
        entries = [e for e in self.cfg.get("history", []) if isinstance(e, dict)]
        entries = [e for e in entries if not ((e.get("host") == ip and int(e.get("port") or 0) == port) or (name and str(e.get("name") or "").casefold() == name.casefold()))]
        entries.insert(0, {"host": ip, "port": port, "name": name or ip, "time": time.time(), "result": result, "duration": None})
        self.cfg["history"] = entries[:50]
        save_config(self.cfg)
        self._refresh_recent_menu()
        if hasattr(self, "_uu_pages") and "history" in self._uu_pages:
            self._uu_rebuild_page("history")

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
            label = f"{'★ ' if entry['favorite'] else ''}{format_host_port(entry['host'], entry['port'])}"
            menu.add_command(label=label, command=lambda e=entry: self._select_recent(e))
        self.recent_var.set("选择最近连接…")

    def _select_recent(self, entry: dict) -> None:
        host = str(entry.get("host") or "")
        if host:
            self._show_page("public" if E.SUPPORTS_PUBLIC_IPV6 and ":" in host else "lan")
        self.ip_var.set(host)
        self.port_var.set(str(entry.get("port") or DEFAULT_PORT))
        self.recent_var.set(f"{'★ ' if entry.get('favorite') else ''}{format_host_port(entry.get('host'), entry.get('port'))}")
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
            self._set_connect_status("请先填写网络地址再收藏。", T.RED)
            return
        favorites = [e for e in self.cfg.get("favorites", []) if isinstance(e, dict)]
        exists = any(e.get("host") == ip and int(e.get("port") or 0) == port for e in favorites)
        if exists:
            favorites = [e for e in favorites if not (e.get("host") == ip and int(e.get("port") or 0) == port)]
            self._set_connect_status(f"已取消收藏 {format_host_port(ip, port)}。", T.MUTED)
        else:
            favorites.insert(0, {"host": ip, "port": port})
            self._set_connect_status(f"已收藏 {format_host_port(ip, port)}。", T.GREEN)
        self.cfg["favorites"] = favorites[:50]
        save_config(self.cfg)
        self._refresh_recent_menu()

    def _refresh_devices_list(self) -> None:
        try:
            self.devices_list.delete(0, tk.END)
        except (AttributeError, tk.TclError):
            return
        devices = [d for d in self.cfg.get("devices", []) if isinstance(d, dict) and str(d.get("name") or "").strip()]
        self._device_entries = devices
        for device in devices:
            name = str(device.get("name") or "").strip()
            alias = str(device.get("alias") or "").strip()
            note = str(device.get("note") or "").strip()
            title = f"{alias}（{name}）" if alias and alias != name else name
            host = str(device.get("host") or "").strip()
            port = int(device.get("port") or DEFAULT_PORT)
            address = format_host_port(host, port) if host else ""
            line = title
            if note:
                line += f" · {note}"
            if address:
                line += f" · {address}"
            self.devices_list.insert(tk.END, line)

    def _on_device_select(self, _event=None) -> None:
        selection = self.devices_list.curselection()
        if not selection:
            return
        index = selection[0]
        if not (0 <= index < len(self._device_entries)):
            return
        device = self._device_entries[index]
        host = str(device.get("host") or "").strip()
        port = int(device.get("port") or DEFAULT_PORT)
        if host:
            if E.SUPPORTS_PUBLIC_IPV6 and ":" in host:
                self._show_page("public")
            else:
                self._show_page("lan")
            self.ip_var.set(host)
            self.port_var.set(str(port))
            display = format_host_port(host, port)
            alias = str(device.get("alias") or "").strip()
            name = str(device.get("name") or "").strip()
            label = f"{alias}（{name}）" if alias and alias != name else name
            self._set_connect_status(f"已填入 {label} 的地址：{display}，点击连接即可。", T.ACCENT)

    def _on_edit_device(self) -> None:
        selection = self.devices_list.curselection()
        if not selection:
            messagebox.showinfo("提示", "请先在“连接过的设备”列表中选择一台设备。", parent=self.root)
            return
        index = selection[0]
        if not (0 <= index < len(self._device_entries)):
            return
        device = self._device_entries[index]
        win = tk.Toplevel(self.root)
        win.title("编辑设备别名和备注")
        win.configure(bg=T.BG)
        win.geometry("480x360")
        win.minsize(420, 320)
        body = tk.Frame(win, bg=T.CARD)
        body.pack(fill="both", expand=True, padx=14, pady=14)
        T.make_label(body, f"设备名：{device.get('name', '')}", size=11, weight="bold").pack(anchor="w")
        T.make_label(body, "设备名来自被控电脑的自定义名称；未设置时使用电脑名称。同一设备名换了网络地址仍算同一台设备。", size=9, fg=T.MUTED, wraplength=420, justify="left").pack(anchor="w", pady=(4, 10))
        T.make_label(body, "别名", size=10, weight="bold").pack(anchor="w")
        alias_var = tk.StringVar(value=str(device.get("alias") or ""))
        T.make_entry(body, alias_var, width=36).pack(fill="x", pady=(4, 2), ipady=4)
        T.make_label(body, "留空则显示设备名；填写后列表和连接提示会优先显示别名，方便识别。", size=9, fg=T.MUTED, wraplength=420, justify="left").pack(anchor="w", pady=(0, 10))
        T.make_label(body, "备注", size=10, weight="bold").pack(anchor="w")
        note_var = tk.StringVar(value=str(device.get("note") or ""))
        T.make_entry(body, note_var, width=36).pack(fill="x", pady=(4, 2), ipady=4)
        T.make_label(body, "例如“客厅电脑”“公司测试机”，只保存在本机，不会发送给被控端。", size=9, fg=T.MUTED, wraplength=420, justify="left").pack(anchor="w")
        footer = tk.Frame(win, bg=T.BG)
        footer.pack(fill="x", padx=14, pady=(0, 14))
        def save():
            device["alias"] = alias_var.get().strip()
            device["note"] = note_var.get().strip()
            save_config(self.cfg)
            self._refresh_devices_list()
            self._set_connect_status(f"已保存 {device.get('name', '')} 的别名和备注。", T.GREEN)
            win.destroy()
        T.make_button(footer, "取消", win.destroy, kind="ghost").pack(side="right")
        T.make_button(footer, "保存", save, kind="primary").pack(side="right", padx=(0, 8))

    def _remember_device(self, info: dict) -> tuple[bool, dict]:
        name = str(info.get("host_name") or "").strip() or "未知设备"
        host, port = getattr(self, "_last_connect_target", ("", DEFAULT_PORT))
        host = str(host or self.ip_var.get() or "").strip()
        try:
            port = int(port or self.port_var.get() or DEFAULT_PORT)
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        devices = [d for d in self.cfg.get("devices", []) if isinstance(d, dict) and str(d.get("name") or "").strip()]
        found = None
        for device in devices:
            if str(device.get("name") or "").strip().casefold() == name.casefold():
                found = device
                break
        is_new = found is None
        if found is None:
            found = {"name": name, "host": host, "port": port, "alias": "", "note": "", "last_time": time.time(), "connect_count": 1, "mac": str(info.get("mac") or ""), "last_result": "已连接"}
            devices.insert(0, found)
        else:
            if host:
                found["host"] = host
            if info.get("mac"):
                found["mac"] = str(info.get("mac") or "")
            found["port"] = port
            found["last_time"] = time.time()
            found["connect_count"] = int(found.get("connect_count") or 0) + 1
            found["last_result"] = "已连接"
            devices.remove(found)
            devices.insert(0, found)
        self.cfg["devices"] = devices[:100]
        save_config(self.cfg)
        self._refresh_devices_list()
        return is_new, found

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
        win.geometry("760x800")
        win.minsize(680, 640)
        notebook = ttk.Notebook(win)
        notebook.pack(fill="both", expand=True, padx=12, pady=(12, 8))
        tabs = {}
        for key, title in (("security", "安全"), ("privacy", "隐私与自动化"), ("permissions", "权限"), ("files", "文件与集成")):
            outer = tk.Frame(notebook, bg=T.CARD)
            notebook.add(outer, text=title)
            scroll = T.ScrollableFrame(outer, bg=T.CARD)
            scroll.pack(fill="both", expand=True)
            tabs[key] = scroll.body

        def section(parent, title, desc=""):
            box = tk.Frame(parent, bg=T.CARD)
            box.pack(fill="x", padx=18, pady=(14, 0))
            T.make_label(box, title, size=11, weight="bold").pack(anchor="w")
            if desc:
                T.make_label(box, desc, size=9, fg=T.MUTED, wraplength=640, justify="left").pack(anchor="w", pady=(2, 0))
            return box

        def toggle(parent, title, desc, value, command=None):
            var = tk.BooleanVar(value=bool(value))
            row = tk.Frame(parent, bg=T.CARD)
            row.pack(fill="x", padx=18, pady=(10, 0))
            left = tk.Frame(row, bg=T.CARD)
            left.pack(side="left", fill="x", expand=True)
            T.make_label(left, title, size=10, weight="bold").pack(anchor="w")
            T.make_label(left, desc, size=9, fg=T.MUTED, wraplength=480, justify="left").pack(anchor="w", pady=(2, 0))
            T.ToggleSwitch(row, var, command=command, bg=T.CARD).pack(side="right", anchor="n", padx=(10, 0), pady=(2, 0))
            return var

        def field(parent, title, desc, widget):
            row = tk.Frame(parent, bg=T.CARD)
            row.pack(fill="x", padx=18, pady=(10, 0))
            T.make_label(row, title, size=10, weight="bold").pack(anchor="w")
            widget.pack(fill="x", pady=(4, 0), ipady=4)
            T.make_label(row, desc, size=9, fg=T.MUTED, wraplength=640, justify="left").pack(anchor="w", pady=(3, 0))
            return widget

        tls_advice = "使用公网 IPv6 地址时强烈建议开启" if E.SUPPORTS_PUBLIC_IPV6 else "局域网内使用时可选开启"
        sec = tabs["security"]
        section(sec, "访问密码与动态口令", "保护被控端不被陌生人连接；留空表示关闭对应验证。")
        pw_var = tk.StringVar(value=str(self.cfg.get("password") or ""))
        field(sec, "访问密码", "留空表示无需密码，局域网内可直接连接。设置密码后，控制端必须输入相同密码才能连接；密码越长越安全，但每次连接需要多输入一次。", T.make_entry(sec, pw_var, width=30, show="*"))
        totp_var = tk.StringVar(value=str(self.cfg.get("totp_secret") or ""))
        field(sec, "动态口令密钥", "留空关闭。开启后控制端还需输入每 30 秒变化的 6 位动态口令，安全性更高；需要手机或验证器应用配合，忘记密钥将无法连接。", T.make_entry(sec, totp_var, width=30))
        totp_btns = tk.Frame(sec, bg=T.CARD)
        totp_btns.pack(fill="x", padx=18, pady=(8, 0))
        def gen_totp():
            totp_var.set(generate_totp_secret())
            self._set_host_note("已生成新的动态口令密钥，保存后生效。", T.ACCENT)
        def show_totp():
            code = totp_code(totp_var.get().strip())
            messagebox.showinfo("当前动态口令", f"{code}\n30 秒内有效" if code else "未设置动态口令密钥", parent=win)
        T.make_button(totp_btns, "生成新密钥", gen_totp, kind="secondary", small=True).pack(side="left")
        T.make_button(totp_btns, "显示当前口令", show_totp, kind="ghost", small=True).pack(side="left", padx=(6, 0))
        approval_var = toggle(sec, "新连接需要本机手动批准", "开启后，每次有新设备连接都会在本机弹窗询问，防止陌生人偷偷连接；无人值守时可能无法及时批准。", self.cfg.get("require_approval", False))
        tls_var = toggle(sec, "启用 TLS 加密", f"开启后画面、键盘、文件和剪贴板都会加密，{tls_advice}；首次连接会生成自签证书，速度略降，修改后需重启被控端生效。", self.cfg.get("tls", False))
        multi_var = toggle(sec, "允许多个控制端同时控制", "关闭时同一时间只允许一个控制端操作，其余自动降为仅观看，避免鼠标互相抢夺；开启后多个控制端可同时操作，但可能互相干扰。", self.cfg.get("allow_multi_control", False))
        autostart_var = toggle(sec, "开机自动启动蓝桌", "开启后在 Windows 开机时自动启动蓝桌，适合长期被控的电脑；会占用少量内存，可在任务管理器关闭。", self.cfg.get("autostart", False))
        fp = ""
        if self.server is not None:
            fp = self.server.cert_fingerprint
        if fp:
            T.make_label(sec, f"当前证书指纹（控制端可核对）：{fp}", size=8, fg=T.MUTED, bg=T.CARD, wraplength=640, justify="left").pack(anchor="w", padx=18, pady=(10, 0))

        priv = tabs["privacy"]
        section(priv, "隐私保护", "被控期间保护本机屏幕、声音和现场操作；关闭后更省事，但隐私保护较弱。")
        privacy_var = toggle(priv, "隐私屏", "开启后本机屏幕变黑并显示提示，远程画面仍正常可见，防止旁边的人看到操作内容；本机使用者会看不到画面。", self.cfg.get("privacy_screen", False))
        mute_var = toggle(priv, "被控期间静音本机", "开启后被控时本机扬声器静音，避免远程声音和本机声音重叠；本机使用者听不到提示音。", self.cfg.get("host_mute", False))
        autolock_var = toggle(priv, "最后一个连接断开后自动锁屏", "开启后所有控制端断开时自动锁定电脑，防止忘记锁屏；需要本机账户已设置密码。", self.cfg.get("auto_lock", False))
        lock_var = toggle(priv, "被控期间锁定本机物理键鼠", "开启后被控时本机键盘鼠标暂时失效，防止现场误操作；本机使用者无法操作，紧急时可在远程端关闭。", self.cfg.get("physical_input_lock", False))
        wallpaper_var = toggle(priv, "被控期间隐藏本机壁纸", "开启后被控时本机桌面壁纸变黑，减少画面传输量并保护隐私；本机桌面会暂时变黑。", self.cfg.get("hide_wallpaper", False))
        sleep_var = toggle(priv, "被控期间阻止本机休眠", "开启后被控时电脑不会自动睡眠，保证远程随时在线；会增加少量耗电。", self.cfg.get("prevent_sleep", True))
        rec_var = toggle(priv, "被控期间自动录制会话", "开启后每次被控自动录制为视频文件，方便事后回看；会占用磁盘空间并增加少量性能开销。", self.cfg.get("recording", False))
        wm_var = tk.StringVar(value=str(self.cfg.get("watermark") or ""))
        field(priv, "画面水印文字", "留空关闭。填写后远程画面角落会显示水印，便于追溯泄露来源；水印会轻微遮挡画面。", T.make_entry(priv, wm_var, width=30))

        perm = tabs["permissions"]
        section(perm, "允许控制端使用的功能", "关闭某项后，控制端将无法使用对应功能；已连接的控制端会立即受到限制。")
        perm_vars = {}
        perm_info = {
            "input": ("鼠标键盘控制", "允许控制端移动鼠标、点击和打字。关闭后所有连接强制仅观看，远程无法操作本机。"),
            "clipboard": ("剪贴板同步", "允许双向同步文字和图片剪贴板。关闭后远程不能读取或写入本机剪贴板，复制粘贴不方便。"),
            "files": ("文件上传与下载", "允许控制端上传文件到本机或下载本机文件。关闭后无法传输文件，更安全。"),
            "audio": ("远程音频", "允许控制端接收本机声音。关闭后远程听不到声音，节省带宽。"),
            "mic": ("远程麦克风", "允许控制端把本机麦克风声音传到被控端。关闭后远程无法说话，保护现场隐私。"),
            "terminal": ("命令提示符", "允许控制端打开命令提示符并执行命令。关闭后无法远程执行命令，安全性更高。"),
            "power": ("电源操作", "允许控制端锁定、重启、关机、睡眠或注销本机。关闭后无法远程电源操作，避免误关机。"),
            "recording": ("会话录制", "允许控制端录制远程画面。关闭后控制端不能录制，减少隐私泄露。"),
            "annotation": ("屏幕批注", "允许控制端在画面上画线批注。关闭后无法批注，不影响正常控制。"),
            "chat": ("聊天", "允许控制端与被控端互相发送聊天消息。关闭后无法聊天，减少打扰。"),
            "wol": ("网络唤醒", "允许控制端发送网络唤醒包。关闭后无法远程开机，更安全。"),
        }
        current_perms = normalize_permissions(self.cfg.get("permissions"))
        for key in DEFAULT_PERMISSIONS:
            title, desc = perm_info.get(key, (key, ""))
            perm_vars[key] = toggle(perm, title, desc, current_perms.get(key, True))

        files = tabs["files"]
        section(files, "文件与设备", "控制文件下载范围和设备显示名称；设置越严格越安全。")
        roots_var = tk.StringVar(value=";".join(str(x) for x in (self.cfg.get("file_roots") or [])))
        field(files, "允许下载的目录", "用分号分隔多个目录，留空表示只允许用户主目录。限制控制端能下载的范围，目录越少越安全；填写错误会导致无法下载。", T.make_entry(files, roots_var, width=34))
        alias_var = tk.StringVar(value=str(self.cfg.get("device_alias") or ""))
        field(files, "自定义名称（控制端显示）", "留空时控制端显示本机电脑名称；填写后控制端优先显示这里的自定义名称，方便识别；只影响显示，不影响连接。", T.make_entry(files, alias_var, width=30))
        section(files, "网页控制端", "开启后可直接用浏览器控制本机，无需安装客户端；网页端只支持图片画面，性能和功能比电脑客户端少。")
        web_var = toggle(files, "启用浏览器网页控制端", "开启后局域网或公网 IPv6 地址可直接用浏览器打开网页控制端；网页端只支持图片画面，性能和功能比电脑客户端少。" if E.SUPPORTS_PUBLIC_IPV6 else "开启后局域网内可直接用浏览器打开网页控制端；网页端只支持图片画面，性能和功能比电脑客户端少。", self.cfg.get("web_client", False))
        web_port_var = tk.StringVar(value=str(self.cfg.get("web_port") or 8767))
        field(files, "网页控制端端口", "默认 8767。修改后需重新开启被控端，并在浏览器输入新端口；端口被占用时网页控制端无法启动。", T.make_entry(files, web_port_var, width=10))
        T.make_label(
            files,
            "本机同时监听局域网和公网 IPv6 地址；公网连接未开启 TLS 加密时数据不加密，建议开启 TLS 加密。"
            if E.SUPPORTS_PUBLIC_IPV6
            else "局域网版仅监听局域网地址，不开放公网连接；同一局域网内的设备可以直接连接。",
            size=9,
            fg=T.AMBER if E.SUPPORTS_PUBLIC_IPV6 else T.MUTED,
            bg=T.CARD,
            wraplength=640,
            justify="left",
        ).pack(anchor="w", padx=18, pady=(10, 0))
        info = tk.Label(
            files,
            text=f"审计日志：{logs_dir() / 'audit.jsonl'}\n录制目录：{recordings_dir()}",
            bg=T.CARD, fg=T.MUTED, font=T.font(9), justify="left", wraplength=640,
        )
        info.pack(anchor="w", padx=18, pady=(10, 4))
        btns = tk.Frame(files, bg=T.CARD)
        btns.pack(fill="x", padx=18, pady=(6, 14))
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
            alias = alias_var.get().strip()
            self.custom_name_var.set(alias)
            display_name = self._effective_host_name()
            self._self_filter = (display_name, int(self.cfg.get("port", DEFAULT_PORT)))
            server = self.server
            if server is not None:
                server.set_host_name(display_name)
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
            self._update_addr_label()
            self._set_host_note("设置已保存。" + (" TLS 加密修改需重启被控端后生效。" if bool(tls_var.get()) != old_tls else ""), T.GREEN)
            win.destroy()
        T.make_button(footer, "取消", win.destroy, kind="ghost").pack(side="right")
        T.make_button(footer, "保存设置", save, kind="primary").pack(side="right", padx=(0, 8))

    def _open_client_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("控制端 · 连接设置")
        win.configure(bg=T.BG)
        win.geometry("760x800")
        win.minsize(680, 640)
        outer = tk.Frame(win, bg=T.CARD)
        outer.pack(fill="both", expand=True, padx=14, pady=14)
        scroll = T.ScrollableFrame(outer, bg=T.CARD)
        scroll.pack(fill="both", expand=True)
        body = scroll.body

        def section(title, desc=""):
            box = tk.Frame(body, bg=T.CARD)
            box.pack(fill="x", padx=18, pady=(14, 0))
            T.make_label(box, title, size=11, weight="bold").pack(anchor="w")
            if desc:
                T.make_label(box, desc, size=9, fg=T.MUTED, wraplength=640, justify="left").pack(anchor="w", pady=(2, 0))
            return box

        def toggle(title, desc, value):
            var = tk.BooleanVar(value=bool(value))
            row = tk.Frame(body, bg=T.CARD)
            row.pack(fill="x", padx=18, pady=(10, 0))
            left = tk.Frame(row, bg=T.CARD)
            left.pack(side="left", fill="x", expand=True)
            T.make_label(left, title, size=10, weight="bold").pack(anchor="w")
            T.make_label(left, desc, size=9, fg=T.MUTED, wraplength=480, justify="left").pack(anchor="w", pady=(2, 0))
            T.ToggleSwitch(row, var, bg=T.CARD).pack(side="right", anchor="n", padx=(10, 0), pady=(2, 0))
            return var

        def field(title, desc, widget):
            row = tk.Frame(body, bg=T.CARD)
            row.pack(fill="x", padx=18, pady=(10, 0))
            T.make_label(row, title, size=10, weight="bold").pack(anchor="w")
            widget.pack(fill="x", pady=(4, 0), ipady=4)
            T.make_label(row, desc, size=9, fg=T.MUTED, wraplength=640, justify="left").pack(anchor="w", pady=(3, 0))
            return widget

        tls_advice = "使用公网 IPv6 地址时强烈建议开启 TLS 加密" if E.SUPPORTS_PUBLIC_IPV6 else "局域网内使用时可选开启 TLS 加密"
        section("安全与加密", f"被控端开启对应验证时填写；{tls_advice}。")
        pw_var = tk.StringVar(value=str(self.cfg.get("password") or ""))
        field("访问密码", "被控端设置了访问密码时填写；留空表示被控端无需密码。密码错误会被拒绝连接。", T.make_entry(body, pw_var, width=30, show="*"))
        totp_var = tk.StringVar(value=str(self.cfg.get("totp_code") or ""))
        field("动态口令", "被控端开启动态口令时填写 6 位验证码；留空表示未开启。验证码 30 秒内有效，输错会被拒绝。", T.make_entry(body, totp_var, width=18))
        tls_var = toggle("启用 TLS 加密", f"开启后连接全程加密，{tls_advice}；被控端也必须开启 TLS 加密，否则连接失败。加密后速度略降，但更安全。", self.cfg.get("tls", False))
        fp_var = tk.StringVar(value=str(self.cfg.get("fingerprint") or ""))
        field("证书指纹", "留空表示不校验被控端证书；填写被控端显示的指纹可防止中间人攻击。指纹不匹配会拒绝连接。", T.make_entry(body, fp_var, width=34))

        section("画面与流畅度", "参数越高画面越清晰，但越吃网络和性能；网络差时优先降低分辨率和画质。")
        codec_var = tk.StringVar(value=CODEC_LABELS[normalize_codec(self.cfg.get("codec"), "h264")])
        codec_labels = [CODEC_LABELS[c] for c in CODECS]
        codec_rev = {label: key for key, label in CODEC_LABELS.items()}
        field("视频编码", "标准视频编码兼容性最好、最流畅；高效视频编码更省带宽、画质更好；新一代视频编码压缩率最高但更吃性能；图片编码兼容性兜底，画面较糊但最省资源。", T.make_option(body, codec_var, codec_labels, width=34))
        quality_var = tk.StringVar(value=QUALITY_LABELS[normalize_quality(self.cfg.get("quality"), "high")])
        quality_labels = [QUALITY_LABELS[q] for q in QUALITY_PRESETS]
        quality_rev = {label: key for key, label in QUALITY_LABELS.items()}
        field("画质预设", "流畅省流量但画面较糊；均衡兼顾清晰与流畅；清晰细节更好、推荐；超清最清晰但流量最大、对网络要求最高；自定义可自己调整精细度、码率、分辨率、编码和色彩。", T.make_option(body, quality_var, quality_labels, width=34))
        custom_crf_var = tk.StringVar(value=str(self.cfg.get("custom_crf") or 20))
        field("自定义画质精细度（12–40）", "仅在画质预设选择“自定义”时生效；数值越小画面越清晰、码率越高，数值越大越省流量但画面越糊。推荐 18–24。", T.make_entry(body, custom_crf_var, width=12))
        resolution_var = tk.StringVar(value=RESOLUTION_LABELS[normalize_resolution(self.cfg.get("resolution"), "native")])
        resolution_labels = [RESOLUTION_LABELS[r] for r in RESOLUTION_PRESETS]
        resolution_rev = {label: key for key, label in RESOLUTION_LABELS.items()}
        field("分辨率", "原始分辨率跟随被控电脑；分辨率越高画面越清晰但越吃带宽和性能；网络差时选 720p 或 540p 更流畅。", T.make_option(body, resolution_var, resolution_labels, width=34))
        color_var = tk.StringVar(value=COLOR_LABELS[normalize_color_mode(self.cfg.get("color_mode"), "444")])
        color_labels = [COLOR_LABELS[c] for c in ("420", "444")]
        color_rev = {label: key for key, label in COLOR_LABELS.items()}
        field("色彩模式", "标准色彩 4:2:0 省带宽、颜色稍淡；全色彩 4:4:4 颜色更鲜艳、文字边缘更清晰，但带宽更高。", T.make_option(body, color_var, color_labels, width=34))
        hw_var = toggle("启用硬件编码", "开启后优先使用显卡硬件编码，画面更流畅、处理器占用更低；显卡不支持时自动回退软件编码。关闭后使用处理器编码，兼容性更好但更吃处理器。", self.cfg.get("hardware", True))
        bitrate_var = tk.StringVar(value=str(self.cfg.get("bitrate_kbps") or 0))
        field("码率上限（千比特/秒）", "0 表示自动。填写后限制每秒传输的数据量；数值越小越省流量但画面越糊，数值越大越清晰但更吃网络。", T.make_entry(body, bitrate_var, width=12))
        monitor_var = tk.StringVar(value=str(self.cfg.get("monitor") or 0))
        field("显示器编号", "从 0 开始，0 表示第一台显示器。多显示器时可切换；编号超出范围会自动回到第一台。", T.make_entry(body, monitor_var, width=8))

        section("音频与输入", "音频和麦克风会占用额外带宽；高延迟屏蔽可防止网络卡顿时误操作。")
        audio_var = toggle("连接后接收远端音频", "开启后连接时自动接收被控端声音，更沉浸；会占用少量带宽，安静环境可关闭。", self.cfg.get("audio", False))
        mic_var = toggle("连接后发送本机麦克风", "开启后连接时自动把本机麦克风声音送到被控端；仅控制模式可用，会占用带宽并涉及隐私。", self.cfg.get("mic", False))
        latency_var = tk.StringVar(value=str(self.cfg.get("high_latency_input_block_ms") or 0))
        field("高延迟屏蔽输入阈值（毫秒）", "0 表示关闭。填写毫秒数后，网络延迟超过该值时暂时屏蔽鼠标键盘输入，防止误操作；延迟恢复后自动解除。", T.make_entry(body, latency_var, width=12))

        section("快捷键", "默认关闭，避免误触；开启后可自定义。全屏不使用快捷键，请用“全屏/退出全屏”按钮。")
        shortcuts_var = toggle("启用控制端快捷键", "默认关闭。开启后下面自定义的快捷键才会生效；关闭时所有按键都发送给远端。", self.cfg.get("viewer_shortcuts_enabled", False))
        shortcut_menu_var = tk.StringVar(value=str(self.cfg.get("viewer_shortcut_menu") or "F10"))
        field("打开菜单快捷键", "例如 F10 或 Ctrl+M；仅在启用快捷键后生效。", T.make_entry(body, shortcut_menu_var, width=18))
        shortcut_disconnect_var = tk.StringVar(value=str(self.cfg.get("viewer_shortcut_disconnect") or "Ctrl+Shift+Q"))
        field("断开连接快捷键", "例如 Ctrl+Shift+Q；仅在启用快捷键后生效。", T.make_entry(body, shortcut_disconnect_var, width=18))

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
                "codec": normalize_codec(codec_rev.get(codec_var.get(), "h264"), "h264"),
                "quality": normalize_quality(quality_rev.get(quality_var.get(), "high"), "high"),
                "resolution": normalize_resolution(resolution_rev.get(resolution_var.get(), "native"), "native"),
                "color_mode": normalize_color_mode(color_rev.get(color_var.get(), "444"), "444"),
                "color_mode_explicit": True,
                "hardware": bool(hw_var.get()),
                "bitrate_kbps": as_int(bitrate_var.get()),
                "custom_crf": max(12, min(40, as_int(custom_crf_var.get(), 20) or 20)),
                "monitor": as_int(monitor_var.get()),
                "audio": bool(audio_var.get()),
                "mic": bool(mic_var.get()),
                "high_latency_input_block_ms": as_int(latency_var.get()),
                "viewer_shortcuts_enabled": bool(shortcuts_var.get()),
                "viewer_shortcut_menu": shortcut_menu_var.get().strip() or "F10",
                "viewer_shortcut_disconnect": shortcut_disconnect_var.get().strip() or "Ctrl+Shift+Q",
            })
            save_config(self.cfg)
            self._set_connect_status("连接设置已保存，下次连接生效。", T.GREEN)
            win.destroy()
        T.make_button(footer, "取消", win.destroy, kind="ghost").pack(side="right")
        T.make_button(footer, "保存设置", save, kind="primary").pack(side="right", padx=(0, 8))

    def _show_qr_dialog(self) -> None:
        ips = get_local_ips()
        ipv6s = [ip for ip in get_local_ipv6() if self._is_public_ipv6(ip)] if E.SUPPORTS_PUBLIC_IPV6 else []
        host = ips[0] if ips else (ipv6s[0] if ipv6s else "127.0.0.1")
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
            T.make_label(win, "二维码生成失败，请检查二维码组件是否安装。", size=10, fg=T.RED, bg=T.BG).pack(padx=16, pady=16)
            return
        try:
            image = Image.open(result).convert("RGB")
            photo = ImageTk.PhotoImage(image)
            win._photo = photo
            tk.Label(win, image=photo, bg=T.BG).pack(padx=16, pady=(16, 8))
        except Exception as exc:
            T.make_label(win, f"无法显示二维码：{exc}", size=9, fg=T.RED, bg=T.BG).pack(padx=16, pady=16)
        T.make_label(win, uri, size=9, fg=T.TEXT, bg=T.BG, wraplength=320, justify="center").pack(padx=16, pady=(0, 8))
        if ipv6s:
            T.make_label(win, "公网 IPv6 地址：" + format_host_port(ipv6s[0], port), size=8, fg=T.BLUE, bg=T.BG, wraplength=320, justify="center").pack(padx=16, pady=(0, 4))
        T.make_label(
            win,
            "二维码包含访问密码，请勿公开分享；使用公网 IPv6 地址时建议开启 TLS 加密。"
            if E.SUPPORTS_PUBLIC_IPV6
            else "二维码包含访问密码，请勿公开分享；局域网版仅限同一局域网内使用。",
            size=8,
            fg=T.MUTED,
            bg=T.BG,
            wraplength=320,
            justify="center",
        ).pack(padx=16, pady=(0, 12))

    def _open_releases(self) -> None:
        try:
            webbrowser.open("https://github.com/dreamrooe/landesk/releases")
        except Exception:
            pass

    # ------------------------------------------------------------------ update
    def _build_update_section(self, parent: tk.Frame) -> None:
        card = tk.Frame(parent, bg="#FFFFFF")
        card.pack(fill="x", padx=18, pady=(4, 14))
        tk.Frame(card, bg="#F0F2F5", height=1).pack(fill="x")
        inner = tk.Frame(card, bg="#FFFFFF")
        inner.pack(fill="x", pady=10)
        head = tk.Frame(inner, bg="#FFFFFF")
        head.pack(fill="x")
        left = tk.Frame(head, bg="#FFFFFF")
        left.pack(side="left", fill="x", expand=True)
        T.make_label(left, "在线更新", size=10, weight="bold", fg="#1C1C1E", bg="#FFFFFF").pack(anchor="w")
        T.make_label(left, "通过 GitHub Releases 官方更新源检查 Windows 版本；每天最多自动检查一次，手动检查不受限。", size=8, fg="#7C8494", bg="#FFFFFF", wraplength=500, justify="left").pack(anchor="w", pady=(3, 0))
        self.update_check_btn = T.make_button(head, "检查更新", lambda: self._check_for_updates(manual=True), kind="primary", small=True)
        self.update_check_btn.pack(side="right", anchor="center")
        self.update_current_label = T.make_label(inner, f"当前版本：v{VERSION}（{E.EDITION_LABEL}）", size=9, fg="#4B5563", bg="#FFFFFF")
        self.update_current_label.pack(anchor="w", pady=(8, 0))
        self.update_latest_label = T.make_label(inner, "最新版本：尚未检查", size=9, fg="#4B5563", bg="#FFFFFF")
        self.update_latest_label.pack(anchor="w", pady=(2, 0))
        self.update_status_label = T.make_label(inner, "当前已是最新版本或尚未检查。", size=8, fg="#7C8494", bg="#FFFFFF")
        self.update_status_label.pack(anchor="w", pady=(2, 0))
        auto_var = tk.BooleanVar(value=bool(self.cfg.get("update_auto_check", True)))
        self._uu_toggle_row(card, "自动检查更新", "启动后静默检查（每天最多一次）；发现新版本才弹窗提示。", auto_var, command=self._uu_set_cfg_bool("update_auto_check", auto_var))
        self.update_auto_var = auto_var

    def _auto_check_updates(self) -> None:
        if getattr(self, "_uu_demo", False):
            return
        if os.environ.get("LANDESK_TEST_MODE") == "1":
            return
        if not bool(self.cfg.get("update_auto_check", True)):
            return
        self._check_for_updates(manual=False)

    def _check_for_updates(self, manual: bool = True) -> None:
        if self._update_checking:
            if manual:
                self._set_update_status("正在检查更新，请稍候…")
            return
        self._update_checking = True
        try:
            if hasattr(self, "update_check_btn"):
                self.update_check_btn.configure(state="disabled")
        except Exception:
            pass
        self._set_update_status("正在检查更新…" if manual else "正在静默检查更新…")
        def worker():
            info = None
            error = None
            try:
                info = Updater(E.EDITION).check(manual=manual)
            except Exception as exc:
                error = exc
            try:
                self.root.after(0, lambda: self._update_check_finished(info, error, manual))
            except tk.TclError:
                pass
        threading.Thread(target=worker, name="LanDeskUpdateCheck", daemon=True).start()

    def _set_update_status(self, text: str) -> None:
        try:
            if hasattr(self, "update_status_label"):
                self.update_status_label.configure(text=text)
        except Exception:
            pass

    def _update_check_finished(self, info, error, manual: bool) -> None:
        self._update_checking = False
        try:
            if hasattr(self, "update_check_btn"):
                self.update_check_btn.configure(state="normal")
        except Exception:
            pass
        if error is not None:
            message = str(error) or "无法连接更新服务"
            self._set_update_status(f"检查失败：{message}")
            if manual:
                if messagebox.askyesno("检查更新失败", f"{message}\n\n是否打开发布页手动查看？", parent=self.root):
                    try:
                        webbrowser.open(RELEASES_PAGE)
                    except Exception:
                        pass
            return
        if info is None:
            try:
                if hasattr(self, "update_latest_label"):
                    self.update_latest_label.configure(text=f"最新版本：v{VERSION}（已是最新版本）")
            except Exception:
                pass
            self._set_update_status("已是最新版本。")
            if manual:
                messagebox.showinfo("检查更新", "已是最新版本。", parent=self.root)
            return
        self._update_info = info
        try:
            if hasattr(self, "update_latest_label"):
                self.update_latest_label.configure(text=f"最新版本：v{info.version}")
        except Exception:
            pass
        self._set_update_status(f"发现新版本 v{info.version}。")
        self._show_update_dialog(info)

    def _show_update_dialog(self, info) -> None:
        win = tk.Toplevel(self.root)
        win.title("发现新版本")
        win.configure(bg="#F5F6F8")
        self.center_window(win, 620, 430)
        win.transient(self.root)
        win.grab_set()
        body = tk.Frame(win, bg="#FFFFFF")
        body.pack(fill="both", expand=True, padx=16, pady=16)
        T.make_label(body, f"发现新版本 v{info.version}", size=14, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w")
        T.make_label(body, f"当前版本 v{VERSION}  →  最新版本 v{info.version}", size=9, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", pady=(4, 10))
        notes_box = tk.Text(body, height=10, wrap="word", bg="#F7F8FA", fg="#374151", relief="flat", bd=0, font=T.font(9), padx=10, pady=8)
        notes_box.pack(fill="both", expand=True)
        notes_box.insert("1.0", str(info.notes or "暂无更新说明").strip())
        notes_box.configure(state="disabled")
        row = tk.Frame(body, bg="#FFFFFF")
        row.pack(fill="x", pady=(12, 0))
        def open_page():
            url = str(getattr(info, "html_url", "") or RELEASES_PAGE)
            if not url.startswith("https://github.com/dreamrooe/landesk/"):
                url = RELEASES_PAGE
            try:
                webbrowser.open(url)
            except Exception:
                pass
        def start_download():
            try:
                win.grab_release()
                win.destroy()
            except tk.TclError:
                pass
            self._download_and_install(info)
        T.make_button(row, "下载并更新", start_download, kind="primary", small=True).pack(side="left")
        T.make_button(row, "稍后", lambda: (win.grab_release(), win.destroy()), kind="secondary", small=True).pack(side="left", padx=(8, 0))
        T.make_button(row, "打开发布页", open_page, kind="ghost", small=True).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", lambda: (win.grab_release(), win.destroy()))

    def _download_and_install(self, info) -> None:
        if self._update_download_in_progress:
            return
        self._update_download_in_progress = True
        cancel_event = threading.Event()
        self._update_cancel_event = cancel_event
        win = tk.Toplevel(self.root)
        win.title("正在下载更新")
        win.configure(bg="#F5F6F8")
        self.center_window(win, 520, 280)
        win.transient(self.root)
        win.grab_set()
        self._update_dialog = win
        body = tk.Frame(win, bg="#FFFFFF")
        body.pack(fill="both", expand=True, padx=16, pady=16)
        T.make_label(body, f"正在下载 v{info.version}", size=13, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w")
        T.make_label(body, f"更新文件：{WINDOWS_ASSET}", size=9, fg="#7C8494", bg="#FFFFFF").pack(anchor="w", pady=(4, 14))
        self._update_progress_var = tk.DoubleVar(value=0.0)
        self._update_progressbar = ttk.Progressbar(body, variable=self._update_progress_var, maximum=100.0)
        self._update_progressbar.pack(fill="x")
        self._update_percent_label = T.make_label(body, "0% · 准备下载…", size=9, fg="#4B5563", bg="#FFFFFF")
        self._update_percent_label.pack(anchor="w", pady=(8, 0))
        self._update_download_status = T.make_label(body, "下载过程中可以取消，不会影响当前正在使用。", size=8, fg="#7C8494", bg="#FFFFFF")
        self._update_download_status.pack(anchor="w", pady=(4, 12))
        row = tk.Frame(body, bg="#FFFFFF")
        row.pack(fill="x")
        def cancel():
            cancel_event.set()
            try:
                self._update_download_status.configure(text="正在取消下载…")
            except tk.TclError:
                pass
            if hasattr(self, "_update_cancel_btn"):
                self._update_cancel_btn.configure(state="disabled")
        self._update_cancel_btn = T.make_button(row, "取消下载", cancel, kind="secondary", small=True)
        self._update_cancel_btn.pack(side="right")
        win.protocol("WM_DELETE_WINDOW", cancel)

        def progress(downloaded, total):
            try:
                self.root.after(0, lambda d=downloaded, t=total: self._update_download_progress(d, t))
            except tk.TclError:
                pass

        def worker():
            path = None
            error = None
            try:
                path = Updater(E.EDITION).download(info, WINDOWS_ASSET, progress=progress, cancel_event=cancel_event)
            except Exception as exc:
                error = exc
            try:
                self.root.after(0, lambda: self._update_download_finished(info, path, error))
            except tk.TclError:
                pass
        threading.Thread(target=worker, name="LanDeskUpdateDownload", daemon=True).start()

    def _update_download_progress(self, downloaded: int, total: int) -> None:
        if not getattr(self, "_update_download_in_progress", False):
            return
        try:
            if total > 0:
                percent = min(100.0, downloaded * 100.0 / total)
                self._update_progress_var.set(percent)
                self._update_percent_label.configure(text=f"{percent:.0f}% · {downloaded / 1048576:.1f} / {total / 1048576:.1f} MB")
            else:
                self._update_percent_label.configure(text=f"已下载 {downloaded / 1048576:.1f} MB")
        except tk.TclError:
            pass

    def _update_download_finished(self, info, path, error) -> None:
        self._update_download_in_progress = False
        dialog = getattr(self, "_update_dialog", None)
        if dialog is not None:
            try:
                dialog.grab_release()
                dialog.destroy()
            except tk.TclError:
                pass
            self._update_dialog = None
        if error is not None:
            if isinstance(error, UpdateCancelled):
                self._set_update_status("已取消下载。")
                return
            message = str(error) or "下载失败"
            self._set_update_status(f"下载失败：{message}")
            if messagebox.askyesno("下载更新失败", f"{message}\n\n是否打开发布页手动下载？", parent=self.root):
                try:
                    webbrowser.open(getattr(info, "html_url", "") or RELEASES_PAGE)
                except Exception:
                    pass
            return
        self._set_update_status(f"v{info.version} 下载完成，准备安装。")
        self._install_update_file(info, path)

    def _install_update_file(self, info, path) -> None:
        path = Path(path)
        if not getattr(sys, "frozen", False):
            messagebox.showinfo("更新已下载", f"新版本已下载到：\n{path}\n\n当前为源码运行模式，未执行自动替换，请手动使用新版本。", parent=self.root)
            try:
                os.startfile(str(path.parent))
            except Exception:
                pass
            return
        target = Path(sys.executable).resolve()
        if not target_directory_writable(target):
            messagebox.showwarning("无法自动更新", "当前程序目录没有写入权限，无法自动替换正在运行的程序。\n已打开发布包所在目录，请手动复制覆盖。", parent=self.root)
            try:
                os.startfile(str(path.parent))
            except Exception:
                pass
            return
        if spawn_apply_update(path, target, os.getpid(), autostart=self._startup_from_autostart):
            self._exit_app()
        else:
            messagebox.showerror("无法启动更新程序", "无法启动更新替换进程，请前往发布页手动下载。", parent=self.root)

    # -------------------------------------------------------------------- close
    def _tray_tooltip(self) -> str:
        state = "被控中" if self.host_running else "被控未开启"
        return f"蓝桌 LanDesk · {state}"

    def _init_tray(self) -> None:
        if sys.platform != "win32":
            return
        try:
            tray = TrayIcon(
                tooltip=self._tray_tooltip(),
                icon_path=self.icon_path,
                host_running=self.host_running,
            )
            if tray.start():
                self._tray = tray
                self._poll_tray()
        except Exception:
            self._tray = None

    def _sync_tray(self) -> None:
        tray = getattr(self, "_tray", None)
        if tray is None:
            return
        try:
            tray.update_state(self.host_running, tooltip=self._tray_tooltip())
        except Exception:
            pass

    def _poll_tray(self) -> None:
        tray = getattr(self, "_tray", None)
        if tray is None:
            return
        try:
            while True:
                action = tray.queue.get_nowait()
                if action == "show":
                    self._show_from_tray()
                elif action == "toggle_host":
                    self._on_host_toggle()
                elif action == "disconnect_all":
                    self._tray_disconnect_all()
                elif action == "exit":
                    self._exit_app()
                    return
        except queue.Empty:
            pass
        if not self._closing:
            try:
                self._tray_after_id = self.root.after(120, self._poll_tray)
            except tk.TclError:
                pass

    def _show_from_tray(self) -> None:
        self._in_tray = False
        try:
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    def _hide_to_tray(self, silent: bool = False) -> None:
        tray = getattr(self, "_tray", None)
        if tray is None:
            self._init_tray()
            tray = getattr(self, "_tray", None)
        if tray is None:
            try:
                self.root.iconify()
            except tk.TclError:
                pass
            return
        self._in_tray = True
        try:
            self.root.withdraw()
        except tk.TclError:
            pass
        if not silent:
            try:
                self.root.bell()
            except tk.TclError:
                pass

    def _tray_disconnect_all(self) -> None:
        for pending in list(self._pending_clients):
            try:
                pending.disconnect()
            except Exception:
                pass
        self._pending_clients.clear()
        if self.server is not None:
            try:
                self.server.disconnect_all()
            except Exception:
                pass
        client = self.client
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
        viewer = self.viewer
        if viewer is not None:
            try:
                viewer.close()
            except Exception:
                pass

    def _ask_close_action(self) -> tuple[str, bool]:
        result = {"choice": "cancel", "remember": False}
        win = tk.Toplevel(self.root)
        win.title("关闭蓝桌 LanDesk")
        win.configure(bg="#F5F6F8")
        try:
            self.center_window(win, 430, 270)
        except Exception:
            pass
        win.transient(self.root)
        win.grab_set()
        body = tk.Frame(win, bg="#FFFFFF")
        body.pack(fill="both", expand=True, padx=16, pady=16)
        T.make_label(body, "关闭主窗口后要做什么？", size=13, weight="bold", fg="#111827", bg="#FFFFFF").pack(anchor="w")
        T.make_label(body, "最小化到托盘后蓝桌继续驻留，被控服务不会被中断；直接退出会断开所有连接并停止被控。", size=9, fg="#7C8494", bg="#FFFFFF", wraplength=380, justify="left").pack(anchor="w", pady=(6, 12))
        remember = tk.BooleanVar(value=False)
        tk.Checkbutton(body, text="记住我的选择（可在 设置 → 常规 中修改）", variable=remember, bg="#FFFFFF", activebackground="#FFFFFF", fg="#4B5563", font=T.font(9), highlightthickness=0, bd=0).pack(anchor="w", pady=(0, 12))
        def choose(choice: str) -> None:
            result["choice"] = choice
            result["remember"] = bool(remember.get())
            try:
                win.grab_release()
                win.destroy()
            except tk.TclError:
                pass
        row = tk.Frame(body, bg="#FFFFFF")
        row.pack(fill="x")
        T.make_button(row, "最小化到托盘", lambda: choose("tray"), kind="secondary", small=True).pack(side="left")
        T.make_button(row, "直接退出", lambda: choose("exit"), kind="danger", small=True).pack(side="left", padx=(8, 0))
        T.make_button(row, "取消", lambda: choose("cancel"), kind="ghost", small=True).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
        try:
            self.root.wait_window(win)
        except tk.TclError:
            pass
        return result["choice"], result["remember"]

    def _apply_close_action(self, action: str) -> None:
        action = action if action in ("tray", "exit") else "ask"
        self.cfg["close_action"] = action
        save_config(self.cfg)

    def _run_autostart_startup(self) -> None:
        if bool(self.cfg.get("autostart_open_host")) and not self.host_running:
            try:
                self._start_host()
            except Exception:
                pass
        self._hide_to_tray(silent=True)

    def _on_close(self) -> None:
        if self._closing:
            return
        action = str(self.cfg.get("close_action") or "ask")
        if action == "tray":
            self._hide_to_tray()
            return
        if action == "exit":
            self._exit_app()
            return
        choice, remember = self._ask_close_action()
        if choice == "cancel":
            return
        if remember:
            self._apply_close_action(choice)
        if choice == "tray":
            self._hide_to_tray()
        elif choice == "exit":
            self._exit_app()

    def _exit_app(self) -> None:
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
        for pending in list(self._pending_clients):
            try:
                pending.disconnect()
            except Exception:
                pass
        self._pending_clients.clear()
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
        tray = getattr(self, "_tray", None)
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass
            self._tray = None
        try:
            if getattr(self, "_tray_after_id", None):
                self.root.after_cancel(self._tray_after_id)
                self._tray_after_id = None
        except Exception:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass
