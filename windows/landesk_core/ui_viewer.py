"""Viewer window for a connected Windows controller session."""

from __future__ import annotations

import collections
import io
import os
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, simpledialog
from typing import Optional

from PIL import Image, ImageTk

from . import edition as E
from . import ui_theme as T
from .config import recordings_dir, save_config
from .gamepad_input_win import XInputReader
from .protocol import (
    CODEC_LABELS,
    COLOR_LABELS,
    DEFAULT_FPS,
    FPS_OPTIONS,
    QUALITY_LABELS,
    QUALITY_PRESETS,
    RESOLUTION_LABELS,
    RESOLUTION_PRESETS,
    clamp01,
    normalize_codec,
    normalize_color_mode,
    normalize_fps,
    normalize_mode,
    normalize_quality,
    normalize_resolution,
    tk_keysym_to_key,
    VERSION,
)
from .render_geometry import SCALE_NEAREST, SCALE_NONE, compute_render_geometry
from .security import SessionRecorder
from .snap_layout import (
    ALL_ZONES,
    SNAP_EDGE_PX,
    ZONE_MAXIMIZE,
    is_maximized_zone,
    restore_drag_rect,
    snap_zone_at,
    zone_rect,
)
from .snap_ui import SnapPreview
from .winapi import (
    LowLevelKeyboardHook,
    NativeVideoSurface,
    ensure_taskbar_window,
    get_clipboard_image,
    get_clipboard_text,
    get_monitor_work_rect_at,
    get_toplevel_hwnd,
    is_key_down,
    minimize_window_native,
    make_canvas_transparent,
    move_window_native,
    raise_window_topmost,
    set_clipboard_image,
    set_clipboard_text,
    set_timer_resolution,
    set_window_corner_preference,
    set_window_topmost,
)

try:
    from tkinterdnd2 import DND_FILES
except Exception:
    DND_FILES = None

_MODIFIER_KEYS = {"lshift", "rshift", "lctrl", "rctrl", "lalt", "ralt", "lwin", "rwin", "caps", "numlock", "scrolllock"}

_VK_LMENU = 0xA4
_VK_RMENU = 0xA5
_VK_MENU = 0x12
_VK_LWIN = 0x5B
_VK_RWIN = 0x5C
_VK_TAB = 0x09
_VK_ESCAPE = 0x1B
_VK_CONTROL = 0x11
_VK_SHIFT = 0x10
_VK_SNAPSHOT = 0x2C
_VK_APPS = 0x5D

_QUALITY_SHORT = {"low": "流畅", "medium": "均衡", "high": "清晰", "ultra": "超清", "original": "原画", "custom": "自定义"}
_QUALITY_SHORT_REV = {v: k for k, v in _QUALITY_SHORT.items()}
_RESOLUTION_SHORT = {"native": "原始", "4k": "超高清", "1440p": "2K", "1080p": "全高清", "720p": "高清", "540p": "标清"}
_RESOLUTION_SHORT_REV = {v: k for k, v in _RESOLUTION_SHORT.items()}
_CODEC_SHORT = {"jpeg": "图片", "h264": "标准", "hevc": "高效", "av1": "新一代"}


def _version_tuple(value: str) -> tuple:
    try:
        parts = str(value or "").strip().lower().lstrip("v").split("-")[0].split(".")
        return tuple(int(part) for part in parts[:3])
    except Exception:
        return (0, 0, 0)


def _diag_pct(values, ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return float(ordered[min(len(ordered) - 1, int(round((len(ordered) - 1) * ratio)))])
_CODEC_SHORT_REV = {v: k for k, v in _CODEC_SHORT.items()}
_COLOR_SHORT = {"420": "标准色彩", "444": "全色彩"}
_COLOR_SHORT_REV = {v: k for k, v in _COLOR_SHORT.items()}

TOP_BG = "#FFFFFF"
TOP_STRIP = "#F2F3F5"
TOP_ACTIVE = "#FFFFFF"
TOP_HOVER = "#F2F2F7"
TOP_TEXT = "#1C1C1E"
TOP_MUTED = "#8E8E93"
TOP_BORDER = "#E5E5EA"
TOP_GREEN = "#34C759"
TOP_BLUE = "#007AFF"

CC_BG = "#FFFFFF"
CC_HEAD = "#F7F8FA"
CC_HOVER = "#EAF3FF"
CC_HOVER_DANGER = "#FFF1F0"
CC_BORDER = "#E5E7EB"
CC_TEXT = "#1C1C1E"
CC_MUTED = "#8E8E93"
CC_DANGER = "#FF3B30"
CC_ACCENT = "#007AFF"
CC_POPUP_KEY = "#010203"
TOPBAR_H = 38
TAB_H = 38


class _RoundedPopup(tk.Toplevel):
    """Borderless popup with a real rounded, shadowed card background."""

    def __init__(self, parent, radius: int = 14, bg: str = CC_BG, border: str = CC_BORDER, shadow: int = 5):
        super().__init__(parent)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=CC_POPUP_KEY)
        try:
            self.attributes("-transparentcolor", CC_POPUP_KEY)
        except tk.TclError:
            pass
        self._radius = int(radius)
        self._bg = bg
        self._border = border
        self._shadow = int(shadow)
        self._shell = None
        self._visible = False
        self.canvas = tk.Canvas(self, bg=CC_POPUP_KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=bg)
        self._body_window = self.canvas.create_window(0, 0, anchor="nw", window=self.body)
        self.bind("<KeyPress>", self._forward_key_press)
        self.bind("<KeyRelease>", self._forward_key_release)

    def _forward_key_press(self, event):
        if self._shell is not None:
            return self._shell._dispatch_key_press(event)
        return None

    def _forward_key_release(self, event):
        if self._shell is not None:
            return self._shell._dispatch_key_release(event)
        return None

    def _round_rect(self, x1, y1, x2, y2, radius, **kwargs):
        r = max(0, min(radius, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        self.canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)

    def show_at(self, x: int, y: int, content_w: int = None, content_h: int = None) -> None:
        try:
            self.body.update_idletasks()
            cw = max(1, int(content_w or self.body.winfo_reqwidth()))
            ch = max(1, int(content_h or self.body.winfo_reqheight()))
            r = self._radius
            sh = self._shadow
            pw = cw + 2 * r
            ph = ch + 2 * r
            total_w = pw + 2 * sh
            total_h = ph + 2 * sh
            self.canvas.configure(width=total_w, height=total_h)
            self.canvas.delete("bg")
            for offset, color in ((sh, "#D9D9DE"), (max(1, sh - 2), "#E5E5EA")):
                self._round_rect(offset, offset + 2, offset + pw, offset + ph + 2, r, fill=color, outline="", tags="bg")
            self._round_rect(sh, sh, sh + pw, sh + ph, r, fill=self._bg, outline=self._border, tags="bg")
            self.canvas.tag_lower("bg")
            self.canvas.itemconfigure(self._body_window, width=cw, height=ch)
            self.canvas.coords(self._body_window, sh + r, sh + r)
            self.geometry(f"{total_w}x{total_h}+{int(x)}+{int(y)}")
            parent = self.master
            try:
                shell = self._shell
                if (parent is not None and bool(parent.attributes("-topmost"))) or (shell is not None and getattr(shell, "_fullscreen", False)):
                    self.attributes("-topmost", True)
            except tk.TclError:
                pass
            self.deiconify()
            self.lift()
            self._visible = True
        except tk.TclError:
            pass

    def hide(self) -> None:
        self._visible = False
        try:
            self.withdraw()
        except tk.TclError:
            pass

    def is_visible(self) -> bool:
        return self._visible


class _IosSwitch(tk.Canvas):
    """Small iOS-style toggle switch with a sliding round knob."""

    def __init__(self, parent, value: bool = False, command=None, bg: str = CC_BG, width: int = 42, height: int = 24, disabled: bool = False):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="arrow" if disabled else "hand2")
        self._value = bool(value)
        self._command = command
        self._disabled = bool(disabled)
        self._sw = int(width)
        self._sh = int(height)
        self._knob = 1.0 if self._value else 0.0
        self._target = self._knob
        self._anim_after = None
        self.bind("<Button-1>", self._on_click)
        self.bind("<Destroy>", self._on_destroy)
        self._draw()

    def _on_destroy(self, _event=None) -> None:
        if self._anim_after is not None:
            try:
                self.after_cancel(self._anim_after)
            except tk.TclError:
                pass
            self._anim_after = None

    def _on_click(self, _event=None):
        if self._disabled:
            return "break"
        self._value = not self._value
        self._target = 1.0 if self._value else 0.0
        self._animate()
        if self._command is not None:
            try:
                self._command()
            except Exception:
                pass
        return "break"

    def _animate(self) -> None:
        if self._anim_after is not None:
            try:
                self.after_cancel(self._anim_after)
            except tk.TclError:
                pass
            self._anim_after = None
        diff = self._target - self._knob
        if abs(diff) < 0.05:
            self._knob = self._target
            self._draw()
            return
        self._knob += diff * 0.35
        self._draw()
        try:
            self._anim_after = self.after(14, self._animate)
        except tk.TclError:
            self._anim_after = None

    def _draw(self) -> None:
        try:
            self.delete("all")
        except tk.TclError:
            return
        w, h = self._sw, self._sh
        pad = 2
        track_h = h - 2 * pad
        r = track_h / 2.0
        if self._disabled:
            track = "#A7E3B8" if self._value else "#E5E7EB"
        else:
            track = "#34C759" if self._value else "#D1D5DB"
        self.create_oval(pad, pad, pad + track_h, h - pad, fill=track, outline="")
        self.create_oval(w - pad - track_h, pad, w - pad, h - pad, fill=track, outline="")
        self.create_rectangle(pad + r, pad, w - pad - r, h - pad, fill=track, outline="")
        knob_d = track_h - 4
        left = pad + 2
        right = w - pad - 2 - knob_d
        kx = left + (right - left) * max(0.0, min(1.0, self._knob))
        ky = pad + 2
        self.create_oval(kx + 0.5, ky + 1.0, kx + knob_d + 0.5, ky + knob_d + 1.0, fill="#C7C7CC", outline="")
        self.create_oval(kx, ky, kx + knob_d, ky + knob_d, fill="#FFFFFF", outline="#E5E7EB")


def _format_size(size: int) -> str:
    value = float(max(0, size))
    for unit in ("字节", "千字节", "兆字节", "吉字节"):
        if value < 1024.0 or unit == "吉字节":
            if unit == "字节":
                return f"{int(value)} 字节"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} 吉字节"


