"""End-to-end check: remote protocol input -> real SendInput -> real Tk window."""

import json
import os
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from websockets.sync.client import connect

from landesk_core.capture import ScreenCapturer
from landesk_core.host_server import HostServer
from landesk_core.input_win import InputInjector
from landesk_core.winapi import get_cursor_pos, get_virtual_screen_rect, set_dpi_awareness


def free_port():
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def main():
    if os.environ.get("LANDESK_ALLOW_REAL_INPUT") != "1":
        print("SKIPPED: set LANDESK_ALLOW_REAL_INPUT=1 to run real SendInput test")
        return 0
    set_dpi_awareness()
    root = tk.Tk()
    root.title("LanDesk Input Test")
    root.geometry("640x360+120+120")
    root.attributes("-topmost", True)
    root.configure(bg="#101820")

    state = {"clicked": 0, "combo": 0}
    button = tk.Button(root, text="Remote Click Target", font=("Segoe UI", 14), command=lambda: state.__setitem__("clicked", state["clicked"] + 1))
    button.place(x=60, y=60, width=300, height=80)
    entry = tk.Entry(root, font=("Segoe UI", 14))
    entry.place(x=60, y=200, width=420, height=50)
    root.bind("<Control-a>", lambda event: state.__setitem__("combo", state["combo"] + 1))
    root.update()
    root.lift()
    root.focus_force()
    root.update()
    time.sleep(0.3)
    root.update()

    port = free_port()
    server = HostServer(
        {"port": port, "allow_control": True, "host_name": "TEST-PC"},
        injector=InputInjector(),
        capturer=ScreenCapturer(),
        enable_discovery=False,
        bind_host="127.0.0.1",
    )
    server.start()
    ws = connect(f"ws://127.0.0.1:{port}/", max_size=8 * 1024 * 1024)
    challenge = json.loads(ws.recv(timeout=3))
    ws.send(
        json.dumps(
            {
                "type": "auth",
                "role": "controller",
                "mode": "control",
                "name": "RealInputTest",
            }
        )
    )
    hello = json.loads(ws.recv(timeout=3))
    assert hello["type"] == "hello_ok" and hello["mode"] == "control", hello

    stop_reader = threading.Event()

    def drain():
        try:
            while not stop_reader.is_set():
                ws.recv(timeout=0.2)
        except Exception:
            pass

    threading.Thread(target=drain, daemon=True).start()

    vx, vy, vw, vh = get_virtual_screen_rect()

    def norm(x, y):
        return (x - vx) / float(vw), (y - vy) / float(vh)

    def pump_until(predicate, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            root.update()
            if predicate():
                return True
            time.sleep(0.02)
        root.update()
        return predicate()

    # 1. Click the Tk button through remote mouse events.
    bx = button.winfo_rootx() + button.winfo_width() // 2
    by = button.winfo_rooty() + button.winfo_height() // 2
    nx, ny = norm(bx, by)
    ws.send(json.dumps({"type": "mouse", "action": "move", "x": nx, "y": ny}))
    time.sleep(0.08)
    ws.send(json.dumps({"type": "mouse", "action": "down", "button": "left", "x": nx, "y": ny}))
    time.sleep(0.05)
    ws.send(json.dumps({"type": "mouse", "action": "up", "button": "left", "x": nx, "y": ny}))
    clicked = pump_until(lambda: state["clicked"] >= 1)
    print("remote click:", clicked, "clicked count:", state["clicked"])

    # 2. Click the Entry and type Unicode text through remote text events.
    ex = entry.winfo_rootx() + entry.winfo_width() // 2
    ey = entry.winfo_rooty() + entry.winfo_height() // 2
    nx, ny = norm(ex, ey)
    ws.send(json.dumps({"type": "mouse", "action": "click", "button": "left", "x": nx, "y": ny}))
    pump_until(lambda: root.focus_get() is entry, timeout=1.5)
    time.sleep(0.1)
    ws.send(json.dumps({"type": "text", "text": "LanDesk 中文输入测试 123"}, ensure_ascii=False))
    typed = pump_until(lambda: entry.get() == "LanDesk 中文输入测试 123", timeout=3.0)
    print("remote text:", typed, "entry:", repr(entry.get()))

    # 3. Send Ctrl+A combo and check the Tk binding fired.
    ws.send(json.dumps({"type": "combo", "keys": ["ctrl", "a"]}))
    combo = pump_until(lambda: state["combo"] >= 1, timeout=2.0)
    print("remote combo:", combo, "combo count:", state["combo"])

    # 4. Ctrl+A selected the whole entry, so a BackSpace tap should clear it.
    ws.send(json.dumps({"type": "key", "action": "tap", "key": "backspace"}))
    backspace = pump_until(lambda: entry.get() == "", timeout=2.0)
    print("remote key tap:", backspace, "entry:", repr(entry.get()))

    stop_reader.set()
    try:
        ws.close()
    except Exception:
        pass
    server.stop()
    root.destroy()
    ok = clicked and typed and combo and backspace
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
