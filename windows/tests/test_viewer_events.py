"""Viewer event mapping tests using a fake client (no real input injection)."""

import io
import sys
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image

from landesk_core import ui_viewer
from landesk_core.ui_theme import init_theme
from landesk_core.ui_viewer import ViewerWindow


class FakeClient:
    def __init__(self):
        self.calls = []
        self.disconnected = False

    def set_fps(self, fps):
        self.calls.append(("fps", fps))
        return True

    def send_mouse_move(self, x, y):
        self.calls.append(("move", round(x, 3), round(y, 3)))

    def send_mouse_button(self, action, button, x, y):
        self.calls.append(("button", action, button, round(x, 3), round(y, 3)))

    def send_wheel(self, delta):
        self.calls.append(("wheel", delta))

    def send_key(self, action, key):
        self.calls.append(("key", action, key))

    def send_combo(self, keys):
        self.calls.append(("combo", tuple(keys)))

    def send_text(self, text):
        self.calls.append(("text", text))

    def send_clipboard(self, text):
        self.calls.append(("clipboard", text))

    def send_files(self, paths):
        self.calls.append(("files", tuple(paths)))
        return True

    def disconnect(self):
        self.disconnected = True


class FakeApp:
    def __init__(self, root):
        self.root = root
        self.icon_path = None
        self.closed = []

    def center_window(self, win, width, height):
        win.geometry(f"{width}x{height}+40+40")

    def on_viewer_closed(self, viewer):
        self.closed.append(viewer)


def make_jpeg(width=320, height=180):
    image = Image.new("RGB", (width, height), (30, 60, 90))
    buf = io.BytesIO()
    image.save(buf, format="JPEG")
    return buf.getvalue()


def pump(root, seconds=0.1):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    root.update()