class SessionPane:
    _timer_boosted = False

    def __init__(self, shell, client, info: dict):
        if not SessionPane._timer_boosted:
            SessionPane._timer_boosted = True
            set_timer_resolution(1)
        self.shell = shell
        self.app = shell.app
        self.client = client
        self.info = info
        self._connected_at = time.monotonic()
        self.mode = normalize_mode(info.get("mode"))
        self.requested_mode = normalize_mode(info.get("requested_mode"))
        self.reason = str(info.get("mode_reason") or "")
        self.host_name = str(info.get("host_name") or "远端电脑")
        self.fps = normalize_fps(info.get("fps"), DEFAULT_FPS)
        self.monitors = info.get("monitors") if isinstance(info.get("monitors"), list) else []
        self.monitor = int(info.get("monitor") or 0)
        self._virtual_available = bool(info.get("virtual_display_available"))
        self._virtual_active = bool(info.get("virtual_display_active"))
        self._virtual_enabled = bool(info.get("virtual_display_enabled"))
        self.codec = str(info.get("codec") or "h264")
        self.quality = normalize_quality(info.get("quality_preset") or info.get("quality"), "high")
        self.resolution = str(info.get("resolution") or "native")
        self.color_mode = str(info.get("color_mode") or getattr(self.app, "cfg", {}).get("color_mode") or "444")
        self.hardware = bool(info.get("hardware", True))
        self.bitrate_kbps = int(info.get("bitrate_kbps") or getattr(self.app, "cfg", {}).get("bitrate_kbps", 0) or 0)
        self.custom_crf = int(info.get("custom_crf") or getattr(self.app, "cfg", {}).get("custom_crf", 20) or 20)
        self.audio_enabled = bool(info.get("audio", False))
        self.mic_enabled = bool(info.get("mic", False))
        self.ipv6 = bool(info.get("ipv6", False))
        self.encrypted = bool(info.get("encrypted", False))
        self._latency_ms = 0.0
        self._input_blocked = False
        self._recorder = None
        self._recording_path = None
        self._annotating = False
        self._annotation_start = None
        self._annotation_points: list[list[float]] = []
        self._annotation_items: list[int] = []
        self._chat_window = None
        self._chat_text = None
        self._terminal_window = None
        self._terminal_output = None
        self._terminal_entry = None
        self._terminal_request_id = 0
        self._file_list_window = None
        self._file_list_box = None
        self._file_list_path = ""
        self._file_list_entries: list[dict] = []
        self._high_latency_threshold = int(getattr(self.app, "cfg", {}).get("high_latency_input_block_ms", 0) or 0)

        self._frame_queue: queue.Queue = queue.Queue(maxsize=2)
        self._event_queue: queue.Queue = queue.Queue()
        self._render_cond = threading.Condition()
        self._render_input = None
        self._render_ready = None
        self._render_stop = threading.Event()
        self._render_thread: Optional[threading.Thread] = None
        self._render_done = 0
        self._render_error = ""
        self._render_last_at = 0.0
        self._render_max_gap_ms = 0.0
        self._last_jpeg: Optional[bytes] = None
        self._decoded_payload = None
        self._decoded_image = None
        self._photo = None
        self._frame_item = None
        self._display_rect: Optional[tuple[int, int, int, int]] = None
        self._pressed_keys: dict[str, Optional[str]] = {}
        self._buttons_down: set[str] = set()
        self._last_norm: tuple[float, float] = (0.5, 0.5)
        self._last_move_sent: tuple[Optional[float], Optional[float]] = (None, None)
        self._pointer_inside = False
        self._last_move_time = 0.0
        self._cursor_visible = bool(info.get("cursor_visible", True))
        self._cursor_relative = bool(info.get("cursor_relative", False))
        self._relative_center: Optional[tuple[int, int]] = None
        self._recentering_pointer = False
        self._game_mode = bool(info.get("game_mode", False))
        self._gamepad_available = bool(info.get("gamepad_available", False))
        self._gamepad_backend = str(info.get("gamepad_backend") or "")
        self._gamepad_poll_after = None
        self._last_gamepad_state: Optional[tuple] = None
        self._xinput = XInputReader()
        self._net_fps = 0.0
        self._net_capture_fps = 0.0
        self._net_encoded_fps = 0.0
        self._net_capture_backend = str(info.get("capture_backend") or "")
        self._net_capture_ms = float(info.get("capture_ms") or 0.0)
        self._net_encode_ms = 0.0
        self._net_decode_ms = 0.0
        self._net_present_lat_ms = 0.0
        self._net_input_rtt_ms = 0.0
        self._net_e2e_ms = 0.0
        self._net_host_input_ms = 0.0
        self._net_decode_backend = ""
        self._render_cache = None
        self._net_capture_warning = ""
        self._net_capture_backend_warned = False
        self._net_kbps = 0.0
        self._net_dropped = 0
        self._net_target_fps = self.fps
        self._net_quality = self.quality
        self._net_unstable_count = 0
        self._net_encoder = str(info.get("encoder_name") or "")
        self._net_transport = str(info.get("transport") or "tcp")
        self._net_udp_rtt = 0.0
        self._net_udp_loss = 0.0
        self._net_quality_prompted = False
        self._net_panel_visible = False
        self._net_panel_after = None
        self._net_warning = ""
        self._closing = False
        self._closed = False
        self._fullscreen = False
        self._fs_controls_created = False
        self._fs_docked: Optional[str] = "right"
        self._fs_expanded = True
        self._fs_edge_pos: Optional[int] = None
        self._fs_hold_expanded = False
        self._fs_free_x = 0
        self._fs_free_y = 0
        self._fs_drag_offset: Optional[tuple[int, int]] = None
        self._fs_press_root: Optional[tuple[int, int]] = None
        self._fs_dragging = False
        self._fs_collapse_after = None
        self._fs_menu_open = False
        self._fs_keyboard_hook = None
        self._fs_allowed_hwnds: set[int] = set()
        self._fs_hook_down: set[str] = set()
        self._fs_hook_lock = threading.RLock()
        self._shortcuts_enabled = bool(getattr(self.app, "cfg", {}).get("viewer_shortcuts_enabled", False))
        self._shortcut_menu = str(getattr(self.app, "cfg", {}).get("viewer_shortcut_menu", "F10") or "F10")
        self._shortcut_disconnect = str(getattr(self.app, "cfg", {}).get("viewer_shortcut_disconnect", "Ctrl+Shift+Q") or "Ctrl+Shift+Q")
        self._poll_after = None
        self._toast_after = None
        self._resize_after = None
        self._clipboard_after = None
        self._placeholder_visible = False
        self._dnd_enabled = False
        self._last_frame_size = (1280, 720)
        self._host_version = str(info.get("version") or "")
        self._net_effective_fps = 0
        self._net_client_latency_ms = 0.0
        self._net_await_count = 0
        self._diag_present_times = collections.deque(maxlen=1200)
        self._diag_present_latencies = collections.deque(maxlen=1200)
        self._diag_poll_times = collections.deque(maxlen=1200)
        self._diag_after = None
        self._diag_last_logged = 0.0
        self._diag_last_frame_at = 0.0
        self._diag_prev_overflow = 0
        self._diag_prev_await = 0
        self._last_clipboard_image = None
        self._clipboard_tick = 0
        try:
            self._last_clipboard = get_clipboard_text()
        except Exception:
            self._last_clipboard = ""

        self.top = shell.win
        self.win = tk.Frame(shell.content, bg=T.BG)

        self._build_control_center()
        self.banner = tk.Label(self.win, text="", font=T.font(9, "bold"), anchor="w", padx=12, pady=6)
        self.canvas = tk.Canvas(self.win, bg="#000000", highlightthickness=0, bd=0, takefocus=1, cursor="arrow")
        self.canvas.pack(fill="both", expand=True)
        self.status = tk.Label(self.win, text="", font=T.font(9), fg=T.MUTED, bg=T.CARD, anchor="w", padx=12, pady=4, highlightbackground=T.BORDER, highlightthickness=1)
        self.status.pack(fill="x", side="bottom")
        self._create_fs_controls()
        self._build_net_panel()
        self._native_video = None
        try:
            canvas_hwnd = int(self.canvas.winfo_id())
            make_canvas_transparent(canvas_hwnd, 0)
            surface = NativeVideoSurface(int(self.win.winfo_id()), canvas_hwnd, 16, 16)
            if surface.hwnd:
                self._native_video = surface
        except Exception:
            self._native_video = None
        self._update_mode_ui()
        self._set_status(self._default_hint(), T.MUTED)
        self.win.after(250, lambda: self._show_net_panel(5000))

        self.win.bind("<Configure>", self._on_win_configure, add="+")
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<Enter>", self._on_canvas_enter)
        self.canvas.bind("<Leave>", self._on_canvas_leave)
        self.canvas.bind("<ButtonPress-1>", lambda e: self._on_mouse_down(e, "left"))
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._on_mouse_up(e, "left"))
        self.canvas.bind("<ButtonPress-2>", lambda e: self._on_mouse_down(e, "middle"))
        self.canvas.bind("<ButtonRelease-2>", lambda e: self._on_mouse_up(e, "middle"))
        self.canvas.bind("<ButtonPress-3>", lambda e: self._on_mouse_down(e, "right"))
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._on_mouse_up(e, "right"))
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<FocusOut>", lambda _e: self._release_inputs())
        self._setup_dnd()
        self._start_render_worker()
        self.win.after(80, self._focus_canvas)
        self.win.after(4, self._poll)
        self.win.after(500, self._poll_clipboard)
        self.win.after(1000, self._diag_tick)


    # ------------------------------------------------------------------- UI
    def _build_control_center(self) -> None:
        self.control_panel = _RoundedPopup(self.top, radius=14, shadow=5)
        self.control_panel._shell = self.shell
        self._control_open = False
        self._control_submenus: list[tuple[int, str, tk.Widget, tk.Widget]] = []
        self._control_rows: dict[str, tuple] = {}
        body = self.control_panel.body
        self._control_body = body

        head = tk.Frame(body, bg=CC_HEAD, height=40)
        head.pack(fill="x")
        head.pack_propagate(False)
        self.control_head = head
        self.host_label = tk.Label(head, text=self.host_name, font=T.font(11, "bold"), fg=CC_TEXT, bg=CC_HEAD)
        self.host_label.pack(side="left", padx=(14, 6))
        self.mode_badge = tk.Label(head, text="", font=T.font(8, "bold"), padx=6, pady=2)
        self.mode_badge.pack(side="left")
        self.control_close_btn = tk.Button(
            head, text="×", command=self._close_control_center,
            bg=CC_HEAD, fg=CC_MUTED, activebackground=CC_HOVER, activeforeground=CC_DANGER,
            relief="flat", bd=0, highlightthickness=0, font=T.font(11), cursor="hand2",
            padx=6, pady=0, takefocus=0,
        )
        self.control_close_btn.pack(side="right", padx=(0, 6))
        self.control_close_btn.bind("<Enter>", lambda _e: self.control_close_btn.configure(bg=CC_HOVER, fg=CC_DANGER))
        self.control_close_btn.bind("<Leave>", lambda _e: self.control_close_btn.configure(bg=CC_HEAD, fg=CC_MUTED))
        self.stats_label = tk.Label(head, text="已连接", font=T.font(8), fg=CC_MUTED, bg=CC_HEAD)
        self.stats_label.pack(side="right", padx=(0, 6))
        for widget in (head, self.host_label, self.mode_badge, self.stats_label):
            widget.bind("<ButtonPress-1>", self._on_control_press, add="+")
            widget.bind("<B1-Motion>", self._on_control_motion, add="+")
            widget.bind("<ButtonRelease-1>", self._on_control_release, add="+")
        self._control_drag_offset = None
        self._control_free_pos = None
        self.cursor_label = tk.Label(body, text="", font=T.font(8), fg=CC_MUTED, bg=CC_BG)

        self.fps_var = tk.StringVar(value=str(self.fps))
        self.fps_menu = tk.OptionMenu(self.control_panel, self.fps_var, *[str(v) for v in FPS_OPTIONS], command=self._on_fps_change)
        self.monitor_var = tk.StringVar(value=str(self.monitor + 1))
        monitor_values = [str(i + 1) for i in range(max(1, len(self.monitors)))]
        self.monitor_menu = tk.OptionMenu(self.control_panel, self.monitor_var, *monitor_values, command=self._on_monitor_change)
        self.quality_var = tk.StringVar(value=_QUALITY_SHORT.get(self.quality, _QUALITY_SHORT["high"]))
        self.quality_menu = tk.OptionMenu(self.control_panel, self.quality_var, *[_QUALITY_SHORT[q] for q in QUALITY_PRESETS], command=self._on_quality_change)
        self.audio_btn = T.make_button(self.control_panel, "音频", self._toggle_audio, kind="secondary", small=True, takefocus=0)
        self.mic_btn = T.make_button(self.control_panel, "麦克风", self._toggle_mic, kind="secondary", small=True, takefocus=0)
        self.game_btn = T.make_button(self.control_panel, "游戏模式", self._toggle_game_mode, kind="secondary", small=True, takefocus=0)
        self.fullscreen_btn = T.make_button(self.control_panel, "全屏", self._toggle_fullscreen, kind="secondary", small=True, takefocus=0)
        self.input_buttons: list[tuple[tk.Button, str]] = []
        self.more_btn = tk.Menubutton(self.control_panel, text="更多操作 ▾")
        self.more_menu = self._build_more_menu(self.more_btn)
        self.more_btn.configure(menu=self.more_menu)
        self.disconnect_btn = T.make_button(self.control_panel, "断开连接", self.close, kind="danger", small=True, takefocus=0)
        self.exit_remote_btn = T.make_button(self.control_panel, "退出远控", self.close, kind="danger", small=True, takefocus=0)
        self.exit_fs_btn = T.make_button(self.control_panel, "退出全屏", self._toggle_fullscreen, kind="secondary", small=True, takefocus=0)

        self._add_control_row(body, "display", "▣", "显示屏 1", "", lambda: self._open_control_submenu("display", self._display_menu_items()), chevron=True)
        self._add_control_row(body, "next_display", "⇄", "切换下一个屏幕", "Ctrl+Alt+←", lambda: getattr(self.shell, "_on_display_tab_click", lambda: None)())
        self._add_control_row(body, "quality", "◈", "画质", "", lambda: self._open_control_submenu("quality", self._quality_menu_items()), chevron=True)
        self._add_control_row(body, "window", "▢", "窗口", "", lambda: self._open_control_submenu("window", self._window_menu_items()), chevron=True)
        self._add_control_row(body, "sound", "♪", "声音", "", lambda: self._open_control_submenu("sound", self._sound_menu_items()), chevron=True)
        self._add_control_row(body, "security", "⛨", "安全", "", lambda: self._open_control_submenu("security", self._security_menu_items()), chevron=True)
        self._add_control_row(body, "peripheral", "⌨", "键鼠", "", lambda: self._open_control_submenu("peripheral", self._peripheral_menu_items()), chevron=True)
        self._add_control_row(body, "tools", "⚙", "工具", "", lambda: self._open_control_submenu("tools", self._tools_menu_items()), chevron=True)
        self._add_control_row(body, "more", "⋯", "更多", "", lambda: self._open_control_submenu("more", self._more_menu_items()), chevron=True)
        self._add_control_separator(body)
        self._add_control_row(body, "fullscreen", "⛶", "全屏", "Ctrl+Alt+F", self._toggle_fullscreen)
        self._add_control_separator(body)
        self._add_control_row(body, "exit", "⏻", "退出远控", "", self.close, danger=True)
        self._refresh_control_center()

    def _add_control_row(self, parent, key: str, icon: str, text: str, shortcut: str, command, chevron: bool = False, danger: bool = False) -> tk.Frame:
        row = tk.Frame(parent, bg=CC_BG, height=36, cursor="hand2")
        row.pack(fill="x")
        row.pack_propagate(False)
        accent = tk.Frame(row, bg=CC_BG, width=3)
        accent.pack(side="left", fill="y")
        fg = CC_DANGER if danger else CC_TEXT
        icon_lbl = tk.Label(row, text=icon, font=T.font(11), fg=fg, bg=CC_BG, width=2, anchor="center")
        icon_lbl.pack(side="left", padx=(8, 4), fill="y")
        text_lbl = tk.Label(row, text=text, font=T.font(10), fg=fg, bg=CC_BG, anchor="w")
        text_lbl.pack(side="left", fill="y")
        chev_lbl = tk.Label(row, text="›" if chevron else "", font=T.font(11), fg=CC_MUTED, bg=CC_BG, width=2, anchor="e")
        chev_lbl.pack(side="right", padx=(0, 6), fill="y")
        short_lbl = tk.Label(row, text=shortcut, font=T.font(8), fg=CC_MUTED, bg=CC_BG, anchor="e")
        short_lbl.pack(side="right", padx=(0, 2), fill="y")
        widgets = [row, accent, icon_lbl, text_lbl, short_lbl, chev_lbl]
        for widget in widgets:
            widget.bind("<Button-1>", lambda _e, cmd=command: self._run_control_action(cmd))
            widget.bind("<Enter>", lambda _e, ws=widgets, d=danger: self._set_control_row_hover(ws, True, d))
            widget.bind("<Leave>", lambda _e, ws=widgets, d=danger: self._set_control_row_hover(ws, False, d))
        self._control_rows[key] = (row, icon_lbl, text_lbl, short_lbl, chev_lbl)
        divider = tk.Frame(parent, bg="#EEF0F3", height=1)
        divider.pack(fill="x", padx=10)
        return row

    def _add_control_separator(self, parent) -> None:
        sep = tk.Frame(parent, bg=CC_BORDER, height=1)
        sep.pack(fill="x", padx=10, pady=2)

    def _set_control_row_hover(self, widgets, hover: bool, danger: bool = False) -> None:
        bg = (CC_HOVER_DANGER if danger else CC_HOVER) if hover else CC_BG
        fg = (CC_DANGER if danger else CC_ACCENT) if hover else (CC_DANGER if danger else CC_TEXT)
        muted = (CC_DANGER if danger else CC_ACCENT) if hover else CC_MUTED
        accent = (CC_DANGER if danger else CC_ACCENT) if hover else CC_BG
        for index, widget in enumerate(widgets):
            try:
                if index == 1:
                    widget.configure(bg=accent)
                elif index in (2, 3):
                    widget.configure(bg=bg, fg=fg)
                elif index in (4, 5):
                    widget.configure(bg=bg, fg=muted)
                else:
                    widget.configure(bg=bg)
            except tk.TclError:
                pass

    def _run_control_action(self, command) -> None:
        try:
            command()
        except Exception:
            pass

    def _set_control_row(self, key: str, text: str = None, shortcut: str = None) -> None:
        row = self._control_rows.get(key)
        if row is None:
            return
        try:
            if text is not None:
                row[2].configure(text=text)
            if shortcut is not None:
                row[3].configure(text=shortcut)
        except tk.TclError:
            pass

    def _monitor_display_label(self, index: int) -> str:
        label = f"显示屏 {index + 1}"
        monitors = self.monitors if isinstance(self.monitors, list) else []
        if 0 <= index < len(monitors) and isinstance(monitors[index], dict):
            item = monitors[index]
            name = str(item.get("name") or item.get("device") or item.get("monitor") or "")
            if name and not name.startswith("\\\\.\\"):
                label += f" ({name})"
            if item.get("virtual"):
                label += " · 虚拟屏"
        return label

    def _toggle_virtual_display(self) -> None:
        if not self._virtual_available and not self._virtual_active:
            self._show_toast("被控端未检测到虚拟显示适配器")
            return
        if not hasattr(self.client, "set_virtual_display"):
            return
        target = not self._virtual_active
        self.client.set_virtual_display(target)
        self._show_toast("正在启用虚拟显示器…" if target else "正在关闭虚拟显示器并恢复显示拓扑…")

    def _refresh_control_center(self) -> None:
        if not hasattr(self, "control_panel"):
            return
        try:
            index = max(0, int(getattr(self, "monitor", 0) or 0))
            self._set_control_row("display", text=self._monitor_display_label(index))
            self._set_control_row("quality", shortcut=f"{_QUALITY_SHORT.get(self.quality, self.quality)} · {self.fps}帧")
            mic_on = self.mode == "control" and self.mic_enabled
            self._set_control_row("sound", shortcut=f"音频{'已启用' if self.audio_enabled else '已停用'} · 麦克风{'已启用' if mic_on else '已停用'}")
            self._set_control_row("peripheral", shortcut=f"游戏模式{'已启用' if self._game_mode else '已停用'}")
            self._set_control_row("fullscreen", text="退出全屏" if self._fullscreen else "全屏", shortcut="Ctrl+Alt+F")
            self.host_label.configure(text=self.host_name)
            if self._net_fps > 0:
                self.stats_label.configure(text=f"{self._net_fps:.0f} FPS · {self._net_kbps:.0f} KB/s")
            else:
                self.stats_label.configure(text="已连接")
            if self.mode == "control":
                self.mode_badge.configure(text="控制模式", bg="#E8F8EE", fg="#1B8A3A")
            else:
                self.mode_badge.configure(text="仅观看", bg="#EAF3FF", fg="#0A6CFF")
        except tk.TclError:
            pass

    def _close_control_submenus(self, level: int = 1) -> None:
        keep = []
        for item in getattr(self, "_control_submenus", []):
            lvl, _key, panel, _anchor = item
            if lvl >= level:
                self._unregister_fs_hwnd(panel)
                try:
                    panel.destroy()
                except tk.TclError:
                    pass
            else:
                keep.append(item)
        self._control_submenus = keep

    def _open_control_submenu(self, key: str, items: list, anchor=None, level: int = 1) -> None:
        for lvl, existing_key, panel, _anchor in list(getattr(self, "_control_submenus", [])):
            if lvl == level and existing_key == key:
                try:
                    panel.destroy()
                except tk.TclError:
                    pass
                self._control_submenus = [item for item in self._control_submenus if item[2] is not panel]
                return
        self._close_control_submenus(level)
        if anchor is None:
            row = self._control_rows.get(key)
            anchor = row[0] if row is not None else self.control_panel
        panel = _RoundedPopup(self.top, radius=10, shadow=3)
        panel._shell = self.shell
        body = panel.body
        for item in items:
            if item.get("separator"):
                sep = tk.Frame(body, bg=CC_BORDER, height=1)
                sep.pack(fill="x", padx=8, pady=2)
                continue
            if item.get("header"):
                lbl = tk.Label(body, text=str(item.get("label") or ""), font=T.font(8), fg=CC_MUTED, bg=CC_BG, anchor="w")
                lbl.pack(fill="x", padx=12, pady=(6, 2))
                continue
            self._build_submenu_row(body, item, level)
        try:
            body.update_idletasks()
            pw = max(190, body.winfo_reqwidth())
            ph = max(20, body.winfo_reqheight())
            top_x = self.top.winfo_rootx()
            top_y = self.top.winfo_rooty()
            tw = max(1, self.top.winfo_width())
            th = max(1, self.top.winfo_height())
            total_w = pw + 2 * panel._radius + 2 * panel._shadow
            total_h = ph + 2 * panel._radius + 2 * panel._shadow
            if level == 1:
                left_edge = self.control_panel.winfo_rootx()
                right_edge = left_edge + self.control_panel.winfo_width()
            else:
                left_edge = anchor.winfo_rootx()
                right_edge = left_edge + max(1, anchor.winfo_width())
            x = right_edge + 2
            if x + total_w > top_x + tw - 6:
                x = left_edge - total_w - 2
            x = max(top_x + 6, min(top_x + tw - total_w - 6, x))
            y = max(top_y + 6, min(top_y + th - total_h - 6, anchor.winfo_rooty() - 6))
            panel.show_at(x, y, pw, ph)
            if self._fullscreen:
                self._register_fs_hwnd(panel)
            self._control_submenus.append((level, key, panel, anchor))
            if self._fullscreen:
                self._raise_control_windows()
        except tk.TclError:
            try:
                panel.destroy()
            except tk.TclError:
                pass

    def _build_submenu_row(self, panel, item: dict, level: int) -> None:
        disabled = bool(item.get("disabled"))
        danger = bool(item.get("danger"))
        is_toggle = "toggle" in item
        row = tk.Frame(panel, bg=CC_BG, height=34, cursor="arrow" if disabled else "hand2")
        row.pack(fill="x")
        row.pack_propagate(False)
        accent = tk.Frame(row, bg=CC_BG, width=3)
        accent.pack(side="left", fill="y")
        fg = CC_DANGER if danger else (CC_MUTED if disabled else CC_TEXT)
        check_lbl = tk.Label(row, text="✓" if item.get("check") else "", font=T.font(10, "bold"), fg=TOP_BLUE, bg=CC_BG, width=2, anchor="center")
        check_lbl.pack(side="left", padx=(6, 0), fill="y")
        text_lbl = tk.Label(row, text=str(item.get("label") or ""), font=T.font(10), fg=fg, bg=CC_BG, anchor="w")
        text_lbl.pack(side="left", fill="y")
        switch = None
        if is_toggle:
            switch = _IosSwitch(row, value=bool(item.get("toggle")), command=item.get("command"), bg=CC_BG, disabled=disabled)
            switch.pack(side="right", padx=(0, 10))
            chev_lbl = tk.Label(row, text="", font=T.font(11), fg=CC_MUTED, bg=CC_BG, width=0, anchor="e")
            short_lbl = tk.Label(row, text="", font=T.font(8), fg=CC_MUTED, bg=CC_BG, anchor="e")
        else:
            chev_lbl = tk.Label(row, text="›" if item.get("submenu") else "", font=T.font(11), fg=CC_MUTED, bg=CC_BG, width=2, anchor="e")
            chev_lbl.pack(side="right", padx=(0, 6), fill="y")
            short_lbl = tk.Label(row, text=str(item.get("shortcut") or ""), font=T.font(8), fg=CC_MUTED, bg=CC_BG, anchor="e")
            short_lbl.pack(side="right", padx=(0, 2), fill="y")
        widgets = [row, accent, check_lbl, text_lbl, short_lbl, chev_lbl]
        if switch is not None:
            widgets.append(switch)
        if not disabled:
            for widget in widgets:
                widget.bind("<Enter>", lambda _e, ws=widgets, d=danger: self._set_control_row_hover(ws, True, d))
                widget.bind("<Leave>", lambda _e, ws=widgets, d=danger: self._set_control_row_hover(ws, False, d))
                if switch is not None and widget is switch:
                    continue
                if switch is not None:
                    widget.bind("<Button-1>", lambda _e, sw=switch: sw._on_click())
                else:
                    widget.bind("<Button-1>", lambda _e, it=item, lv=level, r=row: self._on_submenu_click(it, lv, r))
        divider = tk.Frame(panel, bg="#EEF0F3", height=1)
        divider.pack(fill="x", padx=10)

    def _on_submenu_click(self, item: dict, level: int, row) -> None:
        submenu = item.get("submenu")
        if submenu:
            self._open_control_submenu(str(item.get("key") or item.get("label") or "sub"), submenu, anchor=row, level=level + 1)
            return
        command = item.get("command")
        self._close_control_submenus(1)
        if command is not None:
            self._run_control_action(command)

    def _display_menu_items(self) -> list:
        items = []
        monitors = self.monitors if isinstance(self.monitors, list) else []
        count = max(1, len(monitors))
        current = max(0, int(getattr(self, "monitor", 0) or 0))
        for i in range(count):
            label = self._monitor_display_label(i)
            items.append({"label": label, "check": i == current, "command": lambda i=i: self._on_monitor_change(str(i + 1))})
        if count > 1:
            items.append({"separator": True})
            items.append({"label": "切换下一个屏幕", "shortcut": "Ctrl+Alt+←", "command": lambda: getattr(self.shell, "_on_display_tab_click", lambda: None)()})
        if self._virtual_available or self._virtual_active:
            items.append({"separator": True})
            items.append({
                "label": "关闭虚拟显示器" if self._virtual_active else "启用虚拟显示器（远程专用）",
                "command": self._toggle_virtual_display,
            })
        return items

    def _fps_menu_items(self) -> list:
        return [
            {"label": f"{fps} 帧", "check": int(self.fps) == int(fps), "command": lambda f=fps: self._on_fps_change(str(f))}
            for fps in FPS_OPTIONS
        ]

    def _color_menu_items(self) -> list:
        return [
            {"label": "标准色彩 4:2:0", "check": self.color_mode == "420", "command": lambda: self._set_color_mode("420")},
            {"label": "全色彩 4:4:4", "check": self.color_mode == "444", "command": lambda: self._set_color_mode("444")},
        ]

    def _resolution_menu_items(self) -> list:
        return [
            {"label": _RESOLUTION_SHORT.get(r, r), "check": self.resolution == r, "command": lambda r=r: self._set_resolution(r)}
            for r in RESOLUTION_PRESETS
        ]

    def _codec_menu_items(self) -> list:
        return [
            {"label": {"h264": "标准 H.264", "hevc": "高效 HEVC", "av1": "新一代 AV1", "jpeg": "图片 JPEG"}.get(c, c), "check": self.codec == c, "command": lambda c=c: self._set_codec(c)}
            for c in ("h264", "hevc", "av1", "jpeg")
        ]

    def _custom_quality_menu_items(self) -> list:
        return [
            {"label": "自定义画质…", "command": self._open_custom_quality_dialog},
            {"label": "硬件编码", "toggle": bool(self.hardware), "command": self._toggle_hardware},
            {"separator": True},
            {"label": "分辨率", "submenu": self._resolution_menu_items(), "key": "quality_resolution"},
            {"label": "视频编码", "submenu": self._codec_menu_items(), "key": "quality_codec"},
            {"label": "色彩模式", "submenu": self._color_menu_items(), "key": "quality_color"},
            {"label": "刷新率", "submenu": self._fps_menu_items(), "key": "quality_fps"},
        ]

    def _quality_menu_items(self) -> list:
        return [
            {"label": "自动（原画）", "check": self.quality == "original", "command": lambda: self._on_quality_change("原画")},
            {"label": "超清 14M", "check": self.quality == "ultra", "command": lambda: self._on_quality_change("超清")},
            {"label": "高清 8M", "check": self.quality == "high", "command": lambda: self._on_quality_change("清晰")},
            {"label": "均衡 4M", "check": self.quality == "medium", "command": lambda: self._on_quality_change("均衡")},
            {"label": "流畅 2M", "check": self.quality == "low", "command": lambda: self._on_quality_change("流畅")},
            {"separator": True},
            {"label": "自定义", "submenu": self._custom_quality_menu_items(), "key": "quality_custom"},
            {"separator": True},
            {"label": "刷新率", "submenu": self._fps_menu_items(), "key": "quality_fps"},
            {"label": "色彩", "submenu": self._color_menu_items(), "key": "quality_color"},
        ]

    def _window_menu_items(self) -> list:
        return [
            {"label": "退出全屏" if self._fullscreen else "全屏", "shortcut": "Ctrl+Alt+F", "command": self._toggle_fullscreen},
            {"label": "最小化", "command": lambda: getattr(self.shell, "_minimize", lambda: None)()},
            {"label": "最大化 / 还原", "command": lambda: getattr(self.shell, "_toggle_maximize", lambda: None)()},
            {"separator": True},
            {"label": "发送文字", "command": self._send_text},
            {"label": "发送文件", "command": self._send_files},
            {"label": "切换窗口", "shortcut": "Alt+Tab", "command": self._send_alt_tab},
            {"label": "任务管理器", "shortcut": "Ctrl+Shift+Esc", "command": self._send_taskmgr},
            {"label": "开始菜单键", "command": self._send_win},
        ]

    def _sound_menu_items(self) -> list:
        mic_ok = self.mode == "control"
        return [
            {"label": "远程音频", "toggle": bool(self.audio_enabled), "command": self._toggle_audio},
            {"label": "本机麦克风", "toggle": bool(self.mic_enabled and mic_ok), "command": self._toggle_mic, "disabled": not mic_ok},
            {"label": "游戏模式", "toggle": bool(self._game_mode), "command": self._toggle_game_mode, "disabled": self.mode != "control"},
        ]

    def _power_menu_items(self) -> list:
        return [
            {"label": "关机", "command": lambda: self._send_power("shutdown")},
            {"label": "重启", "command": lambda: self._send_power("reboot")},
            {"label": "睡眠", "command": lambda: self._send_power("sleep")},
            {"label": "锁定", "command": lambda: self._send_power("lock")},
            {"label": "注销", "command": lambda: self._send_power("logoff")},
            {"separator": True},
            {"label": "远程开机(WOL)", "command": self._send_wol},
        ]

    def _security_menu_items(self) -> list:
        return [
            {"label": "锁定", "command": lambda: self._send_power("lock")},
            {"label": "重启", "command": lambda: self._send_power("reboot")},
            {"label": "关机", "command": lambda: self._send_power("shutdown")},
            {"label": "睡眠", "command": lambda: self._send_power("sleep")},
            {"label": "注销", "command": lambda: self._send_power("logoff")},
            {"separator": True},
            {"label": "远程开机(WOL)", "command": self._send_wol},
        ]

    def _peripheral_menu_items(self) -> list:
        return [
            {"label": "键盘", "submenu": [
                {"label": "发送开始键", "command": self._send_win},
                {"label": "切换窗口", "shortcut": "Alt+Tab", "command": self._send_alt_tab},
                {"label": "任务管理器", "shortcut": "Ctrl+Shift+Esc", "command": self._send_taskmgr},
                {"label": "发送文字", "command": self._send_text},
            ], "key": "peripheral_keyboard"},
            {"label": "鼠标", "submenu": [
                {"label": "游戏模式", "toggle": bool(self._game_mode), "command": self._toggle_game_mode, "disabled": self.mode != "control"},
                {"label": "鼠标模式：由被控端控制", "disabled": True},
            ], "key": "peripheral_mouse"},
            {"label": "麦克风", "submenu": [
                {"label": "本机麦克风", "toggle": bool(self.mic_enabled), "command": self._toggle_mic, "disabled": self.mode != "control"},
            ], "key": "peripheral_mic"},
            {"separator": True},
            {"label": "游戏模式", "toggle": bool(self._game_mode), "command": self._toggle_game_mode, "disabled": self.mode != "control"},
        ]

    def _tools_menu_items(self) -> list:
        return [
            {"label": "聊天", "command": self._open_chat},
            {"label": "命令提示符", "command": self._open_terminal},
            {"label": "远程文件列表 / 下载", "command": self._open_file_list},
            {"label": "发送图片剪贴板", "command": self._send_clipboard_image},
            {"separator": True},
            {"label": "批注", "toggle": bool(self._annotating), "command": self._toggle_annotation},
            {"label": "录制会话", "toggle": bool(self._recorder is not None), "command": self._toggle_recording},
            {"separator": True},
            {"label": "发送文字", "command": self._send_text},
            {"label": "发送文件", "command": self._send_files},
            {"separator": True},
            {"label": "电源操作", "submenu": self._power_menu_items(), "key": "tools_power"},
        ]

    def _more_menu_items(self) -> list:
        return [
            {"label": "显示网络状态", "command": lambda: self._show_net_panel(5000)},
            {"label": "全屏悬浮球：始终显示", "disabled": True},
            {"separator": True},
            {"label": "支持同时连接多台电脑，点击顶部标签切换", "disabled": True},
        ]

    def _toggle_control_center(self) -> None:
        if self._control_open:
            self._close_control_center()
        else:
            self._open_control_center()

    def _raise_control_windows(self) -> None:
        if not self._fullscreen:
            return
        raise_window_topmost(self.control_panel)
        for _lvl, _key, panel, _anchor in list(getattr(self, "_control_submenus", [])):
            raise_window_topmost(panel)

    def _open_control_center(self) -> None:
        if self._closed:
            return
        try:
            self._close_control_submenus(1)
            self._refresh_control_center()
            body = self.control_panel.body
            body.update_idletasks()
            pw = max(300, body.winfo_reqwidth())
            ph = max(120, body.winfo_reqheight())
            total_w = pw + 2 * self.control_panel._radius + 2 * self.control_panel._shadow
            total_h = ph + 2 * self.control_panel._radius + 2 * self.control_panel._shadow
            top_x = self.top.winfo_rootx()
            top_y = self.top.winfo_rooty()
            w = max(1, self.top.winfo_width())
            h = max(1, self.top.winfo_height())
            if self._fullscreen:
                if self._control_free_pos is not None:
                    x, y = self._control_free_pos
                else:
                    fx = self.fs_btn.winfo_rootx()
                    fy = self.fs_btn.winfo_rooty()
                    x = fx - total_w - 10 if fx - top_x >= total_w + 18 else fx + 58
                    y = fy + 20 - ph // 2
            else:
                btn = self.shell.control_btn
                x = btn.winfo_rootx() + btn.winfo_width() - total_w
                y = top_y + self.shell.toolbar.winfo_height() + 4
            x = max(top_x + 8, min(top_x + w - total_w - 8, x))
            y = max(top_y + 8, min(top_y + h - total_h - 8, y))
            if self._fullscreen:
                try:
                    bx = self.fs_btn.winfo_rootx()
                    by = self.fs_btn.winfo_rooty()
                    bw = max(1, self.fs_btn.winfo_width())
                    bh = max(1, self.fs_btn.winfo_height())
                    if x < bx + bw + 8 and x + total_w > bx - 8 and y < by + bh + 8 and y + total_h > by - 8:
                        if bx - top_x >= total_w + 18:
                            x = bx - total_w - 10
                        elif top_x + w - (bx + bw) >= total_w + 18:
                            x = bx + bw + 10
                        elif by - top_y >= total_h + 18:
                            y = by - total_h - 10
                        elif top_y + h - (by + bh) >= total_h + 18:
                            y = by + bh + 10
                        x = max(top_x + 8, min(top_x + w - total_w - 8, x))
                        y = max(top_y + 8, min(top_y + h - total_h - 8, y))
                except tk.TclError:
                    pass
            self.control_panel.show_at(x, y, pw, ph)
            self._control_open = True
            if self._fullscreen:
                self._register_fs_hwnd(self.control_panel)
                self._fs_hold_expanded = True
                self._expand_fs_controls()
                self._raise_control_windows()
                try:
                    self.fs_btn.lift()
                except tk.TclError:
                    pass
        except tk.TclError:
            pass

    def _on_control_press(self, event) -> None:
        if not self._fullscreen:
            return
        self._close_control_submenus(1)
        try:
            self._control_drag_offset = (event.x_root - self.control_panel.winfo_rootx(), event.y_root - self.control_panel.winfo_rooty())
        except tk.TclError:
            self._control_drag_offset = None

    def _on_control_motion(self, event) -> None:
        if not self._fullscreen or self._control_drag_offset is None:
            return
        try:
            top_x = self.top.winfo_rootx()
            top_y = self.top.winfo_rooty()
            w = max(1, self.top.winfo_width())
            h = max(1, self.top.winfo_height())
            pw = max(1, self.control_panel.winfo_width())
            ph = max(1, self.control_panel.winfo_height())
            x = event.x_root - self._control_drag_offset[0]
            y = event.y_root - self._control_drag_offset[1]
            x = max(top_x + 8, min(top_x + w - pw - 8, x))
            y = max(top_y + 8, min(top_y + h - ph - 8, y))
            self._control_free_pos = (x, y)
            self.control_panel.geometry(f"+{int(x)}+{int(y)}")
        except tk.TclError:
            pass

    def _on_control_release(self, _event=None) -> None:
        self._control_drag_offset = None

    def _close_control_center(self) -> None:
        self._control_open = False
        self._fs_hold_expanded = False
        self._close_control_submenus(1)
        self._unregister_fs_hwnd(self.control_panel)
        try:
            self.control_panel.hide()
        except tk.TclError:
            pass
        if self._fullscreen and self._fs_docked and not self._fs_dragging:
            self._schedule_fs_collapse(600)

    def _is_control_widget(self, widget) -> bool:
        current = widget
        while current is not None:
            if current is self.control_panel or current is getattr(self.shell, "control_btn", None):
                return True
            for _lvl, _key, panel, _anchor in getattr(self, "_control_submenus", []):
                if current is panel:
                    return True
            current = getattr(current, "master", None)
        return False

    def _build_more_menu(self, parent, include_fullscreen: bool = False) -> tk.Menu:
        menu = tk.Menu(parent, tearoff=0, bg=T.FIELD, fg=T.TEXT, activebackground=T.ACCENT_DARK, activeforeground=T.WHITE, font=T.font(9))
        if include_fullscreen:
            menu.add_command(label="退出全屏", command=self._toggle_fullscreen)
            menu.add_separator()
        menu.add_command(label="发送文字", command=self._send_text)
        menu.add_command(label="发送文件", command=self._send_files)
        menu.add_command(label="开始菜单键", command=self._send_win)
        menu.add_command(label="切换窗口", command=self._send_alt_tab)
        menu.add_command(label="任务管理器", command=self._send_taskmgr)
        menu.add_separator()
        menu.add_command(label="聊天", command=self._open_chat)
        menu.add_command(label="命令提示符", command=self._open_terminal)
        menu.add_command(label="远程文件列表 / 下载", command=self._open_file_list)
        menu.add_command(label="发送图片剪贴板", command=self._send_clipboard_image)
        menu.add_command(label="批注", command=self._toggle_annotation)
        menu.add_command(label="录制会话", command=self._toggle_recording)
        menu.add_command(label="游戏模式", command=self._toggle_game_mode)
        menu.add_separator()
        menu.add_command(label="关机", command=lambda: self._send_power("shutdown"))
        menu.add_command(label="重启", command=lambda: self._send_power("reboot"))
        menu.add_command(label="睡眠", command=lambda: self._send_power("sleep"))
        menu.add_command(label="锁定", command=lambda: self._send_power("lock"))
        menu.add_command(label="注销", command=lambda: self._send_power("logoff"))
        menu.add_command(label="远程开机(WOL)", command=self._send_wol)
        menu.add_separator()
        menu.add_command(label="分辨率：原始", command=lambda: self._set_resolution("native"))
        menu.add_command(label="分辨率：全高清 1920×1080", command=lambda: self._set_resolution("1080p"))
        menu.add_command(label="分辨率：高清 1280×720", command=lambda: self._set_resolution("720p"))
        menu.add_command(label="编码：标准视频编码", command=lambda: self._set_codec("h264"))
        menu.add_command(label="编码：高效视频编码", command=lambda: self._set_codec("hevc"))
        menu.add_command(label="编码：新一代视频编码", command=lambda: self._set_codec("av1"))
        menu.add_command(label="编码：图片编码（兜底）", command=lambda: self._set_codec("jpeg"))
        menu.add_command(label="色彩：标准色彩 4:2:0", command=lambda: self._set_color_mode("420"))
        menu.add_command(label="色彩：全色彩 4:4:4", command=lambda: self._set_color_mode("444"))
        menu.add_command(label="硬件编码", command=self._toggle_hardware)
        menu.add_separator()
        menu.add_command(label="参数说明", command=self._show_parameter_help)
        return menu

    def _style_menu(self, menu, width: int = 6) -> None:
        menu.configure(
            bg=T.FIELD,
            fg=T.TEXT,
            activebackground=T.CARD_ALT,
            activeforeground=T.TEXT,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.ACCENT,
            relief="flat",
            bd=0,
            font=T.font(9),
            width=width,
            cursor="hand2",
        )
        menu["menu"].configure(
            bg=T.FIELD,
            fg=T.TEXT,
            activebackground=T.ACCENT_DARK,
            activeforeground=T.WHITE,
            font=T.font(9),
        )

    def _setup_dnd(self) -> None:
        if DND_FILES is None:
            return
        try:
            for widget in (self.win, self.canvas):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_drop)
            self._dnd_enabled = True
        except Exception:
            self._dnd_enabled = False

    def _on_drop(self, event):
        if self.mode != "control":
            self._show_toast("仅观看模式无法发送文件")
            return "refuse_drop"
        try:
            paths = [str(item) for item in self.win.tk.splitlist(event.data)]
        except Exception:
            paths = [str(event.data)]
        paths = [path for path in paths if path]
        if not paths:
            return "refuse_drop"
        if self.client.send_files(paths):
            self._set_status(f"正在发送 {len(paths)} 个项目到远端…", T.ACCENT)
            return "copy"
        return "refuse_drop"

    def _default_hint(self) -> str:
        if self.mode == "control":
            return "拖拽文件或文件夹到窗口即可发送到远端 · 剪贴板自动同步 · 在“控制中心”切换全屏 · 直接打字已改为文字直送，中文和符号不再错位"
        return "仅观看模式 · 剪贴板自动接收 · 不会向远端发送任何鼠标、键盘或文件操作 · 在“控制中心”切换全屏"

    def _set_status(self, text: str, fg: str = T.MUTED) -> None:
        self.status.configure(text=text, fg=fg)

    def _show_toast(self, text: str) -> None:
        self._set_status(text, T.ACCENT)
        if self._toast_after is not None:
            try:
                self.win.after_cancel(self._toast_after)
            except tk.TclError:
                pass
        self._toast_after = self.win.after(2600, self._reset_status)

    def _reset_status(self) -> None:
        self._toast_after = None
        if not self._closed:
            self._set_status(self._default_hint(), T.MUTED)

    def _refresh_audio_buttons(self) -> None:
        try:
            T.set_button_enabled(self.audio_btn, True, "success" if self.audio_enabled else "secondary")
            self.audio_btn.configure(text="音频：已启用" if self.audio_enabled else "音频：已停用")
            mic_ok = self.mode == "control"
            T.set_button_enabled(self.mic_btn, mic_ok, "success" if (self.mic_enabled and mic_ok) else "secondary")
            self.mic_btn.configure(text="麦克风：已启用" if (self.mic_enabled and mic_ok) else "麦克风：已停用")
            if hasattr(self.shell, "refresh_top_controls"):
                self.shell.refresh_top_controls()
            self._refresh_control_center()
        except Exception:
            pass

    def _build_net_panel(self) -> None:
        self._net_panel_visible = False
        try:
            self.canvas.tag_bind("net_lower", "<Button-1>", self._on_net_lower_click)
        except tk.TclError:
            pass

    def _on_net_lower_click(self, _event=None):
        self._lower_quality_from_panel()
        return "break"

    def _place_net_panel(self) -> None:
        if self._net_panel_visible:
            self._draw_net_panel()

    def _net_panel_text(self) -> str:
        mbps = self._net_kbps * 8.0 / 1024.0
        quality = _QUALITY_SHORT.get(self._net_quality, self._net_quality)
        encoder = self._net_encoder or "未命名"
        backend = self._net_capture_backend.upper() if self._net_capture_backend else "未知"
        verdict = f"客户端延迟 {self._net_client_latency_ms:.0f} ms · 丢帧 {self._net_dropped} · 等待关键帧 {self._net_await_count} 次"
        transport = self._net_transport.upper()
        if self._net_transport == "udp":
            transport = f"UDP · RTT {self._net_udp_rtt:.0f} ms · 丢包 {self._net_udp_loss * 100:.1f}%"
        version_line = f"本机 v{VERSION} · 被控端 v{self._host_version or '未知'}"
        decode_backend = self._net_decode_backend or "未知"
        return (
            f"接收 {self._net_fps:.0f} fps · 采集 {self._net_capture_fps:.0f} fps · {transport}\n"
            f"编码 {self._net_encoded_fps:.0f} fps · 有效 {self._net_effective_fps} fps · 采集后端 {backend} · {self._net_capture_ms:.1f} ms\n"
            f"{mbps:.1f} Mbps\n{self._latency_ms:.0f} ms · 丢帧 {self._net_dropped}\n"
            f"{verdict}\n"
            f"解码 {self._net_decode_ms:.1f} ms（{decode_backend}）· 输入延迟 {self._net_input_rtt_ms:.1f} ms · 端到端约 {self._net_e2e_ms:.0f} ms\n"
            f"画质 {quality} · {encoder}\n"
            f"{version_line}"
        )

    def _draw_net_text(self, x: float, y: float, text: str, fill: str, font, anchor: str = "se", justify: str = "left") -> None:
        try:
            self.canvas.create_text(x + 1, y + 1, text=text, fill="#000000", font=font, anchor=anchor, justify=justify, tags=("netinfo", "netinfo_shadow"))
            tags = ("netinfo", "net_lower") if text == "降低画质" else ("netinfo", "netinfo_text")
            self.canvas.create_text(x, y, text=text, fill=fill, font=font, anchor=anchor, justify=justify, tags=tags)
        except tk.TclError:
            pass

    def _draw_net_panel(self) -> None:
        if self._closed:
            return
        try:
            self.canvas.delete("netinfo")
        except tk.TclError:
            return
        if not self._net_panel_visible:
            return
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw <= 1 or ch <= 1:
            return
        x = cw - 14
        y = max(72, ch - 68)
        if self._net_unstable_count >= 3:
            self._draw_net_text(x, y, "降低画质", "#7DD3FC", T.font(9, "bold"))
            y -= 20
        warning = self._net_warning
        if self._net_capture_warning:
            warning = f"{warning} · {self._net_capture_warning}" if warning else self._net_capture_warning
        if warning:
            self._draw_net_text(x, y, warning, "#FFD60A", T.font(9, "bold"))
            y -= 22
        self._draw_net_text(x, y, self._net_panel_text(), "#FFFFFF", T.font(9))
        try:
            self.canvas.tag_raise("netinfo")
        except tk.TclError:
            pass

    def _show_net_panel(self, duration_ms: Optional[int] = None) -> None:
        if self._closed:
            return
        self._net_panel_visible = True
        self._draw_net_panel()
        if self._net_panel_after is not None:
            try:
                self.win.after_cancel(self._net_panel_after)
            except tk.TclError:
                pass
            self._net_panel_after = None
        if duration_ms is not None:
            try:
                self._net_panel_after = self.win.after(duration_ms, self._hide_net_panel_if_stable)
            except tk.TclError:
                self._net_panel_after = None

    def _hide_net_panel_if_stable(self) -> None:
        self._net_panel_after = None
        if self._net_unstable_count == 0:
            self._hide_net_panel()

    def _hide_net_panel(self) -> None:
        self._net_panel_visible = False
        try:
            self.canvas.delete("netinfo")
        except tk.TclError:
            pass

    def _update_net_status(self) -> None:
        if self._closed:
            return
        unstable = False
        if self._latency_ms > 120.0:
            unstable = True
        if self._net_target_fps > 0 and self._net_fps > 0 and self._net_fps < self._net_target_fps * 0.55:
            unstable = True
        if self._net_dropped >= 3:
            unstable = True
        if unstable:
            self._net_unstable_count += 1
            self._net_warning = "网络不稳定，建议降低画质" if self._net_unstable_count < 3 else "网络持续卡顿，建议降低画质"
            self._show_net_panel()
        else:
            self._net_unstable_count = 0
            self._net_quality_prompted = False
            self._net_warning = ""
            if self._net_panel_visible:
                self._show_net_panel(5000)

    def _lower_quality_from_panel(self) -> None:
        order = ["original", "ultra", "high", "medium", "low"]
        current = normalize_quality(self.quality, "high")
        try:
            index = order.index(current)
        except ValueError:
            index = 1
        target = order[min(len(order) - 1, index + 1)]
        self.quality = target
        self.quality_var.set(_QUALITY_SHORT.get(target, target))
        if hasattr(self.client, "set_video"):
            self.client.set_video(quality=target)
        self._net_quality_prompted = True
        self._show_toast(f"已降低画质：{_QUALITY_SHORT.get(target, target)}")
        self._show_net_panel(5000)

    def _refresh_game_button(self) -> None:
        try:
            enabled = self.mode == "control"
            T.set_button_enabled(self.game_btn, enabled, "success" if self._game_mode else "secondary")
            self.game_btn.configure(text="游戏模式：已启用" if self._game_mode else "游戏模式：已停用")
            self._refresh_control_center()
        except Exception:
            pass

    def _refresh_cursor_label(self) -> None:
        try:
            if self._cursor_relative:
                self.cursor_label.configure(text="鼠标：隐藏（相对）", fg=T.ACCENT)
            else:
                self.cursor_label.configure(text="鼠标：显示", fg=T.MUTED)
        except Exception:
            pass

    def _set_cursor_state(self, visible: bool, relative: bool) -> None:
        visible = bool(visible)
        relative = bool(relative) and not visible
        if visible == self._cursor_visible and relative == self._cursor_relative:
            self._apply_canvas_cursor()
            return
        self._cursor_visible = visible
        self._cursor_relative = relative
        self._relative_center = None
        if relative and self.mode == "control":
            self._recenter_pointer()
        self._refresh_cursor_label()
        self._apply_canvas_cursor()

    def _apply_canvas_cursor(self) -> None:
        try:
            if self._annotating:
                cursor = "crosshair"
            elif self._cursor_relative:
                cursor = "none"
            else:
                cursor = "arrow"
            self.canvas.configure(cursor=cursor)
        except tk.TclError:
            pass

    def _recenter_pointer(self) -> None:
        if self._closed:
            return
        try:
            import win32api
            cw = max(1, self.canvas.winfo_width())
            ch = max(1, self.canvas.winfo_height())
            cx = self.canvas.winfo_rootx() + cw // 2
            cy = self.canvas.winfo_rooty() + ch // 2
            win32api.SetCursorPos((cx, cy))
            self._relative_center = (cw // 2, ch // 2)
        except Exception:
            self._relative_center = None

    def _toggle_game_mode(self) -> None:
        if self.mode != "control":
            self._show_toast("仅观看模式无法开启游戏模式")
            return
        target = not self._game_mode
        self._game_mode = target
        self._refresh_game_button()
        if hasattr(self.client, "set_game_mode"):
            self.client.set_game_mode(target)
        if target:
            self._last_gamepad_state = None
            self._poll_gamepad()
            self._show_toast("正在开启游戏模式：低延迟 + 全画质 + 手柄输入")
        else:
            self._stop_gamepad_poll()
            self._show_toast("游戏模式已关闭")
        self._focus_canvas()

    def _apply_game_mode_payload(self, payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        enabled = bool(payload.get("enabled"))
        self._game_mode = enabled
        self._gamepad_available = bool(payload.get("gamepad_available", self._gamepad_available))
        self._gamepad_backend = str(payload.get("gamepad_backend") or self._gamepad_backend)
        if "quality" in payload:
            self.quality = normalize_quality(payload.get("quality"), self.quality)
            self.quality_var.set(_QUALITY_SHORT.get(self.quality, self.quality))
        if "resolution" in payload:
            self.resolution = normalize_resolution(payload.get("resolution"), self.resolution)
        if "color_mode" in payload:
            self.color_mode = normalize_color_mode(payload.get("color_mode"), self.color_mode)
        if "hardware" in payload:
            self.hardware = bool(payload.get("hardware"))
        if "bitrate_kbps" in payload:
            try:
                self.bitrate_kbps = max(0, int(payload.get("bitrate_kbps") or 0))
            except (TypeError, ValueError):
                pass
        self._refresh_game_button()
        if enabled:
            self._last_gamepad_state = None
            self._poll_gamepad()
            backend = "ViGEm 虚拟手柄" if self._gamepad_backend == "vigem" else "键盘鼠标映射"
            self._show_toast(f"游戏模式已开启：低延迟 + 全画质 + 手柄输入（{backend}）")
        else:
            self._stop_gamepad_poll()
            self._show_toast("游戏模式已关闭")

    def _poll_gamepad(self) -> None:
        self._gamepad_poll_after = None
        if self._closed or not self._game_mode or self.mode != "control":
            return
        state = self._xinput.read()
        if state is not None:
            buttons, axes = state
            key = (tuple(sorted(buttons.items())), tuple(sorted(axes.items())))
            if key != self._last_gamepad_state:
                self._last_gamepad_state = key
                self.client.send_gamepad(buttons, axes)
        try:
            self._gamepad_poll_after = self.win.after(16, self._poll_gamepad)
        except tk.TclError:
            self._gamepad_poll_after = None

    def _stop_gamepad_poll(self) -> None:
        if self._gamepad_poll_after is not None:
            try:
                self.win.after_cancel(self._gamepad_poll_after)
            except tk.TclError:
                pass
            self._gamepad_poll_after = None
        self._last_gamepad_state = None

    def _update_mode_ui(self) -> None:
        if self.mode == "control":
            self.mode_badge.configure(text="控制模式", fg=T.WHITE, bg=T.GREEN)
        else:
            self.mode_badge.configure(text="仅观看模式", fg=T.WHITE, bg=T.BLUE)
        if hasattr(self.shell, "refresh_tabs"):
            self.shell.refresh_tabs()
        if hasattr(self.shell, "update_title"):
            self.shell.update_title()
        enabled = self.mode == "control"
        for button, kind in self.input_buttons:
            T.set_button_enabled(button, enabled, kind)
        self._refresh_audio_buttons()
        self._refresh_game_button()
        self._refresh_cursor_label()
        banner_text = ""
        banner_fg = T.ACCENT_DARK
        banner_bg = "#DBEAFE"
        host_version = self._host_version or str(self.info.get("version") or "")
        version_mismatch = bool(host_version) and (
            host_version != VERSION or _version_tuple(host_version) < _version_tuple("2.5.5")
        )
        if version_mismatch:
            banner_text = f"版本不一致：本机 v{VERSION}，被控端 v{host_version}。请将两端升级到同一新版本（至少 v2.5.5），否则可能延迟、卡顿或画面异常。"
            banner_fg, banner_bg = "#991B1B", "#FEE2E2"
        elif self.mode == "view":
            if self.requested_mode == "control" and self.reason:
                banner_text = f"已降为仅观看：{self.reason}"
                banner_fg, banner_bg = "#92400E", "#FEF3C7"
            else:
                banner_text = "仅观看模式：不会向远端发送任何鼠标或键盘操作"
        elif E.SUPPORTS_PUBLIC_IPV6 and self.ipv6 and not self.encrypted:
            banner_text = "公网 IPv6 地址连接未加密：画面、键盘和文件可能被截获，建议断开后在连接设置中开启 TLS 加密。"
            banner_fg, banner_bg = "#92400E", "#FEF3C7"
        if banner_text:
            self.banner.configure(text=banner_text, fg=banner_fg, bg=banner_bg)
            if not self._fullscreen and not self.banner.winfo_ismapped():
                self.banner.pack(fill="x", before=self.canvas)
        else:
            self.banner.pack_forget()
        self._apply_canvas_cursor()
        if not self._closed:
            vstatus = self.info.get("virtual_display") if isinstance(self.info, dict) else None
            verror = str(vstatus.get("error") or "") if isinstance(vstatus, dict) else ""
            if self._virtual_enabled and not self._virtual_available:
                self._set_status("被控端未检测到虚拟显示适配器，当前使用物理屏采集。", T.MUTED)
            elif self._virtual_enabled and verror:
                self._set_status(f"虚拟显示器不可用，已回退物理屏：{verror}", T.AMBER)
            elif E.SUPPORTS_PUBLIC_IPV6 and self.ipv6 and self.encrypted:
                self._set_status("已通过公网 IPv6 地址加密连接，数据传输已加密。", T.GREEN)
            else:
                self._set_status(self._default_hint(), T.MUTED)

    def _focus_canvas(self) -> None:
        if not self._closed:
            try:
                self.canvas.focus_set()
            except tk.TclError:
                pass

    def on_activate(self) -> None:
        if self._closed:
            return
        self._fullscreen = bool(getattr(self.shell, "_fullscreen", False))
        if self._last_jpeg is not None:
            try:
                self.win.after(20, self._rerender_last)
            except tk.TclError:
                pass
        self._focus_canvas()

    def center_on_parent(self) -> None:
        if hasattr(self.shell, "center_on_parent"):
            self.shell.center_on_parent()

    # -------------------------------------------------------------- callbacks
    def push_frame(self, jpeg: bytes, width: int, height: int, seq: int) -> None:
        self._push_frame_payload(jpeg, width, height, seq)

    def push_image(self, image, width: int, height: int, seq: int) -> None:
        self._push_frame_payload(image, width, height, seq)

    def _push_frame_payload(self, payload, width: int, height: int, seq: int) -> None:
        item = (payload, width, height, seq, time.perf_counter())
        try:
            self._frame_queue.put_nowait(item)
        except queue.Full:
            try:
                self._frame_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._frame_queue.put_nowait(item)
            except queue.Full:
                pass

    def push_event(self, kind: str, *args) -> None:
        self._event_queue.put((kind, args))

    # ------------------------------------------------------------------ poll
    def _start_render_worker(self) -> None:
        if self._render_thread is not None and self._render_thread.is_alive():
            return
        self._render_stop.clear()
        self._render_thread = threading.Thread(target=self._render_loop, name="LanDeskRender", daemon=True)
        self._render_thread.start()

    def _stop_render_worker(self) -> None:
        self._render_stop.set()
        with self._render_cond:
            self._render_input = None
            self._render_cond.notify_all()
        thread = self._render_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        self._render_thread = None

    def _submit_render(self, payload, seq: int = 0, recv_time: float = 0.0) -> None:
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        if cw <= 1 or ch <= 1:
            return
        with self._render_cond:
            self._render_input = (payload, cw, ch, bool(self._fullscreen), int(seq), float(recv_time))
            self._render_cond.notify()

    @staticmethod
    def _scale_bgr(array, dw: int, dh: int, fmt: str = "bgra", mode: str = "lanczos"):
        try:
            import av as _av
            if array is None:
                return None
            frame = _av.VideoFrame.from_numpy_buffer(array, format=fmt)
            if mode == "none":
                out = frame.reformat(width=dw, height=dh, format="bgra").to_ndarray()
            else:
                interpolation = "POINT" if mode == SCALE_NEAREST else "LANCZOS"
                out = frame.reformat(width=dw, height=dh, format="bgra", interpolation=interpolation).to_ndarray()
            return out if out.flags["C_CONTIGUOUS"] else out.copy()
        except Exception:
            try:
                import numpy as _np
                from PIL import Image as _Image
                if fmt in ("bgra", "bgr24"):
                    if getattr(array, "ndim", 0) == 3 and array.shape[2] == 4:
                        rgb = array[:, :, [2, 1, 0]]
                    else:
                        rgb = array[:, :, ::-1]
                else:
                    rgb = array
                image = _Image.fromarray(_np.ascontiguousarray(rgb))
                if (dw, dh) != image.size:
                    resample = _Image.Resampling.NEAREST if mode == SCALE_NEAREST else _Image.Resampling.LANCZOS
                    image = image.resize((dw, dh), resample)
                arr = _np.asarray(image)
                bgra = _np.empty((dh, dw, 4), dtype=_np.uint8)
                bgra[:, :, 0] = arr[:, :, 2]
                bgra[:, :, 1] = arr[:, :, 1]
                bgra[:, :, 2] = arr[:, :, 0]
                bgra[:, :, 3] = 255
                return bgra
            except Exception:
                return None

    def _render_loop(self) -> None:
        from PIL import Image as _Image
        try:
            import numpy as _np
            import simplejpeg as _simplejpeg
        except Exception:
            _np = None
            _simplejpeg = None
        while not self._render_stop.is_set():
            with self._render_cond:
                while self._render_input is None and not self._render_stop.is_set():
                    self._render_cond.wait(0.2)
                if self._render_stop.is_set():
                    return
                payload, cw, ch, fullscreen, seq, recv_time = self._render_input
                self._render_input = None
            try:
                array = None
                array_fmt = "rgb24"
                if hasattr(payload, "array"):
                    array = payload.array
                    array_fmt = getattr(payload, "format", "bgra") or "bgra"
                elif hasattr(payload, "shape"):
                    array = payload
                    array_fmt = "bgra" if getattr(array, "ndim", 0) == 3 and array.shape[2] == 4 else "rgb24"
                elif isinstance(payload, _Image.Image):
                    array = _np.asarray(payload.convert("RGB")) if _np is not None else None
                    array_fmt = "rgb24"
                else:
                    if _simplejpeg is not None and _np is not None:
                        array = _simplejpeg.decode_jpeg(
                            payload,
                            colorspace="BGRA",
                            fastdct=True,
                            fastupsample=True,
                        )
                        array_fmt = "bgra"
                    elif _np is not None:
                        image = _Image.open(io.BytesIO(payload))
                        array = _np.asarray(image.convert("RGB"))
                        array_fmt = "rgb24"
                    else:
                        image = _Image.open(io.BytesIO(payload))
                        iw, ih = image.size
                        geo = compute_render_geometry(iw, ih, cw, ch, fullscreen)
                        if geo.scale_mode != SCALE_NONE:
                            resample = _Image.Resampling.NEAREST if geo.scale_mode == SCALE_NEAREST else _Image.Resampling.LANCZOS
                            image = image.resize((geo.dw, geo.dh), resample)
                        with self._render_cond:
                            self._render_ready = (image, geo.dw, geo.dh, geo.ox, geo.oy, seq, recv_time)
                        continue
                if array is None:
                    continue
                ih, iw = array.shape[:2]
                if iw <= 0 or ih <= 0:
                    continue
                geo = compute_render_geometry(iw, ih, cw, ch, fullscreen)
                cached = self._render_cache
                if (
                    cached is not None
                    and cached[0] is payload
                    and cached[1] == seq
                    and cached[2] == geo.dw
                    and cached[3] == geo.dh
                    and cached[4] == geo.scale_mode
                ):
                    bgra = cached[5]
                else:
                    if geo.scale_mode == SCALE_NONE:
                        if array_fmt == "bgra":
                            bgra = array if array.flags["C_CONTIGUOUS"] else array.copy()
                        elif array_fmt == "bgr24" and _np is not None:
                            bgra = _np.empty((ih, iw, 4), dtype=_np.uint8)
                            bgra[:, :, :3] = array
                            bgra[:, :, 3] = 255
                        else:
                            bgra = self._scale_bgr(array, iw, ih, array_fmt, SCALE_NONE)
                    else:
                        bgra = self._scale_bgr(array, geo.dw, geo.dh, array_fmt, geo.scale_mode)
                    if bgra is not None:
                        self._render_cache = (payload, seq, geo.dw, geo.dh, geo.scale_mode, bgra)
                if bgra is None:
                    continue
                native = getattr(self, "_native_video", None)
                if native is not None and getattr(native, "hwnd", None) and bgra.ndim == 3 and bgra.shape[2] == 4:
                    with self._render_cond:
                        self._render_ready = ("native", bgra, geo.dw, geo.dh, geo.ox, geo.oy, seq, recv_time)
                    continue
                if bgra.ndim == 3 and bgra.shape[2] == 4:
                    image = _Image.frombuffer("RGB", (geo.dw, geo.dh), bgra, "raw", "BGRX", 0, 1)
                else:
                    image = _Image.fromarray(bgra)
                with self._render_cond:
                    self._render_ready = (image, geo.dw, geo.dh, geo.ox, geo.oy, seq, recv_time)
            except Exception:
                import traceback
                self._render_error = traceback.format_exc(limit=3)

    def _present_native(self, bgra, dw, dh, ox, oy, seq: int = 0, recv_time: float = 0.0) -> None:
        native = getattr(self, "_native_video", None)
        if native is None or not getattr(native, "hwnd", None):
            return
        try:
            native.place(ox, oy, dw, dh)
            native.present(bgra)
        except Exception:
            pass
        self._display_rect = (ox, oy, dw, dh)
        if self._placeholder_visible:
            self.canvas.delete("placeholder")
            self._placeholder_visible = False
        now = time.perf_counter()
        self._diag_present_times.append(now)
        if recv_time > 0.0:
            self._diag_present_latencies.append((now, max(0.0, (now - recv_time) * 1000.0)))
        if self._render_last_at:
            gap = (now - self._render_last_at) * 1000.0
            if gap > self._render_max_gap_ms:
                self._render_max_gap_ms = gap
        self._render_last_at = now
        self._render_done += 1

    def _sync_native_video(self) -> None:
        native = getattr(self, "_native_video", None)
        if native is None or not getattr(native, "hwnd", None):
            return
        try:
            x = self.canvas.winfo_x()
            y = self.canvas.winfo_y()
            w = self.canvas.winfo_width()
            h = self.canvas.winfo_height()
            native.place(x, y, w, h)
        except Exception:
            pass

    def _present_image(self, image, dw, dh, ox, oy, seq: int = 0, recv_time: float = 0.0) -> None:
        self._last_frame_size = image.size
        if self._recorder is not None:
            try:
                self._recorder.add_frame(image)
            except Exception:
                pass
        try:
            if self._photo is not None and self._photo.width() == dw and self._photo.height() == dh and hasattr(self._photo, "paste"):
                self._photo.paste(image)
                photo = self._photo
            else:
                photo = ImageTk.PhotoImage(image)
                self._photo = photo
        except tk.TclError:
            return
        if self._placeholder_visible:
            self.canvas.delete("placeholder")
            self._placeholder_visible = False
        key = (dw, dh, ox, oy)
        try:
            if self._frame_item is None or not self.canvas.type(self._frame_item):
                self.canvas.delete("frame")
                self._frame_item = self.canvas.create_image(ox, oy, anchor="nw", image=photo, tags="frame")
                self._frame_key = key
                self._frame_photo = photo
            elif getattr(self, "_frame_key", None) != key or getattr(self, "_frame_photo", None) is not photo:
                self.canvas.itemconfigure(self._frame_item, image=photo)
                self.canvas.coords(self._frame_item, ox, oy)
                self._frame_key = key
                self._frame_photo = photo
        except tk.TclError:
            self._frame_item = None
            return
        self._display_rect = (ox, oy, dw, dh)
        now = time.perf_counter()
        self._diag_present_times.append(now)
        if recv_time > 0.0:
            self._diag_present_latencies.append((now, max(0.0, (now - recv_time) * 1000.0)))
        if self._render_last_at:
            gap = (now - self._render_last_at) * 1000.0
            if gap > self._render_max_gap_ms:
                self._render_max_gap_ms = gap
        self._render_last_at = now
        self._render_done += 1

    def _poll(self) -> None:
        if self._closed:
            return
        self._diag_poll_times.append(time.perf_counter())
        try:
            while True:
                kind, args = self._event_queue.get_nowait()
                self._handle_event(kind, *args)
                if self._closed:
                    return
        except queue.Empty:
            pass
        latest = None
        try:
            while True:
                latest = self._frame_queue.get_nowait()
        except queue.Empty:
            pass
        moving = bool(getattr(self.shell, "_moving", False) or getattr(self.shell, "_resizing", False))
        if latest is not None:
            payload, _width, _height, _seq, _recv_time = latest
            self._diag_last_frame_at = time.perf_counter()
            self._last_jpeg = payload
            if not moving and self._resize_after is None and self.canvas.winfo_width() > 1 and self.canvas.winfo_height() > 1:
                self._submit_render(payload, _seq, _recv_time)
        ready = None
        with self._render_cond:
            if self._render_ready is not None:
                ready = self._render_ready
                self._render_ready = None
        presented = False
        if ready is not None and not moving:
            if isinstance(ready, tuple) and ready and ready[0] == "native":
                _tag, bgra, dw, dh, ox, oy, seq, recv_time = ready
                self._present_native(bgra, dw, dh, ox, oy, seq, recv_time)
            else:
                image, dw, dh, ox, oy, seq, recv_time = ready
                self._present_image(image, dw, dh, ox, oy, seq, recv_time)
            presented = True
        recent_frame = (time.perf_counter() - self._diag_last_frame_at) < 0.5
        self._poll_after = self.win.after(2 if (presented or recent_frame) else 8, self._poll)

    def _diag_tick(self) -> None:
        if self._closed:
            return
        self._diag_after = None
        try:
            now = time.perf_counter()
            snapshot = {}
            if hasattr(self.client, "diag_snapshot"):
                try:
                    snapshot = self.client.diag_snapshot() or {}
                except Exception:
                    snapshot = {}
            recent_present = [t for t in self._diag_present_times if now - t <= 1.0]
            present_fps = len(recent_present)
            present_gaps_ms = [
                (recent_present[i] - recent_present[i - 1]) * 1000.0
                for i in range(1, len(recent_present))
            ]
            recent_lat_ms = [ms for t, ms in self._diag_present_latencies if now - t <= 1.0]
            present_lat_p50 = _diag_pct(recent_lat_ms, 0.5)
            present_lat_p95 = _diag_pct(recent_lat_ms, 0.95)
            present_lat_max = max(recent_lat_ms) if recent_lat_ms else 0.0
            poll_recent = [t for t in self._diag_poll_times if now - t <= 1.0]
            poll_gaps_ms = [
                (poll_recent[i] - poll_recent[i - 1]) * 1000.0
                for i in range(1, len(poll_recent))
            ]
            host_stats = snapshot.get("host_stats") or {}
            effective_fps = 0
            try:
                effective_fps = int(host_stats.get("effective_fps") or 0)
            except (TypeError, ValueError):
                effective_fps = 0
            try:
                host_encoded_fps = float(host_stats.get("encoded_fps") or host_stats.get("fps") or 0.0)
            except (TypeError, ValueError):
                host_encoded_fps = 0.0
            try:
                host_capture_fps = float(host_stats.get("capture_fps") or 0.0)
            except (TypeError, ValueError):
                host_capture_fps = 0.0
            self._net_effective_fps = effective_fps
            try:
                self._net_await_count = int(snapshot.get("await_keyframe_count") or 0)
            except (TypeError, ValueError):
                self._net_await_count = 0
            self._net_client_latency_ms = present_lat_p95
            decode_p50 = float(snapshot.get("decode_p50_ms") or 0.0)
            decode_p95 = float(snapshot.get("decode_p95_ms") or 0.0)
            input_rtt_p50 = float(snapshot.get("input_rtt_p50_ms") or 0.0)
            input_rtt_p95 = float(snapshot.get("input_rtt_p95_ms") or 0.0)
            net_oneway = (float(self._net_udp_rtt) / 2.0) if self._net_transport == "udp" else (float(self._latency_ms) / 2.0)
            e2e_est = float(self._net_capture_ms) + float(self._net_encode_ms) + net_oneway + decode_p50 + present_lat_p50
            self._net_decode_ms = decode_p50
            self._net_present_lat_ms = present_lat_p50
            self._net_input_rtt_ms = input_rtt_p50
            self._net_e2e_ms = e2e_est
            self._net_decode_backend = str(snapshot.get("decode_backend") or "")
            overflow = int(snapshot.get("overflow_count") or 0)
            await_count = int(snapshot.get("await_keyframe_count") or 0)
            overflow_recent = max(0, overflow - self._diag_prev_overflow)
            await_recent = max(0, await_count - self._diag_prev_await)
            self._diag_prev_overflow = overflow
            self._diag_prev_await = await_count
            awaiting = bool(snapshot.get("awaiting_keyframe"))
            verdict = "OK"
            if present_lat_p95 > 80.0:
                verdict = "CLIENT_LATENCY"
            elif overflow_recent > 3:
                verdict = "FRAME_DROP"
            elif awaiting or await_recent > 0:
                verdict = "KEYFRAME_WAIT"
            elif host_encoded_fps > 0 and host_encoded_fps < max(15, self._net_target_fps // 2):
                verdict = "HOST_LOW_FPS"
            payload = (
                f"{time.strftime('%Y-%m-%d %H:%M:%S')} verdict={verdict}"
                f" codec={snapshot.get('codec', '')} fps={snapshot.get('fps', '')}"
                f" recv_fps={float(snapshot.get('recv_fps') or 0):.1f}"
                f" present_fps={present_fps}"
                f" recv_gap_p50={float(snapshot.get('recv_gap_p50_ms') or 0):.1f}"
                f" recv_gap_p95={float(snapshot.get('recv_gap_p95_ms') or 0):.1f}"
                f" recv_gap_max={float(snapshot.get('recv_gap_max_ms') or 0):.1f}"
                f" present_gap_p50={_diag_pct(present_gaps_ms, 0.5):.1f}"
                f" present_gap_p95={_diag_pct(present_gaps_ms, 0.95):.1f}"
                f" present_gap_max={max(present_gaps_ms) if present_gaps_ms else 0.0:.1f}"
                f" present_lat_p50={present_lat_p50:.1f}"
                f" present_lat_p95={present_lat_p95:.1f}"
                f" present_lat_max={present_lat_max:.1f}"
                f" decode_p50={decode_p50:.1f}"
                f" decode_p95={decode_p95:.1f}"
                f" decode_hw={int(bool(snapshot.get('decode_hw')))}"
                f" decode_hw_fallback={int(bool(snapshot.get('decode_hw_fallback')))}"
                f" input_rtt_p50={input_rtt_p50:.1f}"
                f" input_rtt_p95={input_rtt_p95:.1f}"
                f" input_sent={snapshot.get('input_sent', 0)}"
                f" input_acks={snapshot.get('input_acks', 0)}"
                f" e2e_est_ms={e2e_est:.1f}"
                f" await_count={await_count}"
                f" await_recent={await_recent}"
                f" await_ms={float(snapshot.get('await_keyframe_ms') or 0):.0f}"
                f" awaiting_keyframe={int(awaiting)}"
                f" overflow={overflow}"
                f" overflow_recent={overflow_recent}"
                f" queue={snapshot.get('frame_queue', '')}"
                f" poll_p50={_diag_pct(poll_gaps_ms, 0.5):.1f}"
                f" poll_p95={_diag_pct(poll_gaps_ms, 0.95):.1f}"
                f" host_effective_fps={effective_fps}"
                f" host_encoded_fps={host_encoded_fps:.1f}"
                f" host_capture_fps={host_capture_fps:.1f}"
                f" host_target_fps={host_stats.get('target_fps', '')}"
                f" host_capture_backend={host_stats.get('capture_backend', '')}"
                f" host_capture_ms={float(host_stats.get('capture_ms') or 0):.1f}"
                f" host_encode_ms={float(host_stats.get('encode_ms') or 0):.1f}"
                f" host_input_apply_ms={float(host_stats.get('input_apply_ms') or 0):.1f}"
                f" host_input_queue_ms={float(host_stats.get('input_queue_ms') or 0):.1f}"
                f" host_rx_fps={float(host_stats.get('rx_fps') or 0):.1f}"
                f" host_rx_decode_ms={float(host_stats.get('rx_decode_ms') or 0):.1f}"
                f" host_rx_dropped={host_stats.get('rx_dropped', '')}"
                f" host_queue_dropped={host_stats.get('queue_dropped', '')}"
                f" host_keyframe_fallbacks={host_stats.get('keyframe_fallbacks', '')}"
                f" host_needs_keyframe={host_stats.get('needs_keyframe', '')}"
                f" window={self.canvas.winfo_width()}x{self.canvas.winfo_height()}"
                f" host_version={self._host_version or self.info.get('version', '')}"
                f" transport={snapshot.get('transport', 'tcp')}"
                f" decode_backend={snapshot.get('decode_backend', '')}"
                f" udp_rtt_ms={float(snapshot.get('udp_rtt_ms') or 0):.1f}"
                f" udp_loss={float(snapshot.get('udp_loss_rate') or 0):.3f}"
                f" udp_jitter_ms={float(snapshot.get('udp_jitter_ms') or 0):.1f}"
                f" udp_nacks={snapshot.get('udp_nacks_sent', 0)}"
                f" client_version={VERSION}"
            )
            log_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LanDesk" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "viewer_diag.log"
            try:
                if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
                    os.replace(log_path, log_path.with_name("viewer_diag.prev.log"))
            except OSError:
                pass
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(payload + "\n")
            self._diag_last_logged = now
        except Exception:
            pass
        finally:
            if not self._closed:
                try:
                    self._diag_after = self.win.after(1000, self._diag_tick)
                except tk.TclError:
                    self._diag_after = None

    def _handle_event(self, kind: str, *args) -> None:
        if kind == "stats":
            fps, kbps = args
            self._net_fps = float(fps)
            self._net_kbps = float(kbps)
            self.stats_label.configure(text=f"{fps:.0f} FPS · {kbps:.0f} KB/s")
            self._update_net_status()
            if hasattr(self.shell, "update_signal_bars"):
                self.shell.update_signal_bars()
        elif kind == "host_stats":
            payload = args[0] if args else {}
            if isinstance(payload, dict):
                encoder_name = str(payload.get("encoder_name") or "")
                if encoder_name:
                    self._net_encoder = encoder_name
                if payload.get("transport"):
                    self._net_transport = str(payload.get("transport"))
                try:
                    self._net_udp_rtt = float(payload.get("udp_rtt_ms") or 0.0)
                    self._net_udp_loss = float(payload.get("udp_loss_rate") or 0.0)
                except (TypeError, ValueError):
                    pass
                try:
                    self._net_target_fps = int(payload.get("target_fps") or self._net_target_fps)
                except (TypeError, ValueError):
                    pass
                try:
                    if payload.get("capture_fps") is not None:
                        self._net_capture_fps = float(payload.get("capture_fps") or 0.0)
                    if payload.get("encoded_fps") is not None:
                        self._net_encoded_fps = float(payload.get("encoded_fps") or 0.0)
                    if payload.get("capture_ms") is not None:
                        self._net_capture_ms = float(payload.get("capture_ms") or 0.0)
                    if payload.get("encode_ms") is not None:
                        self._net_encode_ms = float(payload.get("encode_ms") or 0.0)
                    if payload.get("input_apply_ms") is not None:
                        self._net_host_input_ms = float(payload.get("input_apply_ms") or 0.0)
                except (TypeError, ValueError):
                    pass
                try:
                    if payload.get("effective_fps") is not None:
                        self._net_effective_fps = int(payload.get("effective_fps") or 0)
                except (TypeError, ValueError):
                    pass
                host_version = str(payload.get("version") or "")
                if host_version and host_version != self._host_version:
                    self._host_version = host_version
                    self._update_mode_ui()
                capture_backend = str(payload.get("capture_backend") or "")
                if capture_backend and capture_backend != self._net_capture_backend:
                    self._net_capture_backend = capture_backend
                    if capture_backend == "dxgi":
                        self._net_capture_warning = ""
                        self._net_capture_backend_warned = False
                    else:
                        self._net_capture_warning = "兼容采集模式，可能卡顿/缺开始菜单"
                        self._net_capture_backend_warned = False
                if self._net_capture_warning and not self._net_capture_backend_warned:
                    self._net_capture_backend_warned = True
                    self._show_net_panel(8000)
                try:
                    self._net_dropped = int(payload.get("dropped") or 0)
                except (TypeError, ValueError):
                    self._net_dropped = 0
                if payload.get("quality"):
                    self._net_quality = normalize_quality(payload.get("quality"), self._net_quality)
                self._update_net_status()
                if hasattr(self.shell, "update_signal_bars"):
                    self.shell.update_signal_bars()
        elif kind == "toast":
            self._show_toast(str(args[0]))
        elif kind == "clipboard":
            text = str(args[0])
            if text == self._last_clipboard:
                return
            if set_clipboard_text(text):
                self._last_clipboard = text
                self._show_toast("已同步远端剪贴板，可直接在本机粘贴")
            else:
                self._show_toast("收到远端剪贴板，但写入本机剪贴板失败")
        elif kind == "clipboard_image":
            data = args[0] if args else b""
            if isinstance(data, (bytes, bytearray)) and set_clipboard_image(bytes(data)):
                self._show_toast("已同步远端图片剪贴板，可直接在本机粘贴")
            else:
                self._show_toast("收到远端图片剪贴板，但写入本机剪贴板失败")
        elif kind == "file":
            self._handle_file_event(str(args[0]), args[1] if len(args) > 1 else {})
        elif kind == "mode_changed":
            mode, reason = args
            self.mode = normalize_mode(mode)
            self.reason = str(reason or "")
            self._release_inputs()
            self._update_mode_ui()
            if self.mode == "view":
                self._show_toast(f"已切换为仅观看：{self.reason}" if self.reason else "已切换为仅观看模式")
        elif kind == "latency":
            self._latency_ms = float(args[0])
            self._update_latency_state()
            self._update_net_status()
            if hasattr(self.shell, "update_signal_bars"):
                self.shell.update_signal_bars()
        elif kind == "cursor_state":
            visible = bool(args[0]) if args else True
            relative = bool(args[1]) if len(args) > 1 else (not visible)
            self._set_cursor_state(visible, relative)
        elif kind == "game_mode_changed":
            self._apply_game_mode_payload(args[0] if args else {})
        elif kind == "chat":
            self._append_chat(args[0] if args else {})
        elif kind == "annotation":
            self._draw_annotation(args[0] if args else {})
        elif kind == "terminal":
            self._append_terminal(args[0] if args else {})
        elif kind == "power":
            payload = args[0] if args else {}
            action_names = {"lock": "锁定", "reboot": "重启", "shutdown": "关闭", "sleep": "睡眠", "logoff": "注销"}
            action = action_names.get(str(payload.get("action", "")), str(payload.get("action", "")))
            self._show_toast(f"电源操作（{action}）：{'成功' if payload.get('ok') else '失败'}")
        elif kind == "wol":
            payload = args[0] if args else {}
            self._show_toast(f"网络唤醒包：{'已发送' if payload.get('ok') else '发送失败'}")
        elif kind == "video_changed":
            payload = args[0] if args else {}
            if isinstance(payload, dict):
                self.codec = str(payload.get("codec") or self.codec)
                self.quality = normalize_quality(payload.get("quality"), self.quality)
                self._net_quality = self.quality
                self.resolution = str(payload.get("resolution") or self.resolution)
                self.color_mode = str(payload.get("color_mode") or self.color_mode)
                self.hardware = bool(payload.get("hardware", self.hardware))
                if "bitrate_kbps" in payload:
                    try:
                        self.bitrate_kbps = max(0, int(payload.get("bitrate_kbps") or 0))
                    except (TypeError, ValueError):
                        pass
                if "custom_crf" in payload:
                    try:
                        self.custom_crf = max(12, min(40, int(payload.get("custom_crf") or 20)))
                    except (TypeError, ValueError):
                        pass
                self.quality_var.set(_QUALITY_SHORT.get(self.quality, self.quality))
                self._show_toast(
                    "画质已切换："
                    + " / ".join((
                        _CODEC_SHORT.get(self.codec, self.codec),
                        _QUALITY_SHORT.get(self.quality, self.quality),
                        _RESOLUTION_SHORT.get(self.resolution, self.resolution),
                        _COLOR_SHORT.get(self.color_mode, self.color_mode),
                    ))
                )
        elif kind == "monitor_changed":
            self.monitor = int(args[0]) if args else 0
            self.monitor_var.set(str(self.monitor + 1))
            host_monitors = getattr(self.client, "host_monitors", None)
            if isinstance(host_monitors, list) and host_monitors:
                self.monitors = host_monitors
            status = getattr(self.client, "host_virtual_display", None)
            if isinstance(status, dict) and status:
                self._virtual_available = bool(status.get("available"))
                self._virtual_active = bool(status.get("active"))
            ok = bool(getattr(self.client, "host_virtual_ok", True))
            message = str(getattr(self.client, "host_virtual_message", "") or "")
            if ok:
                self._show_toast(f"已切换显示器 {self.monitor + 1}")
            else:
                self._show_toast(message or "虚拟显示器切换失败")
            try:
                self._refresh_control_center()
            except Exception:
                pass
            if hasattr(self.shell, "refresh_top_controls"):
                try:
                    self.shell.refresh_top_controls()
                except Exception:
                    pass
        elif kind == "audio_changed":
            self.audio_enabled = bool(args[0]) if args else False
            self._refresh_audio_buttons()
        elif kind == "mic_changed":
            self.mic_enabled = bool(args[0]) if args else False
            self._refresh_audio_buttons()
        elif kind == "file_list":
            self._show_file_list(args[0] if args else {})
        elif kind == "approval_pending":
            self._show_toast(str(args[0]) if args else "等待被控端批准连接")
        elif kind == "closed":
            message = str(args[0]) if args else "与远端的连接已断开"
            if not self._closing:
                self._closing = True
                try:
                    messagebox.showinfo("连接已断开", message, parent=self.top)
                except tk.TclError:
                    pass
                self._destroy()

    def _handle_file_event(self, event: str, payload: dict) -> None:
        if not isinstance(payload, dict):
            payload = {}
        name = str(payload.get("name") or "")
        index = int(payload.get("index") or 0)
        total = int(payload.get("total") or 0)
        if event == "started":
            self._set_status(f"正在发送 {index}/{total}：{name}", T.ACCENT)
        elif event == "progress":
            sent = int(payload.get("sent") or 0)
            size = int(payload.get("size") or 0)
            percent = int(sent * 100 / size) if size > 0 else 0
            self._set_status(
                f"正在发送 {index}/{total}：{name} · {percent}% ({_format_size(sent)}/{_format_size(size)})",
                T.ACCENT,
            )
        elif event == "done":
            self._set_status(f"已发送 {index}/{total}：{name}", T.GREEN)
        elif event == "error":
            message = str(payload.get("message") or "发送失败")
            self._show_toast(f"文件发送失败：{name} {message}".strip())
        elif event == "batch_done":
            count = int(payload.get("count") or 0)
            total_size = int(payload.get("total_size") or 0)
            if count > 0:
                self._show_toast(f"已发送 {count} 个文件到远端（{_format_size(total_size)}）")
        elif event == "download_started":
            self._set_status(f"正在下载：{name}", T.ACCENT)
        elif event == "download_done":
            self._set_status(f"已下载：{name} → {payload.get('path', '')}", T.GREEN)

    def _poll_clipboard(self) -> None:
        self._clipboard_after = None
        if self._closed:
            return
        try:
            text = get_clipboard_text()
        except Exception:
            text = ""
        if text != self._last_clipboard:
            self._last_clipboard = text
            if text and self.mode == "control":
                self.client.send_clipboard(text)
                self._show_toast("已同步本机剪贴板到远端")
        self._clipboard_tick += 1
        if self.mode == "control" and self._clipboard_tick % 8 == 0:
            try:
                image = get_clipboard_image()
            except Exception:
                image = None
            if image and image != self._last_clipboard_image:
                self._last_clipboard_image = image
                if hasattr(self.client, "send_clipboard_image"):
                    self.client.send_clipboard_image(image)
                    self._show_toast("已同步本机图片剪贴板到远端")
        self._clipboard_after = self.win.after(500, self._poll_clipboard)

    # --------------------------------------------------------------- rendering
    def _sync_display_size(self) -> None:
        if self._closed:
            return
        try:
            cw = self.canvas.winfo_width()
            ch = self.canvas.winfo_height()
            if cw > 1 and ch > 1:
                self.client.set_display_size(cw, ch, bool(self._fullscreen))
        except Exception:
            pass

    def _on_canvas_configure(self, _event=None) -> None:
        if self._closed:
            return
        if hasattr(self, "_sync_native_video"):
            self._sync_native_video()
        if getattr(self.shell, "_moving", False) or getattr(self.shell, "_resizing", False):
            return
        self._sync_display_size()
        self._place_net_panel()
        if self._last_jpeg is None:
            self._draw_placeholder()
            return
        if self._resize_after is not None:
            try:
                self.win.after_cancel(self._resize_after)
            except tk.TclError:
                pass
        self._resize_after = self.win.after(60, self._rerender_last)

    def _rerender_last(self) -> None:
        self._resize_after = None
        if not self._closed and self._last_jpeg is not None and self.canvas.winfo_width() > 1:
            # Decode and any required scaling run on the render worker, never
            # on the Tk main thread.
            self._submit_render(self._last_jpeg, 0, 0.0)

    def _draw_placeholder(self) -> None:
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        self.canvas.delete("placeholder")
        self.canvas.create_text(
            cw // 2,
            ch // 2,
            text="正在等待远端画面…",
            fill="#64748B",
            font=T.font(12),
            tags="placeholder",
        )
        self._placeholder_visible = True

    def _decode_frame(self, payload):
        array = payload.array if hasattr(payload, "array") else payload
        if hasattr(array, "shape"):
            if getattr(array, "ndim", 0) == 3 and array.shape[2] == 4:
                if getattr(payload, "format", "") == "bgra":
                    array = array[:, :, [2, 1, 0]]
                else:
                    array = array[:, :, :3]
            return Image.fromarray(array)
        if isinstance(payload, Image.Image):
            return payload.convert("RGB")
        if payload is self._decoded_payload and self._decoded_image is not None:
            return self._decoded_image
        try:
            image = Image.open(io.BytesIO(payload)).convert("RGB")
        except Exception:
            return None
        self._decoded_payload = payload
        self._decoded_image = image
        return image

    def _render_jpeg(self, jpeg) -> None:
        image = self._decode_frame(jpeg)
        if image is None:
            return
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        iw, ih = image.size
        if iw <= 0 or ih <= 0:
            return
        geo = compute_render_geometry(iw, ih, cw, ch, self._fullscreen)
        if geo.scale_mode != SCALE_NONE:
            resample = Image.Resampling.NEAREST if geo.scale_mode == SCALE_NEAREST else Image.Resampling.LANCZOS
            image = image.resize((geo.dw, geo.dh), resample)
        self._present_image(image, geo.dw, geo.dh, geo.ox, geo.oy)

    # ------------------------------------------------------------------ input
    def _norm(self, event) -> Optional[tuple[float, float]]:
        if self._display_rect is None:
            return None
        ox, oy, dw, dh = self._display_rect
        nx = (event.x - ox) / float(dw)
        ny = (event.y - oy) / float(dh)
        if not self._fullscreen and (nx < 0.0 or nx > 1.0 or ny < 0.0 or ny > 1.0):
            return None
        return clamp01(nx), clamp01(ny)

    def _norm_clamped(self, event) -> Optional[tuple[float, float]]:
        if self._display_rect is None:
            return None
        ox, oy, dw, dh = self._display_rect
        nx = (event.x - ox) / float(dw)
        ny = (event.y - oy) / float(dh)
        return clamp01(nx), clamp01(ny)

    def _on_canvas_enter(self, event) -> None:
        self._pointer_inside = True
        self._apply_canvas_cursor()
        if not self._input_allowed():
            return
        if self._cursor_relative:
            self._relative_center = None
            self._recenter_pointer()
            return
        self._last_move_sent = (None, None)

    def _on_canvas_leave(self, event) -> None:
        self._pointer_inside = False
        self._apply_canvas_cursor()
        if self._cursor_relative:
            self._relative_center = None

    def _on_mouse_move(self, event) -> None:
        if self._annotating:
            norm = self._norm(event)
            if norm is None:
                return
            self._annotation_points.append([norm[0], norm[1]])
            self._draw_annotation()
            return
        if not self._input_allowed():
            return
        if self._cursor_relative:
            if self._relative_center is None:
                self._recenter_pointer()
                return
            cx, cy = self._relative_center
            dx = event.x - cx
            dy = event.y - cy
            if dx == 0 and dy == 0:
                return
            self.client.send_mouse_move_relative(dx, dy)
            self._recenter_pointer()
            return
        norm = self._norm(event)
        if norm is None:
            return
        if norm == self._last_move_sent:
            return
        self._last_move_sent = norm
        self._last_norm = norm
        self.client.send_mouse_move(*norm)

    def _on_mouse_down(self, event, button: str) -> str:
        self._focus_canvas()
        if self._annotating and button == "left":
            norm = self._norm(event)
            if norm is not None:
                self._annotation_points = [[norm[0], norm[1]]]
                self._draw_annotation()
            return "break"
        if not self._input_allowed():
            return "break"
        if self._cursor_relative:
            self._buttons_down.add(button)
            self.client.send_mouse_button_relative("down", button)
            return "break"
        norm = self._norm(event)
        if norm is None:
            return "break"
        self._last_norm = norm
        self._last_move_sent = norm
        self._buttons_down.add(button)
        self.client.send_mouse_button("down", button, *norm)
        return "break"

    def _on_mouse_up(self, event, button: str) -> str:
        if self._annotating and button == "left":
            if len(self._annotation_points) >= 2:
                self.client.send_annotation({"points": list(self._annotation_points), "color": "#ff3b30"})
            self._annotation_points = []
            self._draw_annotation()
            return "break"
        if not self._input_allowed():
            return "break"
        if self._cursor_relative:
            if button in self._buttons_down:
                self._buttons_down.discard(button)
                self.client.send_mouse_button_relative("up", button)
            return "break"
        norm = self._norm(event) or self._last_norm
        self._last_norm = norm
        if button in self._buttons_down:
            self._buttons_down.discard(button)
            self.client.send_mouse_button("up", button, *norm)
        return "break"

    def _on_wheel(self, event) -> str:
        if not self._input_allowed():
            return "break"
        delta = int(event.delta)
        if delta == 0:
            return "break"
        if abs(delta) < 120:
            delta = 120 if delta > 0 else -120
        self.client.send_wheel(delta)
        return "break"

    def _on_key_press(self, event) -> str:
        if not self._fullscreen:
            state = int(getattr(event, "state", 0) or 0)
            ctrl = bool(state & 0x4)
            alt = bool(state & 0x20000) or bool(state & 0x8)
            keysym = str(getattr(event, "keysym", "") or "").lower()
            if ctrl and alt and keysym == "f":
                self._toggle_fullscreen()
                return "break"
            if ctrl and alt and keysym in ("left", "kp_left"):
                if hasattr(self.shell, "_on_display_tab_click"):
                    self.shell._on_display_tab_click()
                return "break"
        if self._shortcuts_enabled and not self._fullscreen:
            if self._match_shortcut(event, self._shortcut_menu):
                self._open_menu_from_shortcut()
                return "break"
            if self._match_shortcut(event, self._shortcut_disconnect):
                self.close()
                return "break"
        if not self._input_allowed():
            return "break"
        keysym = event.keysym
        ch = event.char
        printable = bool(ch and len(ch) == 1 and ch.isprintable() and ch not in ("\r", "\n", "\t"))
        if keysym in self._pressed_keys:
            key = self._pressed_keys[keysym]
            if key is None:
                if printable:
                    self.client.send_text(ch)
            elif key and key not in _MODIFIER_KEYS:
                self.client.send_key("down", key)
            return "break"
        key = tk_keysym_to_key(keysym)
        shortcut = bool(self._fs_hook_down) or any(
            self._pressed_keys.get(name) in ("lctrl", "rctrl", "lalt", "ralt", "lwin", "rwin")
            for name in self._pressed_keys
        )
        if printable and not shortcut and not keysym.startswith("KP_"):
            self._pressed_keys[keysym] = None
            self.client.send_text(ch)
            return "break"
        if key is not None:
            self._pressed_keys[keysym] = key
            self.client.send_key("down", key)
            return "break"
        if printable:
            self._pressed_keys[keysym] = None
            self.client.send_text(ch)
        return "break"

    def _on_key_release(self, event) -> str:
        if not self._input_allowed():
            return "break"
        keysym = event.keysym
        if keysym in self._pressed_keys:
            key = self._pressed_keys.pop(keysym)
            if key:
                self.client.send_key("up", key)
        return "break"

    def _release_inputs(self) -> None:
        self._release_fs_hook_keys()
        if self.mode == "control":
            for key in list(self._pressed_keys.values()):
                if key:
                    self.client.send_key("up", key)
            for button in list(self._buttons_down):
                if self._cursor_relative:
                    self.client.send_mouse_button_relative("up", button)
                else:
                    self.client.send_mouse_button("up", button, *self._last_norm)
        self._pressed_keys.clear()
        self._buttons_down.clear()

    # --------------------------------------------------------------- toolbar
    def _on_fps_change(self, value=None) -> None:
        try:
            fps = int(value if value is not None else self.fps_var.get())
        except (TypeError, ValueError):
            return
        if fps not in FPS_OPTIONS:
            return
        self.fps = fps
        self._net_target_fps = fps
        self.fps_var.set(str(fps))
        if hasattr(self.client, "set_fps"):
            self.client.set_fps(fps)
        try:
            if hasattr(self.app, "cfg"):
                self.app.cfg["last_fps"] = fps
                save_config(self.app.cfg)
        except Exception:
            pass
        self._show_toast(f"已请求 {fps} FPS")
        self._refresh_control_center()
        self._focus_canvas()

    def _send_win(self) -> None:
        if self._input_allowed():
            self.client.send_key("tap", "win")
        self._focus_canvas()

    def _send_alt_tab(self) -> None:
        if self._input_allowed():
            self.client.send_combo(["alt", "tab"])
        self._focus_canvas()

    def _send_taskmgr(self) -> None:
        if self._input_allowed():
            self.client.send_combo(["ctrl", "shift", "esc"])
        self._focus_canvas()

    def _send_text(self) -> None:
        if not self._input_allowed():
            return
        text = simpledialog.askstring("发送文字", "输入要发送到远端的文字（支持中文、英文和符号）：", parent=self.top)
        if text:
            self.client.send_text(text)
            self._show_toast("已发送文字到远端")
        self._focus_canvas()

    def _send_files(self) -> None:
        if not self._input_allowed():
            return
        paths = filedialog.askopenfilenames(title="选择要发送到远端的文件", parent=self.top)
        if paths:
            if self.client.send_files(list(paths)):
                self._set_status(f"正在发送 {len(paths)} 个文件到远端…", T.ACCENT)
        self._focus_canvas()

    def _input_allowed(self) -> bool:
        if self.mode != "control":
            return False
        if self._input_blocked:
            return False
        return True

    def _update_latency_state(self) -> None:
        threshold = self._high_latency_threshold
        blocked = bool(threshold and self._latency_ms > threshold)
        if blocked != self._input_blocked:
            self._input_blocked = blocked
            if blocked:
                self._show_toast(f"网络延迟 {self._latency_ms:.0f} ms，已临时屏蔽输入")
            else:
                self._show_toast("网络延迟恢复，输入已恢复")

    def _on_monitor_change(self, value=None) -> None:
        try:
            monitor = int(str(value if value is not None else self.monitor_var.get())) - 1
        except (TypeError, ValueError):
            return
        monitor = max(0, monitor)
        self.monitor = monitor
        self.monitor_var.set(str(monitor + 1))
        if hasattr(self.client, "set_monitor"):
            self.client.set_monitor(monitor)
        self._show_toast(f"已请求显示器 {monitor + 1}")
        self._refresh_control_center()
        self._focus_canvas()

    def _on_quality_change(self, value=None) -> None:
        label = str(value if value is not None else self.quality_var.get())
        quality = normalize_quality(_QUALITY_SHORT_REV.get(label, label), self.quality)
        if quality == "custom":
            self.quality = "custom"
            self.quality_var.set(_QUALITY_SHORT["custom"])
            self._open_custom_quality_dialog()
            return
        self.quality = quality
        self._net_quality = quality
        self.quality_var.set(_QUALITY_SHORT.get(quality, quality))
        if hasattr(self.client, "set_video"):
            self.client.set_video(quality=quality)
        self._show_toast(f"已切换画质：{_QUALITY_SHORT.get(quality, quality)}（{QUALITY_LABELS.get(quality, '')}）")
        self._refresh_control_center()
        self._focus_canvas()

    def _open_custom_quality_dialog(self) -> None:
        win = tk.Toplevel(self.top)
        win.title("自定义画质") 
        win.configure(bg=T.BG)
        win.geometry("620x680")
        win.minsize(560, 520)
        outer = tk.Frame(win, bg=T.CARD)
        outer.pack(fill="both", expand=True, padx=12, pady=12)
        scroll = T.ScrollableFrame(outer, bg=T.CARD)
        scroll.pack(fill="both", expand=True)
        body = scroll.body

        def field(title, desc, widget):
            row = tk.Frame(body, bg=T.CARD)
            row.pack(fill="x", padx=16, pady=(10, 0))
            T.make_label(row, title, size=10, weight="bold").pack(anchor="w")
            widget.pack(fill="x", pady=(4, 0), ipady=4)
            T.make_label(row, desc, size=9, fg=T.MUTED, wraplength=540, justify="left").pack(anchor="w", pady=(3, 0))

        T.make_label(body, "自定义画质", size=13, weight="bold").pack(anchor="w", padx=16, pady=(14, 2))
        T.make_label(body, "自己选择精细度、码率、分辨率、编码、色彩和刷新率；数值越高画面越清晰，但越吃网络和性能。", size=9, fg=T.MUTED, wraplength=540, justify="left").pack(anchor="w", padx=16)
        crf_var = tk.StringVar(value=str(self.custom_crf))
        field("画质精细度（12–40）", "数值越小画面越清晰、码率越高；数值越大越省流量但画面越糊。推荐 18–24。", T.make_entry(body, crf_var, width=12))
        bitrate_var = tk.StringVar(value=str(self.bitrate_kbps))
        field("码率上限（千比特/秒，0=自动）", "限制每秒传输的数据量；数值越小越省流量但画面越糊，数值越大越清晰但越吃网络。", T.make_entry(body, bitrate_var, width=12))
        resolution_var = tk.StringVar(value=_RESOLUTION_SHORT.get(self.resolution, "原始"))
        field("分辨率", "原始分辨率跟随被控电脑；分辨率越高画面越清晰但越吃带宽和性能；网络差时选高清或标清更流畅。", T.make_option(body, resolution_var, [_RESOLUTION_SHORT[r] for r in RESOLUTION_PRESETS], width=20))
        codec_var = tk.StringVar(value=_CODEC_SHORT.get(self.codec, "标准"))
        field("视频编码", "标准视频编码兼容性最好、最流畅；高效视频编码更省带宽、画质更好；新一代视频编码压缩率最高但更吃性能；图片编码兼容性兜底。", T.make_option(body, codec_var, [_CODEC_SHORT[c] for c in ("h264", "hevc", "av1", "jpeg")], width=20))
        color_var = tk.StringVar(value=_COLOR_SHORT.get(self.color_mode, "标准色彩"))
        field("色彩模式", "标准色彩 4:2:0 省带宽、颜色稍淡；全色彩 4:4:4 颜色更鲜艳、文字边缘更清晰，但带宽更高。", T.make_option(body, color_var, [_COLOR_SHORT[c] for c in ("420", "444")], width=20))
        fps_var = tk.StringVar(value=str(self.fps))
        field("刷新率（FPS）", "数值越高画面越流畅、鼠标越跟手，但越吃网络和性能；网络差时选 60 更稳。", T.make_option(body, fps_var, [str(v) for v in FPS_OPTIONS], width=10))
        hw_var = tk.BooleanVar(value=bool(self.hardware))
        hw_row = tk.Frame(body, bg=T.CARD)
        hw_row.pack(fill="x", padx=16, pady=(12, 0))
        hw_left = tk.Frame(hw_row, bg=T.CARD)
        hw_left.pack(side="left", fill="x", expand=True)
        T.make_label(hw_left, "启用硬件编码", size=10, weight="bold").pack(anchor="w")
        T.make_label(hw_left, "开启后优先使用显卡硬件编码，画面更流畅、处理器占用更低；显卡不支持时自动回退软件编码。", size=9, fg=T.MUTED, wraplength=460, justify="left").pack(anchor="w", pady=(2, 0))
        T.ToggleSwitch(hw_row, hw_var, bg=T.CARD).pack(side="right", anchor="n", padx=(8, 0))

        footer = tk.Frame(win, bg=T.BG)
        footer.pack(fill="x", padx=12, pady=(0, 12))
        def apply():
            def as_int(value, default=0):
                try:
                    return max(0, int(str(value).strip() or default))
                except ValueError:
                    return default
            crf = max(12, min(40, as_int(crf_var.get(), 20) or 20))
            bitrate = as_int(bitrate_var.get(), 0)
            resolution = _RESOLUTION_SHORT_REV.get(resolution_var.get(), self.resolution)
            codec = _CODEC_SHORT_REV.get(codec_var.get(), self.codec)
            color_mode = _COLOR_SHORT_REV.get(color_var.get(), self.color_mode)
            fps = normalize_fps(fps_var.get(), self.fps)
            hardware = bool(hw_var.get())
            self.custom_crf = crf
            self.bitrate_kbps = bitrate
            self.resolution = resolution
            self.codec = codec
            self.color_mode = color_mode
            self.fps = fps
            self.hardware = hardware
            self.quality = "custom"
            self.quality_var.set(_QUALITY_SHORT["custom"])
            if hasattr(self.client, "set_video"):
                self.client.set_video(quality="custom", custom_crf=crf, bitrate_kbps=bitrate, resolution=resolution, codec=codec, color_mode=color_mode, hardware=hardware)
            if hasattr(self.client, "set_fps"):
                self.client.set_fps(fps)
            try:
                cfg = self.app.cfg
                cfg.update({"custom_crf": crf, "bitrate_kbps": bitrate, "resolution": resolution, "codec": codec, "color_mode": color_mode, "color_mode_explicit": True, "hardware": hardware, "last_fps": fps})
                save_config(cfg)
            except Exception:
                pass
            self._show_toast(f"已应用自定义画质：精细度 {crf} · 码率 {bitrate or '自动'} · {_RESOLUTION_SHORT.get(resolution, resolution)} · {_CODEC_SHORT.get(codec, codec)} · {_COLOR_SHORT.get(color_mode, color_mode)} · {fps} FPS")
            self._refresh_control_center()
            win.destroy()
            self._focus_canvas()
        T.make_button(footer, "取消", win.destroy, kind="ghost").pack(side="right")
        T.make_button(footer, "应用", apply, kind="primary").pack(side="right", padx=(0, 8))

    def _set_resolution(self, resolution: str) -> None:
        self.resolution = normalize_resolution(resolution, self.resolution)
        if hasattr(self.client, "set_video"):
            self.client.set_video(resolution=self.resolution)
        self._show_toast(f"已请求分辨率：{_RESOLUTION_SHORT.get(self.resolution, self.resolution)}")
        self._refresh_control_center()
        self._focus_canvas()

    def _set_codec(self, codec: str) -> None:
        self.codec = normalize_codec(codec, self.codec)
        if hasattr(self.client, "set_video"):
            self.client.set_video(codec=self.codec)
        self._show_toast(f"已请求编码：{_CODEC_SHORT.get(self.codec, self.codec)}")
        self._refresh_control_center()
        self._focus_canvas()

    def _set_color_mode(self, mode: str) -> None:
        self.color_mode = normalize_color_mode(mode, self.color_mode)
        if hasattr(self.client, "set_video"):
            self.client.set_video(color_mode=self.color_mode)
        try:
            if hasattr(self.app, "cfg"):
                self.app.cfg["color_mode"] = self.color_mode
                self.app.cfg["color_mode_explicit"] = True
                save_config(self.app.cfg)
        except Exception:
            pass
        self._show_toast(f"已请求色彩：{_COLOR_SHORT.get(self.color_mode, self.color_mode)}")
        self._refresh_control_center()
        self._focus_canvas()

    def _toggle_hardware(self) -> None:
        self.hardware = not self.hardware
        if hasattr(self.client, "set_video"):
            self.client.set_video(hardware=self.hardware)
        self._show_toast("硬件编码已开启" if self.hardware else "硬件编码已关闭")
        self._refresh_control_center()
        self._focus_canvas()

    def _toggle_audio(self) -> None:
        self.audio_enabled = not self.audio_enabled
        if hasattr(self.client, "set_audio"):
            self.client.set_audio(self.audio_enabled)
        self._refresh_audio_buttons()
        self._show_toast("远程音频已开启" if self.audio_enabled else "远程音频已关闭")
        self._focus_canvas()

    def _toggle_mic(self) -> None:
        if self.mode != "control":
            self._show_toast("仅观看模式无法使用麦克风")
            return
        self.mic_enabled = not self.mic_enabled
        if hasattr(self.client, "set_mic"):
            self.client.set_mic(self.mic_enabled)
        self._refresh_audio_buttons()
        self._show_toast("本机麦克风已开启" if self.mic_enabled else "本机麦克风已关闭")
        self._focus_canvas()

    def _open_chat(self) -> None:
        if self._chat_window is not None:
            try:
                self._chat_window.lift()
            except tk.TclError:
                pass
            return
        win = tk.Toplevel(self.top)
        win.title(f"聊天 · {self.host_name}")
        win.configure(bg=T.BG)
        win.geometry("420x360")
        win.protocol("WM_DELETE_WINDOW", self._close_chat)
        text = tk.Text(win, bg=T.FIELD, fg=T.TEXT, insertbackground=T.TEXT, relief="flat", font=T.font(9), wrap="word")
        text.pack(fill="both", expand=True, padx=10, pady=(10, 6))
        text.configure(state="disabled")
        entry = tk.Entry(win, bg=T.FIELD, fg=T.TEXT, insertbackground=T.TEXT, relief="flat", font=T.font(10))
        entry.pack(fill="x", padx=10, pady=(0, 10), ipady=6)
        def send(_event=None):
            value = entry.get().strip()
            if value and hasattr(self.client, "send_chat"):
                self.client.send_chat(value)
                entry.delete(0, tk.END)
        entry.bind("<Return>", send)
        self._chat_window = win
        self._chat_text = text
        self._chat_entry = entry

    def _close_chat(self) -> None:
        if self._chat_window is not None:
            try:
                self._chat_window.destroy()
            except tk.TclError:
                pass
        self._chat_window = None
        self._chat_text = None

    def _append_chat(self, payload: dict) -> None:
        if self._chat_window is None:
            self._open_chat()
        if self._chat_text is None:
            return
        try:
            self._chat_text.configure(state="normal")
            self._chat_text.insert(tk.END, f"{payload.get('from', '远端')}: {payload.get('text', '')}\n")
            self._chat_text.see(tk.END)
            self._chat_text.configure(state="disabled")
        except tk.TclError:
            pass

    def _open_terminal(self) -> None:
        if self.mode != "control":
            self._show_toast("仅观看模式无法使用终端")
            return
        if self._terminal_window is not None:
            try:
                self._terminal_window.lift()
            except tk.TclError:
                pass
            return
        win = tk.Toplevel(self.top)
        win.title(f"命令提示符 · {self.host_name}")
        win.configure(bg=T.BG)
        win.geometry("620x420")
        win.protocol("WM_DELETE_WINDOW", self._close_terminal)
        output = tk.Text(win, bg="#020617", fg="#E2E8F0", insertbackground="#E2E8F0", relief="flat", font=("Consolas", 10), wrap="word")
        output.pack(fill="both", expand=True, padx=10, pady=(10, 6))
        output.configure(state="disabled")
        entry = tk.Entry(win, bg=T.FIELD, fg=T.TEXT, insertbackground=T.TEXT, relief="flat", font=("Consolas", 10))
        entry.pack(fill="x", padx=10, pady=(0, 10), ipady=6)
        def send(_event=None):
            value = entry.get().strip()
            if value and hasattr(self.client, "send_terminal"):
                self._terminal_request_id += 1
                self.client.send_terminal(value, request_id=self._terminal_request_id)
                self._append_terminal({"command": value, "output": "…", "ok": True})
                entry.delete(0, tk.END)
        entry.bind("<Return>", send)
        self._terminal_window = win
        self._terminal_output = output
        self._terminal_entry = entry

    def _close_terminal(self) -> None:
        if self._terminal_window is not None:
            try:
                self._terminal_window.destroy()
            except tk.TclError:
                pass
        self._terminal_window = None
        self._terminal_output = None
        self._terminal_entry = None

    def _append_terminal(self, payload: dict) -> None:
        if self._terminal_output is None:
            return
        try:
            self._terminal_output.configure(state="normal")
            command = payload.get("command") or ""
            output = payload.get("output") or payload.get("error") or ""
            self._terminal_output.insert(tk.END, f"> {command}\n{output}\n")
            self._terminal_output.see(tk.END)
            self._terminal_output.configure(state="disabled")
        except tk.TclError:
            pass

    def _open_file_list(self) -> None:
        if self.mode != "control":
            self._show_toast("仅观看模式无法浏览远端文件")
            return
        if self._file_list_window is not None:
            try:
                self._file_list_window.lift()
            except tk.TclError:
                pass
            return
        win = tk.Toplevel(self.top)
        win.title(f"远端文件 · {self.host_name}")
        win.configure(bg=T.BG)
        win.geometry("620x460")
        win.protocol("WM_DELETE_WINDOW", self._close_file_list)
        path_label = tk.Label(win, text="", bg=T.BG, fg=T.MUTED, anchor="w", font=T.font(9))
        path_label.pack(fill="x", padx=10, pady=(8, 4))
        box = tk.Listbox(win, bg=T.FIELD, fg=T.TEXT, selectbackground=T.ACCENT_DARK, selectforeground=T.WHITE, relief="flat", font=T.font(9))
        box.pack(fill="both", expand=True, padx=10, pady=4)
        buttons = tk.Frame(win, bg=T.BG)
        buttons.pack(fill="x", padx=10, pady=(4, 10))
        def refresh():
            if hasattr(self.client, "list_files"):
                self.client.list_files(self._file_list_path)
        def open_selected(_event=None):
            selection = box.curselection()
            if not selection:
                return
            entry = self._file_list_entries[selection[0]]
            if entry.get("is_dir"):
                self._file_list_path = entry.get("path", "")
                refresh()
            else:
                if hasattr(self.client, "download_file"):
                    self.client.download_file(entry.get("path", ""))
                    self._show_toast(f"开始下载：{entry.get('name', '')}")
        def download_selected():
            selection = box.curselection()
            if not selection:
                return
            entry = self._file_list_entries[selection[0]]
            if not entry.get("is_dir") and hasattr(self.client, "download_file"):
                self.client.download_file(entry.get("path", ""))
                self._show_toast(f"开始下载：{entry.get('name', '')}")
        box.bind("<Double-Button-1>", open_selected)
        T.make_button(buttons, "刷新", refresh, kind="secondary", small=True).pack(side="left")
        T.make_button(buttons, "下载所选", download_selected, kind="primary", small=True).pack(side="left", padx=(6, 0))
        T.make_button(buttons, "关闭", self._close_file_list, kind="ghost", small=True).pack(side="right")
        self._file_list_window = win
        self._file_list_box = box
        self._file_list_path_label = path_label
        self._file_list_path = ""
        refresh()

    def _close_file_list(self) -> None:
        if self._file_list_window is not None:
            try:
                self._file_list_window.destroy()
            except tk.TclError:
                pass
        self._file_list_window = None
        self._file_list_box = None

    def _show_file_list(self, payload: dict) -> None:
        if self._file_list_box is None:
            return
        self._file_list_path = str(payload.get("path") or self._file_list_path)
        try:
            self._file_list_path_label.configure(text=self._file_list_path)
            self._file_list_box.delete(0, tk.END)
            self._file_list_entries = payload.get("entries") if isinstance(payload.get("entries"), list) else []
            for entry in self._file_list_entries:
                prefix = "[目录] " if entry.get("is_dir") else ""
                size = "" if entry.get("is_dir") else f"  ·  {_format_size(int(entry.get('size') or 0))}"
                self._file_list_box.insert(tk.END, f"{prefix}{entry.get('name', '')}{size}")
            if payload.get("error"):
                self._file_list_box.insert(tk.END, f"错误：{payload.get('error')}")
        except tk.TclError:
            pass

    def _send_clipboard_image(self) -> None:
        if self.mode != "control":
            self._show_toast("仅观看模式无法发送剪贴板")
            return
        data = get_clipboard_image()
        if not data:
            self._show_toast("本机剪贴板没有图片")
            return
        if hasattr(self.client, "send_clipboard_image"):
            self.client.send_clipboard_image(data)
            self._show_toast("已发送图片剪贴板到远端")
        self._focus_canvas()

    def _toggle_annotation(self) -> None:
        if self.mode != "control":
            self._show_toast("仅观看模式无法批注")
            return
        self._annotating = not self._annotating
        self._apply_canvas_cursor()
        self._show_toast("批注已开启：在画面上拖动绘制" if self._annotating else "批注已关闭")
        self._refresh_control_center()
        self._focus_canvas()

    def _draw_annotation(self, payload: Optional[dict] = None) -> None:
        rect = self._display_rect
        if rect is None:
            return
        ox, oy, dw, dh = rect
        if payload is None:
            points = self._annotation_points
            color = "#ff3b30"
            try:
                self.canvas.delete("annotation")
            except tk.TclError:
                pass
        else:
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, dict):
                return
            points = data.get("points")
            color = str(data.get("color") or "#ff3b30")
        if not isinstance(points, list) or len(points) < 2:
            return
        coords = []
        for point in points:
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                coords.extend([ox + float(point[0]) * dw, oy + float(point[1]) * dh])
        if len(coords) >= 4:
            try:
                self.canvas.create_line(*coords, fill=color, width=3, tags="annotation", capstyle="round", smooth=True)
            except tk.TclError:
                pass

    def _toggle_recording(self) -> None:
        if self._recorder is not None:
            error = self._recorder.close()
            path = self._recording_path
            self._recorder = None
            self._recording_path = None
            self._show_toast(f"录制已保存：{path}" if not error else f"录制结束：{error}")
            self._refresh_control_center()
            return
        width, height = getattr(self, "_last_frame_size", (1280, 720))
        path = recordings_dir() / time.strftime("蓝桌-控制端-%Y%m%d-%H%M%S.mp4")
        try:
            self._recorder = SessionRecorder(path, width, height, fps=30)
            self._recording_path = path
            self._show_toast(f"开始录制：{path}")
        except Exception as exc:
            self._show_toast(f"无法开始录制：{exc}")

    def _send_power(self, action: str) -> None:
        if self.mode != "control":
            self._show_toast("仅观看模式无法执行电源操作")
            return
        names = {"lock": "锁定", "reboot": "重启", "shutdown": "关机", "sleep": "睡眠", "logoff": "注销"}
        delay = 5 if action in ("shutdown", "reboot") else 0
        if action in ("shutdown", "reboot"):
            confirmed = messagebox.askyesno(
                "确认电源操作",
                f"确定要{names.get(action, action)}远端电脑吗？\n\n将在 5 秒倒计时后执行，请确认已保存工作。",
                parent=self.top,
            )
            if not confirmed:
                return
        if hasattr(self.client, "send_power"):
            self.client.send_power(action, delay=delay)
            if delay:
                self._show_toast(f"已发送{names.get(action, action)}指令，将在 {delay} 秒后执行")
            else:
                self._show_toast(f"已发送电源操作：{names.get(action, action)}")
        self._focus_canvas()

    def _send_wol(self) -> None:
        mac = str(self.info.get("mac") or "")
        if not mac:
            mac = simpledialog.askstring("网络唤醒", "输入远端电脑的物理地址（例如 00:11:22:33:44:55）：", parent=self.top) or ""
        if not mac:
            return
        if hasattr(self.client, "send_wol"):
            self.client.send_wol(mac)
            self._show_toast("已发送网络唤醒包")
        self._focus_canvas()

    def _show_parameter_help(self) -> None:
        win = tk.Toplevel(self.top)
        win.title("画面与输入参数说明")
        win.configure(bg=T.BG)
        win.geometry("680x700")
        win.minsize(600, 520)
        outer = tk.Frame(win, bg=T.CARD)
        outer.pack(fill="both", expand=True, padx=12, pady=12)
        scroll = T.ScrollableFrame(outer, bg=T.CARD)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        items = [
            ("刷新率（FPS）", "数值越高画面越流畅、鼠标越跟手，但越吃网络和电脑性能；网络差时选 60 更稳，电脑性能强且网络好可选 120 或更高。"),
            ("画质预设", "流畅省流量但画面较糊；均衡兼顾清晰与流畅；清晰细节更好、推荐；超清最清晰但流量最大、对网络要求最高；自定义可自己调整精细度、码率、分辨率、编码、色彩和刷新率。"),
            ("分辨率", "原始分辨率跟随被控电脑；分辨率越高画面越清晰但越吃带宽和性能；网络差时选高清 1280×720 或标清 960×540 更流畅。"),
            ("视频编码", "标准视频编码兼容性最好、最流畅；高效视频编码更省带宽、画质更好；新一代视频编码压缩率最高但更吃性能；图片编码兼容性兜底，画面较糊但最省资源。"),
            ("色彩模式", "标准色彩 4:2:0 省带宽、颜色稍淡；全色彩 4:4:4 颜色更鲜艳、文字边缘更清晰，但带宽更高。"),
            ("硬件编码", "开启后优先使用显卡硬件编码，画面更流畅、处理器占用更低；显卡不支持时自动回退软件编码。关闭后使用处理器编码，兼容性更好但更吃处理器。"),
            ("音频", "开启后接收被控端声音，更沉浸；会占用少量带宽，安静环境可关闭。"),
            ("麦克风", "开启后把本机麦克风声音送到被控端；仅控制模式可用，会占用带宽并涉及隐私。"),
            ("全屏与悬浮菜单", "全屏后工具栏隐藏，屏幕边缘会出现悬浮菜单按钮；贴边时自动收起成细边，悬停展开，可拖动到任意边缘。退出全屏请点“退出全屏”按钮。"),
            ("快捷键", "默认关闭；在“连接设置 → 快捷键”中开启并自定义。全屏不使用快捷键，请用“全屏/退出全屏”按钮。"),
        ]
        if E.SUPPORTS_PUBLIC_IPV6:
            items.append(("公网 IPv6 地址与加密", "使用公网 IPv6 地址连接时，画面、键盘、剪贴板和文件都会经过公网；未开启 TLS 加密时可能被截获，建议先在“连接设置”中开启 TLS 加密。"))
        else:
            items.append(("局域网连接与加密", "局域网版仅支持同一局域网内连接；开启 TLS 加密后画面、键盘、剪贴板和文件都会加密，速度略降但更安全。"))
        for title, desc in items:
            box = tk.Frame(body, bg=T.CARD)
            box.pack(fill="x", padx=16, pady=(12, 0))
            T.make_label(box, title, size=10, weight="bold").pack(anchor="w")
            T.make_label(box, desc, size=9, fg=T.MUTED, wraplength=600, justify="left").pack(anchor="w", pady=(2, 0))
        T.make_button(body, "关闭", win.destroy, kind="primary").pack(pady=16)

    def _create_fs_controls(self) -> None:
        if self._fs_controls_created:
            return
        self._fs_controls_created = True
        self.fs_btn = tk.Button(
            self.top,
            text="☰",
            command=None,
            bg=CC_ACCENT,
            fg=T.WHITE,
            activebackground="#0062CC",
            activeforeground=T.WHITE,
            relief="flat",
            bd=0,
            highlightthickness=2,
            highlightbackground="#FFFFFF",
            highlightcolor="#FFFFFF",
            font=T.font(14, "bold"),
            cursor="hand2",
            padx=0,
            pady=0,
            takefocus=0,
        )
        self.fs_exit_btn = T.make_button(self.top, "退出全屏", self._toggle_fullscreen, kind="primary", small=True, takefocus=0)
        self.fs_menu = self._build_more_menu(self.top, include_fullscreen=True)
        self.fs_menu.bind("<Unmap>", lambda _e: self._on_fs_menu_unmap())
        self.fs_btn.bind("<Enter>", self._on_fs_enter)
        self.fs_btn.bind("<Leave>", self._on_fs_leave)
        self.fs_btn.bind("<ButtonPress-1>", self._on_fs_press)
        self.fs_btn.bind("<B1-Motion>", self._on_fs_motion)
        self.fs_btn.bind("<ButtonRelease-1>", self._on_fs_release)
        self.fs_exit_btn.bind("<Enter>", self._on_fs_enter)
        self.fs_exit_btn.bind("<Leave>", self._on_fs_leave)

    def _show_fs_controls(self) -> None:
        if not self._fs_controls_created:
            return
        self._fs_docked = "right"
        self._fs_edge_pos = None
        self._fs_expanded = True
        self._fs_hold_expanded = False
        self._place_fs_controls()
        self.fs_btn.lift()
        self._cancel_fs_collapse()
        self._schedule_fs_collapse(1500)
        self._start_fs_keyboard_hook()

    def _hide_fs_controls(self) -> None:
        if not self._fs_controls_created:
            return
        self._cancel_fs_collapse()
        self._stop_fs_keyboard_hook()
        self._fs_menu_open = False
        self._fs_dragging = False
        self._fs_drag_offset = None
        self._fs_press_root = None
        self._fs_hold_expanded = False
        self._fs_expanded = True
        self._close_control_center()
        self._cancel_fs_collapse()
        try:
            self.fs_btn.place_forget()
            self.fs_exit_btn.place_forget()
        except tk.TclError:
            pass

    def _place_fs_controls(self) -> None:
        if not self._fs_controls_created or not self._fullscreen:
            return
        try:
            self.fs_exit_btn.place_forget()
            size = 46
            strip_thick = 10
            strip_len = 56
            w = max(1, self.top.winfo_width())
            h = max(1, self.top.winfo_height())
            if self._fs_docked is None:
                x = max(0, min(w - size, self._fs_free_x))
                y = max(0, min(h - size, self._fs_free_y))
                self._fs_free_x, self._fs_free_y = x, y
                self.fs_btn.configure(text="☰", font=T.font(14, "bold"))
                self.fs_btn.place(x=x, y=y, width=size, height=size)
                self.fs_btn.lift()
                return
            edge = self._fs_docked
            expanded = bool(self._fs_expanded or self._fs_hold_expanded)
            if edge in ("left", "right"):
                if self._fs_edge_pos is None:
                    edge_pos = (h - size) // 2
                else:
                    edge_pos = max(0, min(h - size, int(self._fs_edge_pos)))
                if expanded:
                    x = 0 if edge == "left" else w - size
                    self.fs_btn.configure(text="☰", font=T.font(14, "bold"))
                    self.fs_btn.place(x=x, y=edge_pos, width=size, height=size)
                else:
                    center = edge_pos + size // 2
                    y = max(0, min(h - strip_len, center - strip_len // 2))
                    x = 0 if edge == "left" else w - strip_thick
                    self.fs_btn.configure(text="›" if edge == "left" else "‹", font=T.font(11, "bold"))
                    self.fs_btn.place(x=x, y=y, width=strip_thick, height=strip_len)
            else:
                if self._fs_edge_pos is None:
                    edge_pos = (w - size) // 2
                else:
                    edge_pos = max(0, min(w - size, int(self._fs_edge_pos)))
                if expanded:
                    y = 0 if edge == "top" else h - size
                    self.fs_btn.configure(text="☰", font=T.font(14, "bold"))
                    self.fs_btn.place(x=edge_pos, y=y, width=size, height=size)
                else:
                    center = edge_pos + size // 2
                    x = max(0, min(w - strip_len, center - strip_len // 2))
                    y = 0 if edge == "top" else h - strip_thick
                    self.fs_btn.configure(text="⌄" if edge == "top" else "⌃", font=T.font(11, "bold"))
                    self.fs_btn.place(x=x, y=y, width=strip_len, height=strip_thick)
            self.fs_btn.lift()
        except tk.TclError:
            pass

    def _cancel_fs_collapse(self) -> None:
        if self._fs_collapse_after is not None:
            try:
                self.win.after_cancel(self._fs_collapse_after)
            except tk.TclError:
                pass
            self._fs_collapse_after = None

    def _schedule_fs_collapse(self, delay: int = 600) -> None:
        self._cancel_fs_collapse()
        if not self._fullscreen or not self._fs_docked or self._control_open or self._fs_dragging:
            return
        try:
            self._fs_collapse_after = self.win.after(delay, self._collapse_fs_controls)
        except tk.TclError:
            self._fs_collapse_after = None

    def _expand_fs_controls(self) -> None:
        self._cancel_fs_collapse()
        self._fs_expanded = True
        self._place_fs_controls()

    def _collapse_fs_controls(self) -> None:
        self._fs_collapse_after = None
        if not self._fullscreen or not self._fs_controls_created:
            return
        if self._control_open or self._fs_dragging or self._fs_hold_expanded:
            return
        self._fs_expanded = False
        self._place_fs_controls()

    def _on_fs_enter(self, _event=None) -> None:
        self._expand_fs_controls()

    def _on_fs_leave(self, _event=None) -> None:
        if self._fs_docked and not self._fs_dragging and not self._control_open:
            self._schedule_fs_collapse(600)

    def _on_fs_press(self, event) -> None:
        self._fs_dragging = False
        self._fs_hold_expanded = True
        self._expand_fs_controls()
        try:
            self.top.update_idletasks()
        except tk.TclError:
            pass
        self._fs_press_root = (event.x_root, event.y_root)
        self._fs_drag_offset = (event.x_root - self.fs_btn.winfo_rootx(), event.y_root - self.fs_btn.winfo_rooty())

    def _on_fs_motion(self, event) -> None:
        if self._fs_drag_offset is None or self._fs_press_root is None:
            return
        if not self._fs_dragging:
            if abs(event.x_root - self._fs_press_root[0]) < 4 and abs(event.y_root - self._fs_press_root[1]) < 4:
                return
            self._fs_dragging = True
        self._fs_docked = None
        self._fs_expanded = True
        self._fs_hold_expanded = True
        w = max(1, self.top.winfo_width())
        h = max(1, self.top.winfo_height())
        x = event.x_root - self.top.winfo_rootx() - self._fs_drag_offset[0]
        y = event.y_root - self.top.winfo_rooty() - self._fs_drag_offset[1]
        self._fs_free_x = max(0, min(w - 46, x))
        self._fs_free_y = max(0, min(h - 46, y))
        self._place_fs_controls()

    def _on_fs_release(self, _event=None) -> None:
        if not self._fs_dragging:
            self._fs_drag_offset = None
            self._fs_press_root = None
            self._fs_hold_expanded = False
            self._toggle_control_center()
            if self._control_open:
                self._fs_hold_expanded = True
                self._expand_fs_controls()
            elif self._fs_docked:
                self._schedule_fs_collapse(600)
            return
        self._fs_dragging = False
        self._fs_drag_offset = None
        self._fs_press_root = None
        w = max(1, self.top.winfo_width())
        h = max(1, self.top.winfo_height())
        cx = self._fs_free_x + 23
        cy = self._fs_free_y + 23
        dists = {"left": cx, "right": w - cx, "top": cy, "bottom": h - cy}
        edge = min(dists, key=dists.get)
        if dists[edge] <= 72:
            self._fs_docked = edge
            if edge in ("left", "right"):
                self._fs_edge_pos = int(max(0, min(h - 46, self._fs_free_y)))
            else:
                self._fs_edge_pos = int(max(0, min(w - 46, self._fs_free_x)))
        else:
            self._fs_docked = None
        self._fs_expanded = True
        self._fs_hold_expanded = bool(self._control_open)
        self._place_fs_controls()
        if self._control_open:
            self._open_control_center()
        elif self._fs_docked:
            self._schedule_fs_collapse(900)

    def _register_fs_hwnd(self, widget) -> None:
        try:
            hwnd = get_toplevel_hwnd(widget)
            if hwnd:
                self._fs_allowed_hwnds.add(int(hwnd))
        except Exception:
            pass

    def _unregister_fs_hwnd(self, widget) -> None:
        try:
            hwnd = get_toplevel_hwnd(widget)
            if hwnd:
                self._fs_allowed_hwnds.discard(int(hwnd))
        except Exception:
            pass

    def _start_fs_keyboard_hook(self) -> None:
        if not self._fullscreen or self._closed:
            return
        if getattr(self.shell, "_active", None) is not self:
            return
        self._register_fs_hwnd(self.top)
        if self._fs_keyboard_hook is not None:
            return
        try:
            hook = LowLevelKeyboardHook(self._fs_hook_should_capture, self._fs_hook_on_key)
            if hook.start():
                self._fs_keyboard_hook = hook
        except Exception:
            self._fs_keyboard_hook = None

    def _stop_fs_keyboard_hook(self) -> None:
        hook = self._fs_keyboard_hook
        self._fs_keyboard_hook = None
        if hook is not None:
            try:
                hook.stop()
            except Exception:
                pass
        self._release_fs_hook_keys()
        self._fs_allowed_hwnds.clear()

    def _fs_hook_should_capture(self) -> bool:
        if not self._fullscreen or self._closed:
            return False
        try:
            import win32gui
            fg = int(win32gui.GetForegroundWindow())
        except Exception:
            return False
        return fg in self._fs_allowed_hwnds

    def _send_fs_hook_key(self, action: str, key: str) -> None:
        if not self._input_allowed():
            return
        try:
            self.client.send_key(action, key)
        except Exception:
            pass

    def _release_fs_hook_keys(self) -> None:
        with self._fs_hook_lock:
            keys = list(self._fs_hook_down)
            self._fs_hook_down.clear()
        for key in keys:
            self._send_fs_hook_key("up", key)

    def _fs_hook_on_key(self, vk: int, scan: int, is_down: bool, is_up: bool) -> bool:
        if not self._fullscreen or self._closed:
            return False
        if not self._fs_hook_should_capture():
            return False
        key_map = {
            _VK_LMENU: "lalt",
            _VK_RMENU: "ralt",
            _VK_MENU: "lalt",
            _VK_LWIN: "lwin",
            _VK_RWIN: "rwin",
            _VK_SNAPSHOT: "printscreen",
            _VK_APPS: "apps",
            _VK_TAB: "tab",
        }
        key = key_map.get(int(vk))
        if key is not None:
            if is_down:
                with self._fs_hook_lock:
                    if key in self._fs_hook_down:
                        return True
                    self._fs_hook_down.add(key)
                self._send_fs_hook_key("down", key)
            elif is_up:
                with self._fs_hook_lock:
                    if key not in self._fs_hook_down:
                        return True
                    self._fs_hook_down.discard(key)
                self._send_fs_hook_key("up", key)
            return True
        if int(vk) == _VK_ESCAPE:
            if is_down:
                if is_key_down(_VK_CONTROL) or is_key_down(_VK_SHIFT):
                    with self._fs_hook_lock:
                        if "esc" in self._fs_hook_down:
                            return True
                        self._fs_hook_down.add("esc")
                    self._send_fs_hook_key("down", "esc")
                    return True
                return False
            if is_up:
                with self._fs_hook_lock:
                    if "esc" not in self._fs_hook_down:
                        return False
                    self._fs_hook_down.discard("esc")
                self._send_fs_hook_key("up", "esc")
                return True
        return False


    def _on_fs_menu_unmap(self) -> None:
        self._fs_menu_open = False

    def _open_fs_menu(self) -> None:
        if not self._fs_controls_created:
            return
        self._toggle_control_center()

    def _on_win_configure(self, event) -> None:
        if event.widget is not self.win or not self._fullscreen:
            return
        self._place_fs_controls()

    @staticmethod
    def _match_shortcut(event, spec: str) -> bool:
        raw = str(spec or "").strip().replace(" ", "")
        if not raw:
            return False
        parts = [part.lower() for part in raw.split("+") if part]
        if not parts:
            return False
        key = parts[-1]
        mods = set(parts[:-1])
        state = int(getattr(event, "state", 0) or 0)
        ctrl = bool(state & 0x4)
        shift = bool(state & 0x1)
        alt = bool(state & 0x20000) or bool(state & 0x8)
        if (("ctrl" in mods) or ("control" in mods)) != ctrl:
            return False
        if ("shift" in mods) != shift:
            return False
        if (("alt" in mods) or ("option" in mods)) != alt:
            return False
        keysym = str(event.keysym or "").lower()
        if keysym == key:
            return True
        if len(key) == 1 and event.char and str(event.char).lower() == key:
            return True
        return False

    def _open_menu_from_shortcut(self) -> None:
        if self._fullscreen:
            self._open_fs_menu()
            return
        if not self._control_open:
            self._open_control_center()
        try:
            x = self.more_btn.winfo_rootx()
            y = self.more_btn.winfo_rooty() + self.more_btn.winfo_height()
            self.more_menu.tk_popup(x, y)
        except tk.TclError:
            pass

    def _toggle_fullscreen(self, _event=None) -> str:
        if hasattr(self.shell, "toggle_fullscreen"):
            return self.shell.toggle_fullscreen()
        return "break"

    def _set_fullscreen_ui(self, fullscreen: bool) -> None:
        self._fullscreen = bool(fullscreen)
        if self._fullscreen:
            self._close_control_center()
            self.status.pack_forget()
            self.banner.pack_forget()
            self._show_fs_controls()
        else:
            self._hide_fs_controls()
            self.status.pack(fill="x", side="bottom")
            if self.mode == "view":
                self.banner.pack(fill="x", before=self.canvas)
        try:
            self.fullscreen_btn.configure(text="退出全屏" if self._fullscreen else "全屏")
            self.exit_fs_btn.configure(text="退出全屏" if self._fullscreen else "全屏")
        except tk.TclError:
            pass
        self._refresh_control_center()
        self._place_net_panel()
        self._focus_canvas()
        if self._last_jpeg is not None:
            self.win.after(50, self._rerender_last)

    # ----------------------------------------------------------------- close
    def close(self) -> None:
        if self._closed:
            return
        if self._closing:
            self._destroy()
            return
        self._closing = True
        self._release_inputs()
        try:
            self.client.disconnect()
        except Exception:
            pass
        self._destroy()

    def _destroy(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._recorder is not None:
            try:
                self._recorder.close()
            except Exception:
                pass
            self._recorder = None
        for closer in (self._close_chat, self._close_terminal, self._close_file_list):
            try:
                closer()
            except Exception:
                pass
        self._cancel_fs_collapse()
        self._stop_fs_keyboard_hook()
        self._stop_gamepad_poll()
        self._stop_render_worker()
        native = getattr(self, "_native_video", None)
        if native is not None:
            try:
                native.destroy()
            except Exception:
                pass
            self._native_video = None
        for after_id in (self._poll_after, self._toast_after, self._resize_after, self._clipboard_after, self._gamepad_poll_after, self._net_panel_after, self._diag_after):
            if after_id is not None:
                try:
                    self.win.after_cancel(after_id)
                except tk.TclError:
                    pass
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        self.shell.on_pane_destroyed(self)

class _DisplayTab(tk.Canvas):
    def __init__(self, parent, shell):
        self.shell = shell
        self._text = "显示屏 1"
        super().__init__(parent, width=176, height=TAB_H, bg=TOP_STRIP, highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Button-1>", lambda _e: self.shell._on_display_tab_click())
        self.bind("<Configure>", lambda _e: self.refresh())
        self.refresh()

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self.refresh()

    def refresh(self) -> None:
        try:
            self.delete("all")
        except tk.TclError:
            return
        w = max(120, self.winfo_width())
        h = TAB_H
        r = 9
        pts = [r, 4, w - r, 4, w - 4, 4, w - 4, 4 + r, w - 4, h - 4 - r, w - 4, h - 4, w - r, h - 4, r, h - 4, 4, h - 4, 4, h - 4 - r, 4, 4 + r, 4, 4, r, 4]
        self.create_polygon(pts, smooth=True, splinesteps=18, fill="#FFFFFF", outline=TOP_BORDER)
        self.create_rectangle(12, 12, 26, 24, outline=TOP_BLUE, width=1)
        self.create_line(19, 24, 19, 28, fill=TOP_BLUE)
        self.create_line(14, 28, 24, 28, fill=TOP_BLUE)
        text = self._text
        if len(text) > 20:
            text = text[:19] + "…"
        self.create_text(34, 19, text=text, anchor="w", fill=TOP_TEXT, font=T.font(9))


class _TabWidget(tk.Canvas):
    def __init__(self, parent, shell, pane):
        self.shell = shell
        self.pane = pane
        self._active = False
        self._hover = False
        self._width = 150
        super().__init__(parent, width=self._width, height=TAB_H, bg=TOP_STRIP, highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.refresh()

    def _title(self) -> str:
        name = str(getattr(self.pane, "host_name", "") or "远端电脑")
        if len(name) > 18:
            name = name[:17] + "…"
        return name

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self.refresh()

    def refresh(self) -> None:
        try:
            self.delete("all")
        except tk.TclError:
            return
        title = self._title()
        font = T.font(9, "bold" if self._active else "normal")
        try:
            text_w = tkfont.Font(font=font).measure(title)
        except tk.TclError:
            text_w = len(title) * 8
        width = max(120, min(210, 30 + text_w + 18 + 20))
        self._width = width
        try:
            self.configure(width=width)
        except tk.TclError:
            pass
        fill = "#FFFFFF" if self._active else ("#E9EBEF" if self._hover else TOP_STRIP)
        h = TAB_H
        top = 4
        bottom = h - 4
        r = 9
        pts = [r, top, width - r, top, width, top, width, top + r, width, bottom - r, width, bottom, width - r, bottom, r, bottom, 0, bottom, 0, bottom - r, 0, top + r, 0, top]
        self.create_polygon(pts, smooth=True, splinesteps=18, fill=fill, outline=TOP_BORDER if self._active else "")
        icon = TOP_BLUE if self._active else "#8E8E93"
        self.create_rectangle(11, 12, 23, 21, outline=icon, width=1)
        self.create_line(17, 21, 17, 24, fill=icon)
        self.create_line(13, 24, 21, 24, fill=icon)
        self.create_text(30, 19, text=title, anchor="w", fill=TOP_BLUE if self._active else "#3A3A3C", font=font)
        dot_x = 30 + text_w + 7
        mode = str(getattr(self.pane, "mode", "control"))
        dot = TOP_GREEN if mode == "control" else TOP_BLUE
        self.create_oval(dot_x, 16, dot_x + 6, 22, fill=dot, outline="")
        self.create_text(width - 13, 19, text="×", anchor="e", fill=TOP_BLUE if self._active else "#8E8E93", font=T.font(11))

    def _on_click(self, event) -> None:
        if event.x >= self._width - 26:
            self.shell._close_pane(self.pane)
        else:
            self.shell._activate(self.pane)

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        if not self._active:
            self.refresh()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        if not self._active:
            self.refresh()


class AddSessionDialog:
    def __init__(self, shell):
        self.shell = shell
        self.app = shell.app
        self.win = tk.Toplevel(shell.win)
        self.win.title("添加远程电脑")
        self.win.configure(bg=T.BG)
        self.win.resizable(False, False)
        self.win.transient(shell.win)
        try:
            self.win.grab_set()
        except tk.TclError:
            pass
        body = tk.Frame(self.win, bg=T.CARD, highlightbackground=T.BORDER, highlightthickness=1)
        body.pack(fill="both", expand=True, padx=14, pady=14)
        T.make_label(body, "添加远程电脑", size=13, weight="bold").pack(anchor="w", padx=16, pady=(14, 2))
        T.make_label(body, "支持同时连接多台电脑，连接成功后会在顶部新增标签页，可随时切换。", size=9, fg=T.MUTED, wraplength=360, justify="left").pack(anchor="w", padx=16)
        form = tk.Frame(body, bg=T.CARD)
        form.pack(fill="x", padx=16, pady=(12, 0))
        T.make_label(form, "电脑地址（IPv4 / IPv6）", size=9, fg=T.MUTED).pack(anchor="w")
        default_ip = ""
        try:
            default_ip = str(self.app.ip_var.get() or self.app.cfg.get("last_host") or "")
        except Exception:
            default_ip = ""
        self.ip_var = tk.StringVar(value=default_ip)
        ip_entry = T.make_entry(form, self.ip_var, width=34)
        ip_entry.pack(fill="x", pady=(4, 8), ipady=4)
        row = tk.Frame(form, bg=T.CARD)
        row.pack(fill="x")
        port_col = tk.Frame(row, bg=T.CARD)
        port_col.pack(side="left", fill="x", expand=True)
        T.make_label(port_col, "端口", size=9, fg=T.MUTED).pack(anchor="w")
        default_port = "8765"
        try:
            default_port = str(self.app.port_var.get() or self.app.cfg.get("last_port") or 8765)
        except Exception:
            default_port = "8765"
        self.port_var = tk.StringVar(value=default_port)
        T.make_entry(port_col, self.port_var, width=10).pack(anchor="w", pady=(4, 0), ipady=4)
        mode_col = tk.Frame(row, bg=T.CARD)
        mode_col.pack(side="left", padx=(12, 0))
        T.make_label(mode_col, "连接模式", size=9, fg=T.MUTED).pack(anchor="w")
        self.mode_var = tk.StringVar(value="control")
        mode_row = tk.Frame(mode_col, bg=T.CARD)
        mode_row.pack(anchor="w", pady=(4, 0))
        tk.Radiobutton(mode_row, text="控制", variable=self.mode_var, value="control", bg=T.CARD, fg=T.TEXT, activebackground=T.CARD, selectcolor=T.CARD, font=T.font(9)).pack(side="left")
        tk.Radiobutton(mode_row, text="仅观看", variable=self.mode_var, value="view", bg=T.CARD, fg=T.TEXT, activebackground=T.CARD, selectcolor=T.CARD, font=T.font(9)).pack(side="left", padx=(8, 0))
        self.error_label = tk.Label(body, text="", font=T.font(9), fg=T.RED, bg=T.CARD, anchor="w")
        self.error_label.pack(fill="x", padx=16, pady=(8, 0))
        footer = tk.Frame(body, bg=T.CARD)
        footer.pack(fill="x", padx=16, pady=(10, 14))
        T.make_button(footer, "取消", self.win.destroy, kind="ghost").pack(side="right")
        T.make_button(footer, "连接", self._connect, kind="primary").pack(side="right", padx=(0, 8))
        self.win.bind("<Return>", lambda _e: self._connect())
        self.win.bind("<Escape>", lambda _e: self.win.destroy())
        self.win.update_idletasks()
        try:
            x = shell.win.winfo_rootx() + max(0, (shell.win.winfo_width() - self.win.winfo_reqwidth()) // 2)
            y = shell.win.winfo_rooty() + max(0, (shell.win.winfo_height() - self.win.winfo_reqheight()) // 2)
            self.win.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass
        ip_entry.focus_set()

    def _connect(self) -> None:
        ip = self.ip_var.get().strip()
        if ip.startswith("[") and ip.endswith("]"):
            ip = ip[1:-1].strip()
        if not ip:
            self.error_label.configure(text="请输入电脑的网络地址。")
            return
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            self.error_label.configure(text="端口必须是 1-65535 的数字。")
            return
        if not (1 <= port <= 65535):
            self.error_label.configure(text="端口必须是 1-65535 的数字。")
            return
        mode = normalize_mode(self.mode_var.get())
        try:
            if hasattr(self.app, "connect_to"):
                self.app.connect_to(ip, port, mode)
            else:
                self.app.ip_var.set(ip)
                self.app.port_var.set(str(port))
                self.app.mode_var.set(mode)
                self.app._on_connect()
        except Exception as exc:
            self.error_label.configure(text=f"无法发起连接：{exc}")
            return
        self.win.destroy()


class ViewerWindow:
    def __init__(self, app, client, info: dict):
        self.app = app
        self._panes: list[SessionPane] = []
        self._tabs: dict[SessionPane, _TabWidget] = {}
        self._active: Optional[SessionPane] = None
        self._fullscreen = False
        self._closed = False
        self._closing = False
        self._timer_after = None
        self._configure_after = None
        self._maximized = False
        self._normal_geometry = None
        self._normal_topmost = False
        self._move_offset = None
        self._resize_start = None
        self._restore_borderless = False
        self._geom_after = None
        self._geom_pending = None
        self._moving = False
        self._resizing = False
        self._last_window_size = None
        self._snap_zone = None
        self._normal_rect = None
        self._snap_target = None
        self._pending_restore = None
        self._snap_preview = None

        self.win = tk.Toplevel(app.root)
        self.win.title(f"{E.APP_NAME} · 多会话远控")
        self.win.configure(bg=T.BG)
        self.win.minsize(640, 420)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        if getattr(app, "icon_path", None):
            try:
                self.win.iconbitmap(app.icon_path)
            except tk.TclError:
                pass
        app.center_window(self.win, 1280, 800)
        try:
            self.win.overrideredirect(True)
        except tk.TclError:
            pass
        set_window_corner_preference(self.win, 1)

        self._build_topbar()
        self.content = tk.Frame(self.win, bg="#000000")
        self.content.pack(fill="both", expand=True)
        self._build_resize_grip()
        self._build_edge_grips()
        self._snap_preview = SnapPreview(self.win)

        self.win.bind("<KeyPress>", self._dispatch_key_press)
        self.win.bind("<KeyRelease>", self._dispatch_key_release)
        self.win.bind("<Configure>", self._on_window_configure, add="+")
        self.win.bind("<Button-1>", self._on_window_click, add="+")
        self.win.bind("<Map>", self._on_window_map, add="+")

        self.add_session(client, info)
        self._tick_timer()
        try:
            self.win.after(120, lambda: ensure_taskbar_window(self.win))
        except tk.TclError:
            pass

    # --------------------------------------------------------------- top bar
    def _build_topbar(self) -> None:
        self.toolbar = tk.Frame(self.win, bg=TOP_STRIP, height=TOPBAR_H, bd=0, highlightthickness=0)
        self.toolbar.pack(fill="x", side="top")
        self.toolbar.pack_propagate(False)
        self.top_border = tk.Frame(self.win, bg=TOP_BORDER, height=1)
        self.top_border.pack(fill="x", side="top")

        self.tabs_host = tk.Frame(self.toolbar, bg=TOP_STRIP)
        self.tabs_host.pack(side="left", fill="y", padx=(6, 0))
        self.display_tab = _DisplayTab(self.toolbar, self)
        self.display_tab.pack(side="left", fill="y", padx=(4, 0))
        self.add_btn = tk.Button(
            self.toolbar,
            text="+",
            command=self._on_add_session,
            bg=TOP_STRIP,
            fg=TOP_BLUE,
            activebackground="#E9EBEF",
            activeforeground=TOP_BLUE,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=T.font(14),
            cursor="hand2",
            padx=9,
            pady=0,
            takefocus=0,
        )
        self.add_btn.pack(side="left", fill="y", padx=(2, 0))
        self.add_btn.bind("<Enter>", lambda _e: self.add_btn.configure(bg="#E9EBEF"))
        self.add_btn.bind("<Leave>", lambda _e: self.add_btn.configure(bg=TOP_STRIP))

        right = tk.Frame(self.toolbar, bg=TOP_STRIP)
        right.pack(side="right", fill="y", padx=0, pady=0)
        self._topbar_right = right
        self.signal_canvas = tk.Canvas(right, width=22, height=16, bg=TOP_STRIP, highlightthickness=0, bd=0)
        self.signal_canvas.pack(side="left", padx=(8, 4))
        self.timer_label = tk.Label(right, text="00:00:00", font=T.font(9), fg=TOP_MUTED, bg=TOP_STRIP)
        self.timer_label.pack(side="left", padx=(4, 8))
        self.top_mic_btn = tk.Button(
            right,
            text="🎤",
            command=self._on_top_mic,
            bg=TOP_STRIP,
            fg=TOP_TEXT,
            activebackground="#E9EBEF",
            activeforeground=TOP_TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=T.font(10),
            cursor="hand2",
            padx=7,
            pady=0,
            takefocus=0,
        )
        self.top_mic_btn.pack(side="left", padx=(2, 4))
        self.top_mic_btn.bind("<Enter>", lambda _e: self.top_mic_btn.configure(bg="#E9EBEF"))
        self.top_mic_btn.bind("<Leave>", lambda _e: self.top_mic_btn.configure(bg=TOP_STRIP))
        self.control_btn = tk.Button(
            right,
            text="☰ 控制中心",
            command=self._toggle_control_center,
            bg=CC_ACCENT,
            fg="#FFFFFF",
            activebackground="#0062CC",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            highlightthickness=0,
            highlightbackground=CC_ACCENT,
            font=T.font(9, "bold"),
            cursor="hand2",
            padx=12,
            pady=4,
            takefocus=0,
        )
        self.control_btn.pack(side="left", padx=(4, 8), pady=6)
        self.control_btn.bind("<Enter>", lambda _e: self.control_btn.configure(bg="#0062CC"))
        self.control_btn.bind("<Leave>", lambda _e: self.control_btn.configure(bg=CC_ACCENT))
        sep = tk.Frame(right, bg=TOP_BORDER, width=1)
        sep.pack(side="left", fill="y", pady=8)
        self.min_btn = self._window_button("−", self._minimize)
        self.max_btn = self._window_button("□", self._toggle_maximize)
        self.close_btn = self._window_button("×", self.close)
        self.close_btn.bind("<Enter>", lambda _e: self.close_btn.configure(bg="#E81123", fg="#FFFFFF"))
        self.close_btn.bind("<Leave>", lambda _e: self.close_btn.configure(bg=TOP_STRIP, fg=TOP_TEXT))

        for widget in (self.toolbar, self.tabs_host, self.timer_label, self.signal_canvas):
            widget.bind("<ButtonPress-1>", self._start_move)
            widget.bind("<B1-Motion>", self._on_move)
            widget.bind("<ButtonRelease-1>", self._end_move)
            widget.bind("<Double-Button-1>", lambda _e: self._toggle_maximize())

    def _window_button(self, text: str, command) -> tk.Button:
        button = tk.Button(
            getattr(self, "_topbar_right", self.toolbar),
            text=text,
            command=command,
            bg=TOP_STRIP,
            fg=TOP_TEXT,
            activebackground="#D1D5DB",
            activeforeground=TOP_TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=T.font(11),
            cursor="hand2",
            width=4,
            pady=0,
            takefocus=0,
        )
        button.pack(side="left", fill="y", padx=0, pady=0)
        button.bind("<Enter>", lambda _e: button.configure(bg="#D1D5DB", fg="#111827"))
        button.bind("<Leave>", lambda _e: button.configure(bg=TOP_STRIP, fg=TOP_TEXT))
        return button

    def _build_resize_grip(self) -> None:
        self.grip = tk.Canvas(self.win, width=16, height=16, bg=T.BG, highlightthickness=0, bd=0, cursor="size_nw_se")
        self.grip.create_line(4, 15, 15, 4, fill="#C7C7CC")
        self.grip.create_line(9, 15, 15, 9, fill="#C7C7CC")
        self.grip.place(relx=1.0, rely=1.0, anchor="se")
        self.grip.bind("<ButtonPress-1>", self._start_resize)
        self.grip.bind("<B1-Motion>", self._on_resize)
        self.grip.bind("<ButtonRelease-1>", self._end_edge_resize)

    def _build_edge_grips(self) -> None:
        for grip in getattr(self, "_resize_grips", []):
            try:
                grip.destroy()
            except tk.TclError:
                pass
        self._resize_grips = []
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
            grip = tk.Frame(self.win, bg=TOP_STRIP, cursor=cursor)
            if edge == "left":
                grip.place(relx=0.0, rely=0.0, y=TOPBAR_H, anchor="nw", width=6, relheight=1.0, height=-TOPBAR_H)
            elif edge == "right":
                grip.place(relx=1.0, rely=0.0, y=TOPBAR_H, anchor="ne", width=6, relheight=1.0, height=-TOPBAR_H)
            elif edge == "top":
                grip.place(relx=0.0, rely=0.0, anchor="nw", relwidth=1.0, width=-220, height=4)
            elif edge == "bottom":
                grip.place(relx=0.0, rely=1.0, anchor="sw", relwidth=1.0, height=6)
            else:
                grip.configure(width=w, height=h)
                grip.place(relx=rx, rely=ry, anchor=anchor, width=w, height=h)
            grip.bind("<ButtonPress-1>", lambda e, ed=edge: self._start_edge_resize(e, ed))
            grip.bind("<B1-Motion>", self._on_edge_resize)
            grip.bind("<ButtonRelease-1>", self._end_edge_resize)
            self._resize_grips.append(grip)

    def _window_rect(self) -> tuple[int, int, int, int]:
        return (
            int(self.win.winfo_x()),
            int(self.win.winfo_y()),
            max(1, int(self.win.winfo_width())),
            max(1, int(self.win.winfo_height())),
        )

    def _apply_window_rect(self, x: int, y: int, w: int, h: int) -> None:
        if self._geom_after is not None:
            try:
                self.win.after_cancel(self._geom_after)
            except tk.TclError:
                pass
            self._geom_after = None
        self._geom_pending = None
        try:
            if not move_window_native(self.win, int(x), int(y), int(w), int(h)):
                self.win.geometry(f"{int(w)}x{int(h)}+{int(x)}+{int(y)}")
        except tk.TclError:
            pass

    def _set_max_button(self) -> None:
        try:
            self.max_btn.configure(text="❐" if (self._maximized or self._snap_zone) else "□")
        except tk.TclError:
            pass

    def _sync_active_display(self) -> None:
        active = self._active
        if active is None or getattr(active, "_closed", False):
            return
        try:
            active._sync_display_size()
        except Exception:
            pass

    def _finish_geometry_change(self) -> None:
        self._after_window_configure()
        self._sync_active_display()
        if self._active is not None:
            self._active._rerender_last()

    def _apply_snap(self, zone: str, cursor: Optional[tuple[int, int]] = None) -> None:
        if self._fullscreen:
            return
        if cursor is None:
            try:
                cursor = self.win.winfo_pointerxy()
            except tk.TclError:
                cursor = (0, 0)
        work = get_monitor_work_rect_at(int(cursor[0]), int(cursor[1]))
        if not self._snap_zone and not self._maximized:
            self._normal_rect = self._window_rect()
        rect = zone_rect(zone, work)
        self._snap_zone = zone
        self._maximized = is_maximized_zone(zone)
        self._set_max_button()
        self._apply_window_rect(*rect)
        try:
            self.win.update_idletasks()
        except tk.TclError:
            pass
        self._finish_geometry_change()

    def _queue_geometry(self, w, h, x, y) -> None:
        self._geom_pending = (w, h, x, y)
        if self._geom_after is None:
            try:
                self._geom_after = self.win.after(16, self._apply_geometry)
            except tk.TclError:
                self._geom_after = None

    def _apply_geometry(self) -> None:
        self._geom_after = None
        pending = self._geom_pending
        self._geom_pending = None
        if pending is None or self._closed:
            return
        w, h, x, y = pending
        try:
            if w is None:
                if not move_window_native(self.win, x, y):
                    self.win.geometry(f"+{x}+{y}")
            else:
                if not move_window_native(self.win, x, y, w, h):
                    self.win.geometry(f"{w}x{h}+{x}+{y}")
        except tk.TclError:
            pass

    def _flush_geometry(self) -> None:
        if self._geom_after is not None:
            try:
                self.win.after_cancel(self._geom_after)
            except tk.TclError:
                pass
            self._geom_after = None
        self._apply_geometry()

    def _start_edge_resize(self, event, edge: str) -> None:
        if self._fullscreen or self._maximized:
            return
        if self._snap_zone:
            self._snap_zone = None
            self._normal_rect = None
            self._set_max_button()
        self._resizing = True
        self._resize_start = (event.x_root, event.y_root, self.win.winfo_width(), self.win.winfo_height(), self.win.winfo_x(), self.win.winfo_y(), edge)

    def _on_edge_resize(self, event) -> None:
        if not self._resize_start or self._fullscreen:
            return
        sx, sy, sw, sh, wx, wy, edge = self._resize_start
        dx = event.x_root - sx
        dy = event.y_root - sy
        min_w, min_h = 640, 420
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
        self._queue_geometry(w, h, x, y)

    def _end_edge_resize(self, _event=None) -> None:
        self._resize_start = None
        self._resizing = False
        self._flush_geometry()
        self._after_window_configure()
        self._sync_active_display()
        if self._active is not None:
            self._active._rerender_last()

    def _start_resize(self, event) -> None:
        if self._fullscreen or self._maximized:
            return
        if self._snap_zone:
            self._snap_zone = None
            self._normal_rect = None
            self._set_max_button()
        self._resizing = True
        self._resize_start = (event.x_root, event.y_root, self.win.winfo_width(), self.win.winfo_height(), self.win.winfo_x(), self.win.winfo_y())

    def _on_resize(self, event) -> None:
        if not self._resize_start or self._fullscreen:
            return
        sx, sy, sw, sh, wx, wy = self._resize_start
        w = max(640, sw + (event.x_root - sx))
        h = max(420, sh + (event.y_root - sy))
        self._queue_geometry(w, h, wx, wy)

    def _start_move(self, event) -> None:
        if self._fullscreen:
            return
        self._snap_target = None
        self._moving = True
        if self._snap_zone or self._maximized:
            self._pending_restore = (self._normal_rect, self._window_rect(), event.x_root, event.y_root)
            self._move_offset = None
        else:
            self._pending_restore = None
            self._move_offset = (event.x_root - self.win.winfo_x(), event.y_root - self.win.winfo_y())

    def _on_move(self, event) -> None:
        if self._fullscreen:
            return
        if self._pending_restore is not None:
            normal, snapped, px, py = self._pending_restore
            if abs(event.x_root - px) < 3 and abs(event.y_root - py) < 3:
                return
            self._pending_restore = None
            normal = normal or (snapped[0], snapped[1], 1280, 800)
            ratio = (px - snapped[0]) / float(max(1, snapped[2]))
            grab_y = py - snapped[1]
            rx, ry, rw, rh = restore_drag_rect(normal, px, py, ratio, grab_y)
            self._snap_zone = None
            self._maximized = False
            self._normal_rect = None
            self._set_max_button()
            self._apply_window_rect(rx, ry, rw, rh)
            self._move_offset = (px - rx, py - ry)
        if self._move_offset is None:
            return
        x = event.x_root - self._move_offset[0]
        y = event.y_root - self._move_offset[1]
        self._queue_geometry(None, None, x, y)
        work = get_monitor_work_rect_at(event.x_root, event.y_root)
        zone = snap_zone_at(event.x_root, event.y_root, work, SNAP_EDGE_PX, allowed=ALL_ZONES)
        self._snap_target = zone
        preview = self._snap_preview
        if preview is not None:
            if zone:
                preview.show(zone_rect(zone, work))
            else:
                preview.hide()

    def _end_move(self, _event=None) -> None:
        self._move_offset = None
        self._pending_restore = None
        self._moving = False
        preview = self._snap_preview
        if preview is not None:
            preview.hide()
        zone = self._snap_target
        self._snap_target = None
        if zone and not self._fullscreen:
            self._apply_snap(zone)
        else:
            self._flush_geometry()
            self._finish_geometry_change()

    def _minimize(self) -> None:
        if self._fullscreen:
            return
        if minimize_window_native(self.win):
            return
        try:
            self._restore_borderless = True
            self.win.overrideredirect(False)
            self.win.iconify()
        except tk.TclError:
            pass

    def _on_window_map(self, _event=None) -> None:
        if self._restore_borderless and not self._fullscreen:
            self._restore_borderless = False
            try:
                self.win.overrideredirect(True)
            except tk.TclError:
                pass
        try:
            self.win.after(60, lambda: ensure_taskbar_window(self.win))
        except tk.TclError:
            pass

    def _toggle_maximize(self) -> None:
        if self._fullscreen:
            return
        try:
            if self._maximized or self._snap_zone:
                rect = self._normal_rect
                self._maximized = False
                self._snap_zone = None
                self._normal_rect = None
                self._set_max_button()
                if rect:
                    self._apply_window_rect(*rect)
            else:
                self._normal_rect = self._window_rect()
                cx = int(self.win.winfo_x()) + max(1, int(self.win.winfo_width())) // 2
                cy = int(self.win.winfo_y()) + max(1, int(self.win.winfo_height())) // 2
                work = get_monitor_work_rect_at(cx, cy)
                self._maximized = True
                self._snap_zone = ZONE_MAXIMIZE
                self._set_max_button()
                self._apply_window_rect(*zone_rect(ZONE_MAXIMIZE, work))
        except tk.TclError:
            pass
        self._finish_geometry_change()

    # ------------------------------------------------------------- sessions
    def add_session(self, client, info: dict) -> SessionPane:
        pane = SessionPane(self, client, info)
        self._panes.append(pane)
        tab = _TabWidget(self.tabs_host, self, pane)
        tab.pack(side="left", fill="y", padx=(0, 2))
        self._tabs[pane] = tab
        self._activate(pane)
        return pane

    def pane_for_client(self, client):
        for pane in self._panes:
            if pane.client is client:
                return pane
        return None

    def _activate(self, pane: SessionPane) -> None:
        if pane not in self._panes or pane._closed:
            return
        if self._active is pane:
            self.refresh_top_controls()
            return
        if self._active is not None:
            try:
                if self._fullscreen:
                    self._active._stop_fs_keyboard_hook()
                self._active._close_control_center()
                self._active.win.pack_forget()
            except tk.TclError:
                pass
        self._active = pane
        pane._fullscreen = self._fullscreen
        if self._fullscreen:
            pane._start_fs_keyboard_hook()
        try:
            pane.win.pack(fill="both", expand=True)
        except tk.TclError:
            pass
        pane.on_activate()
        if hasattr(self.app, "on_active_session_changed"):
            try:
                self.app.on_active_session_changed(pane)
            except Exception:
                pass
        self.refresh_tabs()
        self.refresh_top_controls()
        self.update_title()

    def _close_pane(self, pane: SessionPane) -> None:
        try:
            pane.close()
        except Exception:
            pass

    def on_pane_destroyed(self, pane: SessionPane) -> None:
        if pane in self._panes:
            self._panes.remove(pane)
        tab = self._tabs.pop(pane, None)
        if tab is not None:
            try:
                tab.destroy()
            except tk.TclError:
                pass
        if self._active is pane:
            self._active = None
            if self._panes and not self._closing:
                self._activate(self._panes[-1])
        if hasattr(self.app, "on_session_closed"):
            try:
                self.app.on_session_closed(pane)
            except Exception:
                pass
        if not self._panes:
            self._finalize_close()
        else:
            self.refresh_tabs()
            self.refresh_top_controls()
            self.update_title()

    def refresh_tabs(self) -> None:
        for pane, tab in list(self._tabs.items()):
            try:
                tab.set_active(pane is self._active)
                tab.refresh()
            except tk.TclError:
                pass

    def update_title(self) -> None:
        try:
            if self._active is not None:
                self.win.title(f"{E.APP_NAME} · {self._active.host_name} · 多会话远控")
            else:
                self.win.title(f"{E.APP_NAME} · 多会话远控")
        except tk.TclError:
            pass

    def refresh_top_controls(self) -> None:
        active = self._active
        if active is None:
            return
        try:
            mic_on = active.mode == "control" and active.mic_enabled
            self.top_mic_btn.configure(text="🎤 开" if mic_on else "🎤", fg=TOP_BLUE if mic_on else TOP_TEXT)
        except tk.TclError:
            pass
        try:
            index = max(0, int(getattr(active, "monitor", 0) or 0))
            self.display_tab.set_text(active._monitor_display_label(index))
        except Exception:
            pass
        self.update_signal_bars()
        self._update_timer()

    def _on_display_tab_click(self) -> None:
        active = self._active
        if active is None:
            return
        monitors = active.monitors if isinstance(active.monitors, list) else []
        if len(monitors) > 1:
            next_index = (int(getattr(active, "monitor", 0) or 0) + 1) % len(monitors)
            active._on_monitor_change(str(next_index + 1))
        else:
            active._show_toast("当前只有 1 个显示器")

    def update_signal_bars(self) -> None:
        active = self._active
        try:
            self.signal_canvas.delete("all")
        except tk.TclError:
            return
        if active is None:
            color = "#C7C7CC"
            level = 0
        else:
            latency = float(getattr(active, "_latency_ms", 0.0) or 0.0)
            fps = float(getattr(active, "_net_fps", 0.0) or 0.0)
            target = float(getattr(active, "_net_target_fps", 0.0) or 0.0)
            unstable = int(getattr(active, "_net_unstable_count", 0) or 0)
            if unstable >= 3 or latency > 180 or (target > 0 and fps > 0 and fps < target * 0.35):
                color, level = "#FF453A", 1
            elif unstable > 0 or latency > 90 or (target > 0 and fps > 0 and fps < target * 0.65):
                color, level = "#FF9F0A", 2
            else:
                color, level = TOP_GREEN, 4
        heights = (4, 7, 10, 13)
        for i, h in enumerate(heights):
            x = 2 + i * 5
            fill = color if i < level else "#E5E5EA"
            self.signal_canvas.create_rectangle(x, 15 - h, x + 3, 15, fill=fill, outline="")

    def _update_timer(self) -> None:
        active = self._active
        if active is None:
            return
        elapsed = max(0, int(time.monotonic() - getattr(active, "_connected_at", time.monotonic())))
        h = elapsed // 3600
        m = (elapsed % 3600) // 60
        s = elapsed % 60
        try:
            self.timer_label.configure(text=f"{h:02d}:{m:02d}:{s:02d}")
        except tk.TclError:
            pass

    def _tick_timer(self) -> None:
        self._timer_after = None
        if self._closed:
            return
        self._update_timer()
        self.update_signal_bars()
        try:
            self._timer_after = self.win.after(1000, self._tick_timer)
        except tk.TclError:
            self._timer_after = None

    def _on_add_session(self) -> None:
        try:
            AddSessionDialog(self)
        except Exception:
            pass

    def _on_top_mic(self) -> None:
        if self._active is not None:
            self._active._toggle_mic()
            self.refresh_top_controls()

    def _toggle_control_center(self) -> None:
        if self._active is not None:
            self._active._toggle_control_center()

    def _open_control_center(self) -> None:
        if self._active is not None:
            self._active._open_control_center()

    def _close_control_center(self) -> None:
        if self._active is not None:
            self._active._close_control_center()

    def _on_window_click(self, event) -> None:
        if self._fullscreen:
            return
        active = self._active
        if active is not None and active._control_open and not active._is_control_widget(event.widget):
            active._close_control_center()

    def _on_window_configure(self, event) -> None:
        if event.widget is not self.win:
            return
        if self._moving or self._resizing:
            return
        size = (event.width, event.height)
        if size == self._last_window_size:
            return
        self._last_window_size = size
        if self._configure_after is not None:
            try:
                self.win.after_cancel(self._configure_after)
            except tk.TclError:
                pass
        try:
            self._configure_after = self.win.after(40, self._after_window_configure)
        except tk.TclError:
            self._configure_after = None

    def _after_window_configure(self) -> None:
        self._configure_after = None
        if self._closed:
            return
        active = self._active
        if active is None:
            return
        if self._fullscreen:
            active._place_fs_controls()
        if active._control_open:
            active._open_control_center()
        active._place_net_panel()
        active._sync_display_size()

    def _dispatch_key_press(self, event):
        active = self._active
        if active is None or active._closed:
            return None
        if self._fullscreen:
            return active._on_key_press(event)
        if active._is_control_widget(event.widget):
            return None
        if isinstance(event.widget, (tk.Entry, tk.Text, tk.Spinbox, tk.OptionMenu, tk.Menu)):
            return None
        return active._on_key_press(event)

    def _dispatch_key_release(self, event):
        active = self._active
        if active is None or active._closed:
            return None
        if self._fullscreen:
            return active._on_key_release(event)
        if active._is_control_widget(event.widget):
            return None
        if isinstance(event.widget, (tk.Entry, tk.Text, tk.Spinbox, tk.OptionMenu, tk.Menu)):
            return None
        return active._on_key_release(event)

    def toggle_fullscreen(self) -> str:
        if self._closed:
            return "break"
        self._fullscreen = not self._fullscreen
        if self._fullscreen:
            try:
                self._normal_geometry = self.win.geometry()
                self._normal_topmost = bool(self.win.attributes("-topmost"))
            except tk.TclError:
                self._normal_geometry = None
                self._normal_topmost = False
            try:
                self.win.overrideredirect(True)
                self.win.attributes("-fullscreen", True)
            except tk.TclError:
                pass
            try:
                sw = self.win.winfo_screenwidth()
                sh = self.win.winfo_screenheight()
                self.win.geometry(f"{sw}x{sh}+0+0")
                self.win.update_idletasks()
                move_window_native(self.win, 0, 0, sw, sh)
            except tk.TclError:
                pass
            set_window_topmost(self.win, True)
            try:
                self.win.attributes("-topmost", True)
                self.win.lift()
                self.win.focus_force()
            except tk.TclError:
                pass
            try:
                self.toolbar.pack_forget()
                self.top_border.pack_forget()
                self.grip.place_forget()
                for grip in getattr(self, "_resize_grips", []):
                    grip.place_forget()
            except tk.TclError:
                pass
            for pane in self._panes:
                pane._set_fullscreen_ui(True)
            if self._active is not None:
                self._active._show_fs_controls()
                self._active._place_fs_controls()
                try:
                    self.win.after(80, self._active._place_fs_controls)
                except tk.TclError:
                    pass
        else:
            try:
                self.win.attributes("-fullscreen", False)
            except tk.TclError:
                pass
            set_window_topmost(self.win, bool(self._normal_topmost))
            try:
                self.win.attributes("-topmost", bool(self._normal_topmost))
                if self._normal_geometry:
                    self.win.geometry(self._normal_geometry)
                self.win.overrideredirect(True)
            except tk.TclError:
                pass
            try:
                self.toolbar.pack(fill="x", side="top", before=self.content)
                self.top_border.pack(fill="x", side="top", before=self.content)
                self.grip.place(relx=1.0, rely=1.0, anchor="se")
                self._build_edge_grips()
            except tk.TclError:
                pass
            for pane in self._panes:
                pane._set_fullscreen_ui(False)
            if self._active is not None:
                self._active._hide_fs_controls()
                self._active._place_net_panel()
            try:
                self.win.lift()
                self.win.focus_force()
            except tk.TclError:
                pass
        self.refresh_top_controls()
        return "break"

    def _toggle_fullscreen(self, _event=None) -> str:
        return self.toggle_fullscreen()

    @staticmethod
    def _match_shortcut(event, spec: str) -> bool:
        raw = str(spec or "").strip().replace(" ", "")
        if not raw:
            return False
        parts = [part.lower() for part in raw.split("+") if part]
        if not parts:
            return False
        key = parts[-1]
        mods = set(parts[:-1])
        state = int(getattr(event, "state", 0) or 0)
        ctrl = bool(state & 0x4)
        shift = bool(state & 0x1)
        alt = bool(state & 0x20000) or bool(state & 0x8)
        if (("ctrl" in mods) or ("control" in mods)) != ctrl:
            return False
        if ("shift" in mods) != shift:
            return False
        if (("alt" in mods) or ("option" in mods)) != alt:
            return False
        keysym = str(event.keysym or "").lower()
        if keysym == key:
            return True
        if len(key) == 1 and event.char and str(event.char).lower() == key:
            return True
        return False

    def push_event(self, kind: str, *args) -> None:
        if self._active is not None:
            self._active.push_event(kind, *args)

    def center_on_parent(self) -> None:
        try:
            self.app.center_window(self.win, 1280, 800)
        except Exception:
            pass

    def close(self) -> None:
        if self._closed:
            return
        if self._closing:
            self._finalize_close()
            return
        self._closing = True
        for pane in list(self._panes):
            try:
                pane.close()
            except Exception:
                pass
        if not self._panes:
            self._finalize_close()

    def _finalize_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for after_id in (self._timer_after, self._configure_after):
            if after_id is not None:
                try:
                    self.win.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._timer_after = None
        self._configure_after = None
        if self._snap_preview is not None:
            try:
                self._snap_preview.destroy()
            except Exception:
                pass
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        try:
            self.app.on_viewer_closed(self)
        except Exception:
            pass

    def __getattr__(self, name):
        active = self.__dict__.get("_active")
        if active is not None:
            return getattr(active, name)
        raise AttributeError(name)
