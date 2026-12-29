"""In-process GUI flow test: host start -> control viewer -> view-only -> host revokes control."""

import os
import socket
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="landesk_gui_test_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab
from tkinterdnd2 import TkinterDnD

from landesk_core.ui_app import LanDeskApp
from landesk_core.ui_theme import init_theme
from landesk_core.winapi import set_dpi_awareness

OUT = Path(tempfile.gettempdir()) / "landesk_test"
OUT.mkdir(parents=True, exist_ok=True)


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def main():
    set_dpi_awareness()
    root = TkinterDnD.Tk()
    init_theme(root)
    app = LanDeskApp(root, bind_host="127.0.0.1", enable_discovery=False)
    root.update()
    assert app.open_receive_btn is not None
    assert "LanDesk" in app.receive_label.cget("text")
    assert not hasattr(app, "fps_menu") and not hasattr(app, "fps_var")

    def pump(predicate=None, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            root.update()
            if predicate is not None and predicate():
                return True
            time.sleep(0.02)
        root.update()
        return predicate is None or bool(predicate())

    def shot(name):
        root.update()
        time.sleep(0.15)
        root.update()
        ImageGrab.grab().save(OUT / name)

    port = free_port()
    app.host_port_var.set(str(port))
    app._start_host()
    assert app.host_running, "host did not start"
    pump(timeout=0.3)
    print("host started on", port, "status:", app.host_status_label.cget("text"))

    # 1. Control mode connection
    app.ip_var.set("127.0.0.1")
    app.port_var.set(str(port))
    app.mode_var.set("control")
    app._on_mode_change()
    app._on_connect()
    assert pump(lambda: app.viewer is not None, timeout=8), "control viewer did not open"
    viewer = app.viewer
    assert pump(lambda: viewer._render_done > 0 or bool(viewer.canvas.find_withtag("frame")), timeout=5), "no frame rendered"
    pump(timeout=0.8)
    print("control viewer mode:", viewer.mode, "stats:", viewer.stats_label.cget("text"))
    print("host clients:", app.clients_list.get(0), "| pill:", app.header_pill.cget("text"))
    assert viewer.mode == "control"
    assert viewer._dnd_enabled, "drag and drop was not registered"
    assert "控制中" in app.clients_list.get(0)
    assert "120 FPS" in app.clients_list.get(0)
    assert "正在被控" in app.header_pill.cget("text")
    assert hasattr(viewer, "fps_menu")
    viewer.fps_var.set("144")
    viewer._on_fps_change()
    assert pump(lambda: "144 FPS" in app.clients_list.get(0), timeout=3), app.clients_list.get(0)
    shot("landesk_viewer_control.png")

    # 2. View-only connection
    viewer.close()
    assert pump(lambda: app.viewer is None, timeout=5), "viewer did not close"
    pump(timeout=0.4)
    app.mode_var.set("view")
    app._on_mode_change()
    app._on_connect()
    assert pump(lambda: app.viewer is not None, timeout=8), "view viewer did not open"
    viewer = app.viewer
    assert pump(lambda: viewer._render_done > 0 or bool(viewer.canvas.find_withtag("frame")), timeout=5), "no frame rendered in view mode"
    pump(timeout=0.6)
    print("view viewer mode:", viewer.mode, "banner mapped:", viewer.banner.winfo_ismapped(), "banner:", viewer.banner.cget("text"))
    print("host clients:", app.clients_list.get(0))
    assert viewer.mode == "view"
    assert viewer.banner.winfo_ismapped()
    assert "仅观看" in app.clients_list.get(0)
    shot("landesk_viewer_view.png")

    # 3. Host revokes control while a controller is connected
    viewer.close()
    assert pump(lambda: app.viewer is None, timeout=5)
    pump(timeout=0.4)
    app.mode_var.set("control")
    app._on_mode_change()
    app._on_connect()
    assert pump(lambda: app.viewer is not None, timeout=8), "control viewer did not reopen"
    viewer = app.viewer
    assert pump(lambda: viewer._render_done > 0 or bool(viewer.canvas.find_withtag("frame")), timeout=5)
    assert viewer.mode == "control"
    app.allow_control_var.set(False)
    app._on_allow_control_toggle()
    assert pump(lambda: viewer.mode == "view", timeout=4), "viewer was not downgraded"
    pump(timeout=0.5)
    print("after host revoke -> mode:", viewer.mode, "banner:", viewer.banner.cget("text"))
    assert "已降为仅观看" in viewer.banner.cget("text")
    shot("landesk_viewer_downgraded.png")

    viewer.close()
    pump(lambda: app.viewer is None, timeout=5)
    app._stop_host()
    pump(timeout=0.3)
    print("host stopped, running:", app.host_running, "status:", app.host_status_label.cget("text"))
    app._on_close()
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
