"""In-process GUI test: one controller connected to two hosts in tabs."""

import io
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="landesk_multi_test_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from tkinterdnd2 import TkinterDnD

from landesk_core.host_server import HostServer
from landesk_core.ui_app import LanDeskApp
from landesk_core.ui_theme import init_theme
from landesk_core.winapi import set_dpi_awareness


class FakeCapturer:
    max_width = None

    def __init__(self):
        image = Image.new("RGB", (320, 180), (20, 40, 80))
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=70)
        self.jpeg = buf.getvalue()

    def capture(self):
        return self.jpeg, 320, 180


class FakeInjector:
    def snapshot(self):
        return []

    def move(self, nx, ny):
        return True

    def button(self, action, button="left", nx=None, ny=None):
        return True

    def wheel(self, delta):
        return True

    def key(self, action, name):
        return True

    def combo(self, keys):
        return True

    def text(self, text):
        return True

    def clipboard(self, text):
        return True

    def files(self, paths):
        return True

    def release_all(self):
        return None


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
    servers = []
    ports = []
    for name in ("PC-A", "PC-B"):
        port = free_port()
        ports.append(port)
        server = HostServer(
            {"port": port, "allow_control": True, "host_name": name},
            injector=FakeInjector(),
            capturer=FakeCapturer(),
            enable_discovery=False,
            bind_host="127.0.0.1",
            receive_root=Path(tempfile.mkdtemp()),
        )
        server.start()
        servers.append(server)

    def pump(predicate=None, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            root.update()
            if predicate is not None and predicate():
                return True
            time.sleep(0.02)
        root.update()
        return predicate is None or bool(predicate())

    try:
        app.ip_var.set("127.0.0.1")
        app.port_var.set(str(ports[0]))
        app.mode_var.set("control")
        app._on_mode_change()
        app._on_connect()
        assert pump(lambda: app.viewer is not None, 8), "first viewer did not open"
        viewer = app.viewer
        assert pump(lambda: viewer._render_done > 0 or bool(viewer.canvas.find_withtag("frame")), 5), "first frame missing"
        assert viewer.toolbar.cget("bg") == "#F2F3F5", "viewer chrome is not UU light strip style"
        assert viewer.control_btn.cget("bg") == "#007AFF", "control center button is not prominent blue style"

        app.connect_to("127.0.0.1", ports[1], "control")
        assert pump(lambda: len(viewer._panes) == 2, 8), "second session did not open"
        assert pump(lambda: viewer._active.host_name == "PC-B", 3), viewer._active.host_name
        assert pump(lambda: viewer._render_done > 0 or bool(viewer.canvas.find_withtag("frame")), 5), "second frame missing"
        assert len(viewer._tabs) == 2
        pane_a, pane_b = viewer._panes[0], viewer._panes[1]
        assert pane_a.host_name == "PC-A" and pane_b.host_name == "PC-B"

        viewer._activate(pane_a)
        assert pump(lambda: viewer._active is pane_a, 2)
        assert pump(lambda: viewer._render_done > 0 or bool(viewer.canvas.find_withtag("frame")), 5), "first frame missing after switch"
        assert app.client is pane_a.client

        viewer._close_pane(pane_b)
        assert pump(lambda: len(viewer._panes) == 1, 5), "second tab did not close"
        assert app.viewer is viewer and app.client is pane_a.client

        viewer._close_pane(pane_a)
        assert pump(lambda: app.viewer is None, 5), "viewer did not close after last tab"
        print("RESULT: PASS")
        return 0
    finally:
        for server in servers:
            try:
                server.stop()
            except Exception:
                pass
        try:
            app._on_close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
