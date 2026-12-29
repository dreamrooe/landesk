"""Real-stream viewer presentation benchmark.

Starts HostServer + RemoteClient (H.264 or JPEG) and pushes decoded frames into
a real ViewerWindow, then measures presentation fps at the requested window
size. No personal content is written; the optional motion window is a harmless
animated test card.
"""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from landesk_core.client import RemoteClient  # noqa: E402
from landesk_core.host_server import HostServer  # noqa: E402
from landesk_core.winapi import set_dpi_awareness  # noqa: E402
from landesk_core.ui_theme import init_theme  # noqa: E402
from landesk_core.ui_viewer import ViewerWindow  # noqa: E402


class FakeApp:
    def __init__(self, root):
        self.root = root
        self.icon_path = None
        self.cfg = {}

    def center_window(self, win, w, h):
        pass

    def on_viewer_closed(self, viewer):
        pass


class MotionToplevel:
    def __init__(self, root):
        self.win = tk.Toplevel(root)
        self.win.title("LanDesk 性能基准 - 示例动画")
        self.win.geometry("640x360+60+60")
        self.canvas = tk.Canvas(self.win, bg="#0f172a", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.tick = 0
        self._after = None

    def update(self):
        self.tick += 1
        t = self.tick
        c = self.canvas
        c.delete("all")
        for i in range(8):
            x = (t * (3 + i) + i * 80) % 640
            y = (t * (2 + i) + i * 45) % 360
            c.create_rectangle(x, y, x + 96, y + 58, fill=("#38bdf8", "#22c55e", "#f59e0b", "#ef4444")[i % 4], outline="")
        c.create_text(320, 180, text=f"LanDesk bench {t}", fill="white", font=("Segoe UI", 20, "bold"))

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass


def wait_port(port, timeout=8.0):
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        sock = socket.socket()
        sock.settimeout(0.2)
        try:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        finally:
            sock.close()
        time.sleep(0.05)
    return False


def run_case(codec, width, height, seconds, fps, quality, port, separate_host=True, resolution="native"):
    root = tk.Tk()
    init_theme(root)
    app = FakeApp(root)
    host_proc = None
    host = None
    if separate_host:
        host_proc = subprocess.Popen(
            [sys.executable, str(HERE / "bench_host.py"), "--port", str(port), "--fps", str(fps), "--codec", codec, "--quality", quality, "--resolution", resolution],
            cwd=str(HERE.parent),
        )
        wait_port(port)
    viewer_holder = {"viewer": None, "pending": None}
    connected = threading.Event()
    errors = []
    received = [0]
    lock = threading.Lock()

    def push(kind):
        def callback(payload, fw, fh, seq):
            with lock:
                received[0] += 1
            viewer = viewer_holder["viewer"]
            if viewer is None or viewer._active is None:
                viewer_holder["pending"] = (kind, payload, fw, fh, seq)
                return
            pane = viewer._active
            if kind == "image":
                pane.push_image(payload, fw, fh, seq)
            else:
                pane.push_frame(payload, fw, fh, seq)
        return callback

    def on_state(state, message):
        if state == "connected":
            connected.set()
        elif state == "closed":
            pass

    client = RemoteClient(on_frame=push("frame"), on_image=push("image"), on_state=on_state)

    def connector():
        try:
            client.connect(
                "127.0.0.1", port, "control", "BENCH-CLIENT", timeout=10.0,
                fps=fps, codec=codec, quality=quality, hardware=True, resolution=resolution,
            )
        except Exception as exc:
            errors.append(str(exc))
            connected.set()

    if host is not None:
        host.start()
    motion = None
    root.update()
    thread = threading.Thread(target=connector, daemon=True)
    thread.start()
    deadline = time.perf_counter() + 12.0
    next_motion = time.perf_counter()
    while not connected.is_set() and time.perf_counter() < deadline:
        root.update()
        now = time.perf_counter()
        if now >= next_motion:
            next_motion = now + 1.0 / 60.0
            if motion is not None:
                motion.update()
        time.sleep(0.002)
    connected_at = time.perf_counter()
    info = client.info or {}
    viewer = ViewerWindow(app, client, info)
    viewer_holder["viewer"] = viewer
    viewer.win.geometry(f"{width}x{height}+0+0")
    root.update()
    pane = viewer._active
    state = {
        "phase": "wait",
        "first_at": None,
        "start": None,
        "start_frames": 0,
        "start_received": 0,
        "finish_at": None,
        "result": None,
        "connected_at": connected_at,
    }

    def animate():
        if state["phase"] == "done":
            return
        root.after(16, animate)

    def mouse_tick():
        if state["phase"] == "done":
            return
        client.send_mouse_move(0.5, 0.5)
        root.after(20, mouse_tick)

    def finish():
        now = time.perf_counter()
        if state["start"] is None:
            state["start"] = now
        elapsed = max(0.001, now - state["start"])
        rendered = pane._render_done - state["start_frames"]
        received_count = received[0] - state["start_received"]
        result = {
            "codec": codec,
            "quality": quality,
            "fps_mode": fps,
            "window": f"{width}x{height}",
            "canvas": f"{pane.canvas.winfo_width()}x{pane.canvas.winfo_height()}",
            "seconds": round(elapsed, 2),
            "render_fps": round(rendered / elapsed, 2) if elapsed else 0,
            "render_frames": rendered,
            "receive_fps": round(received_count / elapsed, 2) if elapsed else 0,
            "first_frame_ms": round((state["first_at"] - state["connected_at"]) * 1000.0, 2) if state["first_at"] and state["connected_at"] else None,
            "max_gap_ms": round(pane._render_max_gap_ms, 2),
            "target_fps": info.get("target_fps"),
            "decode_overflows": getattr(client, "_decode_overflows", 0),
            "native": bool(getattr(pane, "_native_video", None)),
            "encoder_name": info.get("encoder_name") or "",
            "error": errors[0] if errors else None,
        }
        state["result"] = result
        state["phase"] = "done"
        try:
            root.quit()
        except Exception:
            pass

    def tick():
        if state["phase"] == "done":
            return
        now = time.perf_counter()
        if state["phase"] == "wait":
            if pane._render_done > 0:
                state["first_at"] = now
                state["start"] = now
                state["start_frames"] = pane._render_done
                state["start_received"] = received[0]
                pane._render_max_gap_ms = 0.0
                pane._render_last_at = now
                state["phase"] = "measure"
                root.after(int(seconds * 1000), finish)
        root.after(5, tick)

    root.after(0, animate)
    root.after(0, mouse_tick)
    root.after(0, tick)
    root.after(12000, finish)
    root.mainloop()
    result = state["result"] or {
        "codec": codec, "window": f"{width}x{height}", "render_fps": 0, "error": errors[0] if errors else "timeout"
    }
    try:
        client.disconnect()
    except Exception:
        pass
    try:
        viewer.close()
    except Exception:
        pass
    if host is not None:
        try:
            host.stop()
        except Exception:
            pass
    if host_proc is not None:
        try:
            host_proc.terminate()
            host_proc.wait(timeout=3)
        except Exception:
            pass
    if motion is not None:
        motion.close()
    try:
        root.destroy()
    except Exception:
        pass
    return result


def main():
    set_dpi_awareness()
    parser = argparse.ArgumentParser()
    parser.add_argument("--codec", default="h264", choices=("h264", "jpeg"))
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--seconds", type=float, default=5.0)
    parser.add_argument("--fps", type=int, default=120)
    parser.add_argument("--quality", default="high")
    parser.add_argument("--resolution", default="1080p")
    parser.add_argument("--port", type=int, default=18790)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--json", default="")
    args = parser.parse_args()
    if args.all:
        results = []
        for codec in ("h264", "jpeg"):
            for width, height in ((1280, 720), (1900, 930)):
                results.append(run_case(codec, width, height, args.seconds, args.fps, args.quality, args.port + len(results), resolution=args.resolution))
        text = json.dumps(results, ensure_ascii=False, indent=2)
    else:
        result = run_case(args.codec, args.width, args.height, args.seconds, args.fps, args.quality, args.port, resolution=args.resolution)
        text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
