"""Viewer window for a connected Windows controller session."""

from __future__ import annotations

import io
import queue
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from typing import Optional

from PIL import Image, ImageTk

from . import ui_theme as T
from .config import recordings_dir, save_config
from .protocol import (
    DEFAULT_FPS,
    FPS_OPTIONS,
    QUALITY_PRESETS,
    RESOLUTION_PRESETS,
    clamp01,
    normalize_fps,
    normalize_mode,
    normalize_quality,
    tk_keysym_to_key,
)
from .security import SessionRecorder
from .winapi import get_clipboard_image, get_clipboard_text, set_clipboard_image, set_clipboard_text

try:
    from tkinterdnd2 import DND_FILES
except Exception:
    DND_FILES = None

_MODIFIER_KEYS = {"lshift", "rshift", "lctrl", "rctrl", "lalt", "ralt", "lwin", "rwin", "caps", "numlock", "scrolllock"}


def _format_size(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} GB"


class ViewerWindow:
    def __init__(self, app, client, info: dict):
        self.app = app
        self.client = client
        self.info = info
        self.mode = normalize_mode(info.get("mode"))
        self.requested_mode = normalize_mode(info.get("requested_mode"))
        self.reason = str(info.get("mode_reason") or "")
        self.host_name = str(info.get("host_name") or "远端电脑")
        self.fps = normalize_fps(info.get("fps"), DEFAULT_FPS)
        self.monitors = info.get("monitors") if isinstance(info.get("monitors"), list) else []
        self.monitor = int(info.get("monitor") or 0)
        self.codec = str(info.get("codec") or "h264")
        self.quality = normalize_quality(info.get("quality_preset") or info.get("quality"), "high")
        self.resolution = str(info.get("resolution") or "native")
        self.color_mode = str(info.get("color_mode") or "420")
        self.hardware = bool(info.get("hardware", True))
        self.audio_enabled = bool(info.get("audio", False))
        self.mic_enabled = bool(info.get("mic", False))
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
        self._high_latency_threshold = int(getattr(app, "cfg", {}).get("high_latency_input_block_ms", 0) or 0)

        self._frame_queue: queue.Queue = queue.Queue(maxsize=2)
        self._event_queue: queue.Queue = queue.Queue()
        self._last_jpeg: Optional[bytes] = None
        self._photo = None
        self._display_rect: Optional[tuple[int, int, int, int]] = None
        self._pressed_keys: dict[str, Optional[str]] = {}
        self._buttons_down: set[str] = set()
        self._last_norm: tuple[float, float] = (0.5, 0.5)
        self._last_move_sent: tuple[Optional[float], Optional[float]] = (None, None)
        self._last_move_time = 0.0
        self._closing = False
        self._closed = False
        self._fullscreen = False
        self._poll_after = None
        self._toast_after = None
        self._resize_after = None
        self._clipboard_after = None
        self._placeholder_visible = False
        self._dnd_enabled = False
        self._last_frame_size = (1280, 720)
        self._last_clipboard_image = None
        self._clipboard_tick = 0
        try:
            self._last_clipboard = get_clipboard_text()
        except Exception:
            self._last_clipboard = ""

        self.win = tk.Toplevel(app.root)
        self.win.title(f"LanDesk · {'控制' if self.mode == 'control' else '仅观看'} · {self.host_name}")
        self.win.configure(bg=T.BG_DEEP)
        self.win.minsize(900, 560)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        if app.icon_path:
            try:
                self.win.iconbitmap(app.icon_path)
            except tk.TclError:
                pass
        app.center_window(self.win, 1280, 800)

        self._build_toolbar()
        self.banner = tk.Label(self.win, text="", font=T.font(9, "bold"), anchor="w", padx=12, pady=6)
        self.canvas = tk.Canvas(self.win, bg="#000000", highlightthickness=0, bd=0, takefocus=1)
        self.canvas.pack(fill="both", expand=True)
        self.status = tk.Label(self.win, text="", font=T.font(9), fg=T.MUTED, bg=T.BG, anchor="w", padx=12, pady=5)
        self.status.pack(fill="x", side="bottom")
        self._update_mode_ui()
        self._set_status(self._default_hint(), T.MUTED)

        self.win.bind("<F11>", self._toggle_fullscreen)
        self.win.bind("<KeyPress>", self._on_key_press)
        self.win.bind("<KeyRelease>", self._on_key_release)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<ButtonPress-1>", lambda e: self._on_mouse_down(e, "left"))
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._on_mouse_up(e, "left"))
        self.canvas.bind("<ButtonPress-2>", lambda e: self._on_mouse_down(e, "middle"))
        self.canvas.bind("<ButtonRelease-2>", lambda e: self._on_mouse_up(e, "middle"))
        self.canvas.bind("<ButtonPress-3>", lambda e: self._on_mouse_down(e, "right"))
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._on_mouse_up(e, "right"))
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<FocusOut>", lambda _e: self._release_inputs())
        self._setup_dnd()
        self.win.after(80, self._focus_canvas)
        self.win.after(15, self._poll)
        self.win.after(500, self._poll_clipboard)

    # ------------------------------------------------------------------- UI
    def _build_toolbar(self) -> None:
        self.toolbar = tk.Frame(self.win, bg="#0F1A2B", height=46)
        self.toolbar.pack(fill="x", side="top")
        self.toolbar.pack_propagate(False)

        left = tk.Frame(self.toolbar, bg="#0F1A2B")
        left.pack(side="left", fill="y", padx=(12, 0))
        self.mode_badge = tk.Label(left, text="", font=T.font(9, "bold"), padx=10, pady=4)
        self.mode_badge.pack(side="left", pady=9)
        self.host_label = tk.Label(left, text=self.host_name, font=T.font(10, "bold"), fg=T.TEXT, bg="#0F1A2B")
        self.host_label.pack(side="left", padx=(10, 0))
        self.stats_label = tk.Label(left, text="已连接", font=T.font(9), fg=T.MUTED, bg="#0F1A2B")
        self.stats_label.pack(side="left", padx=(12, 0))

        right = tk.Frame(self.toolbar, bg="#0F1A2B")
        right.pack(side="right", fill="y", padx=(0, 10))
        self.fps_var = tk.StringVar(value=str(self.fps))
        self.fps_menu = tk.OptionMenu(right, self.fps_var, *[str(v) for v in FPS_OPTIONS], command=self._on_fps_change)
        self.fps_menu.configure(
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
            width=4,
            cursor="hand2",
        )
        self.fps_menu["menu"].configure(
            bg=T.FIELD,
            fg=T.TEXT,
            activebackground=T.ACCENT_DARK,
            activeforeground=T.WHITE,
            font=T.font(9),
        )
        self.fps_menu.pack(side="left", padx=3, pady=8)
        T.make_label(right, "fps", size=9, fg=T.MUTED, bg="#0F1A2B").pack(side="left", padx=(0, 4))
        self.monitor_var = tk.StringVar(value=str(self.monitor))
        self.monitor_menu = tk.OptionMenu(right, self.monitor_var, *[str(i) for i in range(max(1, len(self.monitors)))], command=self._on_monitor_change)
        self._style_menu(self.monitor_menu, width=3)
        self.monitor_menu.pack(side="left", padx=3, pady=8)
        self.quality_var = tk.StringVar(value=self.quality)
        self.quality_menu = tk.OptionMenu(right, self.quality_var, *QUALITY_PRESETS, command=self._on_quality_change)
        self._style_menu(self.quality_menu, width=6)
        self.quality_menu.pack(side="left", padx=3, pady=8)
        self.audio_btn = T.make_button(right, "音频", self._toggle_audio, kind="secondary", small=True, takefocus=0)
        self.audio_btn.pack(side="left", padx=3, pady=8)
        self.mic_btn = T.make_button(right, "麦克风", self._toggle_mic, kind="secondary", small=True, takefocus=0)
        self.mic_btn.pack(side="left", padx=3, pady=8)
        self.more_btn = tk.Menubutton(right, text="更多 ▾", bg=T.FIELD, fg=T.TEXT, activebackground=T.CARD_ALT, activeforeground=T.TEXT, relief="flat", bd=0, font=T.font(9), cursor="hand2", padx=8, pady=4)
        self.more_menu = tk.Menu(self.more_btn, tearoff=0, bg=T.FIELD, fg=T.TEXT, activebackground=T.ACCENT_DARK, activeforeground=T.WHITE, font=T.font(9))
        self.more_menu.add_command(label="发送文字", command=self._send_text)
        self.more_menu.add_command(label="发送文件", command=self._send_files)
        self.more_menu.add_command(label="Win 键", command=self._send_win)
        self.more_menu.add_command(label="Alt+Tab", command=self._send_alt_tab)
        self.more_menu.add_command(label="任务管理器", command=self._send_taskmgr)
        self.more_menu.add_separator()
        self.more_menu.add_command(label="聊天", command=self._open_chat)
        self.more_menu.add_command(label="终端 / CMD", command=self._open_terminal)
        self.more_menu.add_command(label="远程文件列表 / 下载", command=self._open_file_list)
        self.more_menu.add_command(label="发送图片剪贴板", command=self._send_clipboard_image)
        self.more_menu.add_command(label="批注：开/关", command=self._toggle_annotation)
        self.more_menu.add_command(label="录制会话：开/关", command=self._toggle_recording)
        self.more_menu.add_separator()
        self.more_menu.add_command(label="锁定远端", command=lambda: self._send_power("lock"))
        self.more_menu.add_command(label="重启远端", command=lambda: self._send_power("reboot"))
        self.more_menu.add_command(label="关闭远端", command=lambda: self._send_power("shutdown"))
        self.more_menu.add_command(label="睡眠远端", command=lambda: self._send_power("sleep"))
        self.more_menu.add_command(label="注销远端", command=lambda: self._send_power("logoff"))
        self.more_menu.add_command(label="发送 WOL 开机包", command=self._send_wol)
        self.more_menu.add_separator()
        self.more_menu.add_command(label="分辨率：原始", command=lambda: self._set_resolution("native"))
        self.more_menu.add_command(label="分辨率：1080p", command=lambda: self._set_resolution("1080p"))
        self.more_menu.add_command(label="分辨率：720p", command=lambda: self._set_resolution("720p"))
        self.more_menu.add_command(label="编码：H.264", command=lambda: self._set_codec("h264"))
        self.more_menu.add_command(label="编码：HEVC", command=lambda: self._set_codec("hevc"))
        self.more_menu.add_command(label="编码：AV1", command=lambda: self._set_codec("av1"))
        self.more_menu.add_command(label="编码：JPEG 回退", command=lambda: self._set_codec("jpeg"))
        self.more_menu.add_command(label="色彩：4:2:0", command=lambda: self._set_color_mode("420"))
        self.more_menu.add_command(label="色彩：4:4:4", command=lambda: self._set_color_mode("444"))
        self.more_menu.add_command(label="硬件编码：开/关", command=self._toggle_hardware)
        self.more_btn.configure(menu=self.more_menu)
        self.more_btn.pack(side="left", padx=3, pady=8)
        self.fullscreen_btn = T.make_button(right, "全屏 F11", self._toggle_fullscreen, kind="secondary", small=True, takefocus=0)
        self.fullscreen_btn.pack(side="left", padx=3, pady=8)
        self.input_buttons: list[tuple[tk.Button, str]] = []
        for text, command in (
            ("发送文字", self._send_text),
            ("发送文件", self._send_files),
        ):
            button = T.make_button(right, text, command, kind="secondary", small=True, takefocus=0)
            button.pack(side="left", padx=2, pady=8)
            self.input_buttons.append((button, "secondary"))
        self.disconnect_btn = T.make_button(right, "断开", self.close, kind="danger", small=True, takefocus=0)
        self.disconnect_btn.pack(side="left", padx=(6, 0), pady=8)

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
            return "拖拽文件或文件夹到窗口即可发送到远端 · 剪贴板自动同步 · F11 全屏 · 中文输入可用“发送文字”"
        return "仅观看模式 · 剪贴板自动接收 · 不会向远端发送任何鼠标、键盘或文件操作 · F11 切换全屏"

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

    def _update_mode_ui(self) -> None:
        if self.mode == "control":
            self.mode_badge.configure(text="控制模式", fg="#052E16", bg=T.GREEN)
            self.win.title(f"LanDesk · 控制 · {self.host_name}")
        else:
            self.mode_badge.configure(text="仅观看模式", fg="#0B2233", bg=T.BLUE)
            self.win.title(f"LanDesk · 仅观看 · {self.host_name}")
        enabled = self.mode == "control"
        for button, kind in self.input_buttons:
            T.set_button_enabled(button, enabled, kind)
        try:
            T.set_button_enabled(self.audio_btn, True, "secondary")
            T.set_button_enabled(self.mic_btn, enabled, "secondary")
        except Exception:
            pass
        self.audio_btn.configure(text="音频 开" if self.audio_enabled else "音频")
        self.mic_btn.configure(text="麦克风 开" if self.mic_enabled else "麦克风")
        if self.mode == "view":
            if self.requested_mode == "control" and self.reason:
                self.banner.configure(text=f"已降为仅观看：{self.reason}", fg=T.AMBER, bg="#2A1F0A")
            else:
                self.banner.configure(text="仅观看模式：不会向远端发送任何鼠标或键盘操作", fg=T.BLUE, bg="#0B2233")
            if not self._fullscreen and not self.banner.winfo_ismapped():
                self.banner.pack(fill="x", before=self.canvas)
        else:
            self.banner.pack_forget()
        if not self._closed:
            self._set_status(self._default_hint(), T.MUTED)

    def _focus_canvas(self) -> None:
        if not self._closed:
            try:
                self.canvas.focus_set()
            except tk.TclError:
                pass

    def center_on_parent(self) -> None:
        self.app.center_window(self.win, 1280, 800)

    # -------------------------------------------------------------- callbacks
    def push_frame(self, jpeg: bytes, width: int, height: int, seq: int) -> None:
        self._push_frame_payload(jpeg, width, height, seq)

    def push_image(self, image, width: int, height: int, seq: int) -> None:
        self._push_frame_payload(image, width, height, seq)

    def _push_frame_payload(self, payload, width: int, height: int, seq: int) -> None:
        try:
            self._frame_queue.put_nowait((payload, width, height, seq))
        except queue.Full:
            try:
                self._frame_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._frame_queue.put_nowait((payload, width, height, seq))
            except queue.Full:
                pass

    def push_event(self, kind: str, *args) -> None:
        self._event_queue.put((kind, args))

    # ------------------------------------------------------------------ poll
    def _poll(self) -> None:
        if self._closed:
            return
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
        if latest is not None:
            payload, _width, _height, _seq = latest
            self._last_jpeg = payload
            if self.canvas.winfo_width() > 1 and self.canvas.winfo_height() > 1:
                self._render_jpeg(payload)
        self._poll_after = self.win.after(15, self._poll)

    def _handle_event(self, kind: str, *args) -> None:
        if kind == "stats":
            fps, kbps = args
            self.stats_label.configure(text=f"{fps:.0f} fps · {kbps:.0f} KB/s")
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
        elif kind == "chat":
            self._append_chat(args[0] if args else {})
        elif kind == "annotation":
            self._draw_annotation(args[0] if args else {})
        elif kind == "terminal":
            self._append_terminal(args[0] if args else {})
        elif kind == "power":
            payload = args[0] if args else {}
            self._show_toast(f"电源操作 {payload.get('action', '')}：{'成功' if payload.get('ok') else '失败'}")
        elif kind == "wol":
            payload = args[0] if args else {}
            self._show_toast(f"WOL 开机包：{'已发送' if payload.get('ok') else '发送失败'}")
        elif kind == "video_changed":
            payload = args[0] if args else {}
            if isinstance(payload, dict):
                self.codec = str(payload.get("codec") or self.codec)
                self.quality = str(payload.get("quality") or self.quality)
                self.resolution = str(payload.get("resolution") or self.resolution)
                self.color_mode = str(payload.get("color_mode") or self.color_mode)
                self.hardware = bool(payload.get("hardware", self.hardware))
                self.quality_var.set(self.quality)
                self._show_toast(f"画质已切换：{self.codec} / {self.quality} / {self.resolution} / {self.color_mode}")
        elif kind == "monitor_changed":
            self.monitor = int(args[0]) if args else 0
            self.monitor_var.set(str(self.monitor))
            self._show_toast(f"已切换显示器 {self.monitor + 1}")
        elif kind == "audio_changed":
            self.audio_enabled = bool(args[0]) if args else False
            self.audio_btn.configure(text="音频 开" if self.audio_enabled else "音频")
        elif kind == "mic_changed":
            self.mic_enabled = bool(args[0]) if args else False
            self.mic_btn.configure(text="麦克风 开" if self.mic_enabled else "麦克风")
        elif kind == "file_list":
            self._show_file_list(args[0] if args else {})
        elif kind == "approval_pending":
            self._show_toast(str(args[0]) if args else "等待被控端批准连接")
        elif kind == "closed":
            message = str(args[0]) if args else "与远端的连接已断开"
            if not self._closing:
                self._closing = True
                try:
                    messagebox.showinfo("连接已断开", message, parent=self.win)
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
    def _on_canvas_configure(self, _event=None) -> None:
        if self._closed:
            return
        if self._last_jpeg is None:
            self._draw_placeholder()
            return
        if self._resize_after is not None:
            try:
                self.win.after_cancel(self._resize_after)
            except tk.TclError:
                pass
        self._resize_after = self.win.after(50, self._rerender_last)

    def _rerender_last(self) -> None:
        self._resize_after = None
        if not self._closed and self._last_jpeg is not None and self.canvas.winfo_width() > 1:
            self._render_jpeg(self._last_jpeg)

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

    def _render_jpeg(self, jpeg) -> None:
        try:
            if isinstance(jpeg, Image.Image):
                image = jpeg.convert("RGB")
            else:
                image = Image.open(io.BytesIO(jpeg)).convert("RGB")
        except Exception:
            return
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        iw, ih = image.size
        if iw <= 0 or ih <= 0:
            return
        self._last_frame_size = (iw, ih)
        if self._recorder is not None:
            try:
                self._recorder.add_frame(image)
            except Exception:
                pass
        scale = max(cw / float(iw), ch / float(ih)) if self._fullscreen else min(cw / float(iw), ch / float(ih))
        dw = max(1, int(iw * scale))
        dh = max(1, int(ih * scale))
        if (dw, dh) != (iw, ih):
            image = image.resize((dw, dh), Image.Resampling.BILINEAR)
        try:
            photo = ImageTk.PhotoImage(image)
        except tk.TclError:
            return
        self._photo = photo
        self.canvas.delete("frame")
        if self._placeholder_visible:
            self.canvas.delete("placeholder")
            self._placeholder_visible = False
        ox = (cw - dw) // 2
        oy = (ch - dh) // 2
        self.canvas.create_image(ox, oy, anchor="nw", image=photo, tags="frame")
        self._display_rect = (ox, oy, dw, dh)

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
        if event.keysym == "F11":
            self._toggle_fullscreen()
            return "break"
        if not self._input_allowed():
            return "break"
        keysym = event.keysym
        if keysym in self._pressed_keys:
            key = self._pressed_keys[keysym]
            if key and key not in _MODIFIER_KEYS:
                self.client.send_key("down", key)
            return "break"
        key = tk_keysym_to_key(keysym)
        if key is not None:
            self._pressed_keys[keysym] = key
            self.client.send_key("down", key)
            return "break"
        ch = event.char
        if ch and len(ch) == 1 and ch.isprintable() and ch not in ("\r", "\n", "\t"):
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
        if self.mode == "control":
            for key in list(self._pressed_keys.values()):
                if key:
                    self.client.send_key("up", key)
            for button in list(self._buttons_down):
                self.client.send_mouse_button("up", button, *self._last_norm)
        self._pressed_keys.clear()
        self._buttons_down.clear()

    # --------------------------------------------------------------- toolbar
    def _on_fps_change(self, value=None) -> None:
        try:
            fps = int(self.fps_var.get())
        except (TypeError, ValueError):
            return
        if fps not in FPS_OPTIONS:
            return
        self.fps = fps
        if hasattr(self.client, "set_fps"):
            self.client.set_fps(fps)
        try:
            if hasattr(self.app, "cfg"):
                self.app.cfg["last_fps"] = fps
                save_config(self.app.cfg)
        except Exception:
            pass
        self._show_toast(f"已请求 {fps} fps")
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
        text = simpledialog.askstring("发送文字", "输入要发送到远端的文字（支持中文）：", parent=self.win)
        if text:
            self.client.send_text(text)
            self._show_toast("已发送文字到远端")
        self._focus_canvas()

    def _send_files(self) -> None:
        if not self._input_allowed():
            return
        paths = filedialog.askopenfilenames(title="选择要发送到远端的文件", parent=self.win)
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
            monitor = int(self.monitor_var.get())
        except (TypeError, ValueError):
            return
        self.monitor = monitor
        if hasattr(self.client, "set_monitor"):
            self.client.set_monitor(monitor)
        self._show_toast(f"已请求显示器 {monitor + 1}")
        self._focus_canvas()

    def _on_quality_change(self, value=None) -> None:
        quality = self.quality_var.get()
        self.quality = quality
        if hasattr(self.client, "set_video"):
            self.client.set_video(quality=quality)
        self._show_toast(f"已请求画质：{quality}")
        self._focus_canvas()

    def _set_resolution(self, resolution: str) -> None:
        self.resolution = resolution
        if hasattr(self.client, "set_video"):
            self.client.set_video(resolution=resolution)
        self._show_toast(f"已请求分辨率：{resolution}")
        self._focus_canvas()

    def _set_codec(self, codec: str) -> None:
        self.codec = codec
        if hasattr(self.client, "set_video"):
            self.client.set_video(codec=codec)
        self._show_toast(f"已请求编码：{codec}")
        self._focus_canvas()

    def _set_color_mode(self, mode: str) -> None:
        self.color_mode = mode
        if hasattr(self.client, "set_video"):
            self.client.set_video(color_mode=mode)
        self._show_toast(f"已请求色彩：4:{mode}")
        self._focus_canvas()

    def _toggle_hardware(self) -> None:
        self.hardware = not self.hardware
        if hasattr(self.client, "set_video"):
            self.client.set_video(hardware=self.hardware)
        self._show_toast(f"硬件编码：{'开' if self.hardware else '关'}")
        self._focus_canvas()

    def _toggle_audio(self) -> None:
        self.audio_enabled = not self.audio_enabled
        if hasattr(self.client, "set_audio"):
            self.client.set_audio(self.audio_enabled)
        self.audio_btn.configure(text="音频 开" if self.audio_enabled else "音频")
        self._show_toast(f"远程音频：{'开' if self.audio_enabled else '关'}")
        self._focus_canvas()

    def _toggle_mic(self) -> None:
        if self.mode != "control":
            self._show_toast("仅观看模式无法使用麦克风")
            return
        self.mic_enabled = not self.mic_enabled
        if hasattr(self.client, "set_mic"):
            self.client.set_mic(self.mic_enabled)
        self.mic_btn.configure(text="麦克风 开" if self.mic_enabled else "麦克风")
        self._show_toast(f"本机麦克风：{'开' if self.mic_enabled else '关'}")
        self._focus_canvas()

    def _open_chat(self) -> None:
        if self._chat_window is not None:
            try:
                self._chat_window.lift()
            except tk.TclError:
                pass
            return
        win = tk.Toplevel(self.win)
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
        win = tk.Toplevel(self.win)
        win.title(f"终端 / CMD · {self.host_name}")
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
        win = tk.Toplevel(self.win)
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
        self._show_toast("批注已开启：在画面上拖动绘制" if self._annotating else "批注已关闭")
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
            return
        width, height = getattr(self, "_last_frame_size", (1280, 720))
        path = recordings_dir() / time.strftime("LanDesk-Client-%Y%m%d-%H%M%S.mp4")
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
        if action in ("shutdown", "reboot"):
            if not messagebox.askyesno("确认", f"确定要{('关闭' if action == 'shutdown' else '重启')}远端电脑吗？", parent=self.win):
                return
        if hasattr(self.client, "send_power"):
            self.client.send_power(action)
            self._show_toast(f"已发送电源操作：{action}")
        self._focus_canvas()

    def _send_wol(self) -> None:
        mac = str(self.info.get("mac") or "")
        if not mac:
            mac = simpledialog.askstring("WOL 开机", "输入远端电脑的 MAC 地址（如 AA:BB:CC:DD:EE:FF）：", parent=self.win) or ""
        if not mac:
            return
        if hasattr(self.client, "send_wol"):
            self.client.send_wol(mac)
            self._show_toast("已发送 WOL 开机包")
        self._focus_canvas()

    def _toggle_fullscreen(self, _event=None) -> str:
        self._fullscreen = not self._fullscreen
        try:
            self.win.attributes("-fullscreen", self._fullscreen)
        except tk.TclError:
            pass
        if self._fullscreen:
            self.toolbar.pack_forget()
            self.status.pack_forget()
            self.banner.pack_forget()
        else:
            self.toolbar.pack(fill="x", side="top", before=self.canvas)
            self.status.pack(fill="x", side="bottom")
            if self.mode == "view":
                self.banner.pack(fill="x", before=self.canvas)
        self.fullscreen_btn.configure(text="退出全屏" if self._fullscreen else "全屏 F11")
        self._focus_canvas()
        if self._last_jpeg is not None:
            self.win.after(50, self._rerender_last)
        return "break"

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
        for after_id in (self._poll_after, self._toast_after, self._resize_after, self._clipboard_after):
            if after_id is not None:
                try:
                    self.win.after_cancel(after_id)
                except tk.TclError:
                    pass
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        self.app.on_viewer_closed(self)