def main():
    root = tk.Tk()
    init_theme(root)
    app = FakeApp(root)
    client = FakeClient()
    info = {"mode": "control", "requested_mode": "control", "mode_reason": "", "host_name": "TEST-PC"}
    viewer = ViewerWindow(app, client, info)
    pump(root, 0.2)
    viewer._render_jpeg(make_jpeg())
    pump(root, 0.1)
    ox, oy, dw, dh = viewer._display_rect
    cx, cy = ox + dw // 2, oy + dh // 2
    canvas = viewer.canvas
    canvas.focus_force()
    pump(root, 0.05)

    canvas.event_generate("<Motion>", x=cx, y=cy)
    canvas.event_generate("<ButtonPress-1>", x=cx, y=cy)
    canvas.event_generate("<ButtonRelease-1>", x=cx, y=cy)
    canvas.event_generate("<ButtonPress-3>", x=cx, y=cy)
    canvas.event_generate("<ButtonRelease-3>", x=cx, y=cy)
    canvas.event_generate("<MouseWheel>", delta=120, x=cx, y=cy)
    pump(root, 0.1)
    print("mouse calls:", client.calls)
    def near(value, target=0.5, tol=0.01):
        return abs(value - target) <= tol
    assert any(c[0] == "move" and near(c[1]) and near(c[2]) for c in client.calls)
    assert any(c[0] == "button" and c[1] == "down" and c[2] == "left" and near(c[3]) and near(c[4]) for c in client.calls)
    assert any(c[0] == "button" and c[1] == "up" and c[2] == "left" and near(c[3]) and near(c[4]) for c in client.calls)
    assert any(c[0] == "button" and c[1] == "down" and c[2] == "right" and near(c[3]) and near(c[4]) for c in client.calls)
    assert any(c[0] == "button" and c[1] == "up" and c[2] == "right" and near(c[3]) and near(c[4]) for c in client.calls)
    assert ("wheel", 120) in client.calls

    client.calls.clear()
    # Direct handler calls with synthetic events for deterministic keysym coverage.
    viewer._on_key_press(SimpleNamespace(keysym="a", char="a"))
    viewer._on_key_release(SimpleNamespace(keysym="a", char="a"))
    viewer._on_key_press(SimpleNamespace(keysym="A", char="A"))
    viewer._on_key_release(SimpleNamespace(keysym="A", char="A"))
    viewer._on_key_press(SimpleNamespace(keysym="exclam", char="!"))
    viewer._on_key_release(SimpleNamespace(keysym="exclam", char="!"))
    viewer._on_key_press(SimpleNamespace(keysym="Return", char="\r"))
    viewer._on_key_release(SimpleNamespace(keysym="Return", char="\r"))
    viewer._on_key_press(SimpleNamespace(keysym="Control_L", char=""))
    viewer._on_key_press(SimpleNamespace(keysym="c", char="\x03"))
    viewer._on_key_release(SimpleNamespace(keysym="c", char="\x03"))
    viewer._on_key_release(SimpleNamespace(keysym="Control_L", char=""))
    viewer._on_key_press(SimpleNamespace(keysym="U4E2D", char="中"))
    viewer._on_key_release(SimpleNamespace(keysym="U4E2D", char="中"))
    print("key calls:", client.calls)
    assert ("text", "a") in client.calls
    assert ("text", "A") in client.calls
    assert ("text", "!") in client.calls
    assert ("key", "down", "a") not in client.calls
    assert ("key", "up", "a") not in client.calls
    assert ("key", "down", "enter") in client.calls
    assert ("key", "up", "enter") in client.calls
    assert ("key", "down", "lctrl") in client.calls
    assert ("key", "down", "c") in client.calls
    assert ("key", "up", "c") in client.calls
    assert ("key", "up", "lctrl") in client.calls
    assert ("text", "中") in client.calls

    client.calls.clear()
    viewer.fps_var.set("144")
    viewer._on_fps_change()
    print("fps calls:", client.calls)
    assert ("fps", 144) in client.calls
    assert viewer.fps == 144

    client.calls.clear()
    viewer._send_alt_tab()
    viewer._send_taskmgr()
    viewer._send_win()
    print("toolbar calls:", client.calls)
    assert ("combo", ("alt", "tab")) in client.calls
    assert ("combo", ("ctrl", "shift", "esc")) in client.calls
    assert ("key", "tap", "win") in client.calls

    client.calls.clear()
    drop_result = viewer._on_drop(SimpleNamespace(data="{C:/tmp/a b.txt} C:/tmp/c.txt"))
    print("drop result:", drop_result, client.calls)
    assert drop_result == "copy"
    assert ("files", ("C:/tmp/a b.txt", "C:/tmp/c.txt")) in client.calls

    client.calls.clear()
    viewer.push_event("file", "started", {"name": "a.txt", "index": 1, "total": 2, "size": 100})
    pump(root, 0.1)
    assert "正在发送 1/2" in viewer.status.cget("text")
    viewer.push_event("file", "progress", {"name": "a.txt", "index": 1, "total": 2, "sent": 50, "size": 100})
    pump(root, 0.1)
    assert "50%" in viewer.status.cget("text")
    viewer.push_event("file", "batch_done", {"count": 2, "total_size": 2048})
    pump(root, 0.1)
    assert "已发送 2 个文件" in viewer.status.cget("text")

    original_get = ui_viewer.get_clipboard_text
    original_set = ui_viewer.set_clipboard_text
    clipboard_state = {"value": "local clip"}
    set_calls = []
    ui_viewer.get_clipboard_text = lambda: clipboard_state["value"]
    ui_viewer.set_clipboard_text = lambda text: set_calls.append(text) or True
    try:
        client.calls.clear()
        pump(root, 0.7)
        print("clipboard auto send:", client.calls)
        assert ("clipboard", "local clip") in client.calls
        viewer.push_event("clipboard", "host clip")
        pump(root, 0.1)
        assert set_calls == ["host clip"]
        client.calls.clear()
        pump(root, 0.7)
        assert ("clipboard", "host clip") not in client.calls
    finally:
        ui_viewer.get_clipboard_text = original_get
        ui_viewer.set_clipboard_text = original_set

    # True fullscreen hides toolbar/status and fills the canvas (cover).
    viewer._toggle_fullscreen()
    pump(root, 0.2)
    assert viewer._fullscreen is True
    assert not viewer.toolbar.winfo_ismapped()
    assert not viewer.status.winfo_ismapped()
    assert viewer.fs_btn.winfo_ismapped()
    assert viewer.fs_btn.winfo_width() >= 30
    assert not viewer.fs_exit_btn.winfo_ismapped()
    viewer._collapse_fs_controls()
    pump(root, 0.05)
    assert viewer.fs_btn.winfo_ismapped()
    assert viewer.fs_btn.winfo_width() >= 6
    assert viewer.fs_btn.winfo_height() >= 30
    viewer._expand_fs_controls()
    pump(root, 0.05)
    assert viewer.fs_btn.winfo_width() >= 30
    assert not viewer.fs_exit_btn.winfo_ismapped()
    assert viewer._shortcuts_enabled is False
    assert ViewerWindow._match_shortcut(SimpleNamespace(state=0, keysym="F10", char=""), "F10")
    assert ViewerWindow._match_shortcut(SimpleNamespace(state=4, keysym="m", char="\x0d"), "Ctrl+M")
    assert not ViewerWindow._match_shortcut(SimpleNamespace(state=0, keysym="F10", char=""), "Ctrl+F10")
    viewer._render_jpeg(make_jpeg(320, 180))
    pump(root, 0.1)
    ox, oy, dw, dh = viewer._display_rect
    cw, ch = viewer.canvas.winfo_width(), viewer.canvas.winfo_height()
    print("fullscreen rect:", (ox, oy, dw, dh), "canvas:", (cw, ch))
    assert dw >= cw and dh >= ch
    viewer._toggle_fullscreen()
    pump(root, 0.2)
    assert viewer._fullscreen is False
    assert viewer.toolbar.winfo_ismapped()
    assert viewer.status.winfo_ismapped()
    assert not viewer.fs_btn.winfo_ismapped()
    viewer._render_jpeg(make_jpeg(320, 180))
    pump(root, 0.1)
    ox, oy, dw, dh = viewer._display_rect
    cw, ch = viewer.canvas.winfo_width(), viewer.canvas.winfo_height()
    assert dw <= cw and dh <= ch

    # Mode downgrade event
    viewer.push_event("mode_changed", "view", "已有其他控制端正在操作")
    pump(root, 0.2)
    print("after downgrade:", viewer.mode, viewer.banner.cget("text"))
    assert viewer.mode == "view"
    assert "已降为仅观看" in viewer.banner.cget("text")
    client.calls.clear()
    canvas.event_generate("<Motion>", x=cx, y=cy)
    canvas.event_generate("<ButtonPress-1>", x=cx, y=cy)
    canvas.event_generate("<ButtonRelease-1>", x=cx, y=cy)
    viewer._on_key_press(SimpleNamespace(keysym="a", char="a"))
    pump(root, 0.1)
    assert client.calls == [], client.calls
    assert viewer._on_drop(SimpleNamespace(data="C:/tmp/a.txt")) == "refuse_drop"
    assert client.calls == [], client.calls

    # Closed event should close the viewer without blocking.
    original_showinfo = ui_viewer.messagebox.showinfo
    ui_viewer.messagebox.showinfo = lambda *a, **k: None
    try:
        viewer.push_event("closed", "与远端的连接已断开")
        pump(root, 0.2)
    finally:
        ui_viewer.messagebox.showinfo = original_showinfo
    assert app.closed == [viewer]
    print("RESULT: PASS")
    root.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
