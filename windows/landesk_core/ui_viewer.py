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
from .config import save_config
from .protocol import DEFAULT_FPS, FPS_OPTIONS, clamp01, normalize_fps, normalize_mode, tk_keysym_to_key
from .winapi import get_clipboard_text, set_clipboard_text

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
        self.fullscreen_btn = T.make_button(right, "全屏 F11", self._toggle_fullscreen, kind="secondary", small=True, takefocus=0)
        self.fullscreen_btn.pack(side="left", padx=3, pady=8)
        self.input_buttons: list[tuple[tk.Button, str]] = []
        for text, command in (
            ("发送文字", self._send_text),
            ("发送文件", self._send_files),
            ("Win", self._send_win),
            ("Alt+Tab", self._send_alt_tab),
            ("任务管理器", self._send_taskmgr),
        ):
            button = T.make_button(right, text, command, kind="secondary", small=True, takefocus=0)
            button.pack(side="left", padx=3, pady=8)
            self.input_buttons.append((button, "secondary"))
        self.disconnect_btn = T.make_button(right, "断开", self.close, kind="danger", small=True, takefocus=0)
        self.disconnect_btn.pack(side="left", padx=(6, 0), pady=8)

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
        if self.mode != "control":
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
        if self.mode != "control":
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
        if self.mode != "control":
            return "break"
        norm = self._norm(event) or self._last_norm
        self._last_norm = norm
        if button in self._buttons_down:
            self._buttons_down.discard(button)
            self.client.send_mouse_button("up", button, *norm)
        return "break"

    def _on_wheel(self, event) -> str:
        if self.mode != "control":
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
        if self.mode != "control":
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
        if self.mode != "control":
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
        if self.mode == "control":
            self.client.send_key("tap", "win")
        self._focus_canvas()

    def _send_alt_tab(self) -> None:
        if self.mode == "control":
            self.client.send_combo(["alt", "tab"])
        self._focus_canvas()

    def _send_taskmgr(self) -> None:
        if self.mode == "control":
            self.client.send_combo(["ctrl", "shift", "esc"])
        self._focus_canvas()

    def _send_text(self) -> None:
        if self.mode != "control":
            return
        text = simpledialog.askstring("发送文字", "输入要发送到远端的文字（支持中文）：", parent=self.win)
        if text:
            self.client.send_text(text)
            self._show_toast("已发送文字到远端")
        self._focus_canvas()

    def _send_files(self) -> None:
        if self.mode != "control":
            return
        paths = filedialog.askopenfilenames(title="选择要发送到远端的文件", parent=self.win)
        if paths:
            if self.client.send_files(list(paths)):
                self._set_status(f"正在发送 {len(paths)} 个文件到远端…", T.ACCENT)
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
