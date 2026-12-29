"""Helper host process used by bench_render.py."""
from __future__ import annotations

import argparse
import sys
import time
import tkinter as tk
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from landesk_core.host_server import HostServer  # noqa: E402
from landesk_core.winapi import set_dpi_awareness  # noqa: E402


def main():
    set_dpi_awareness()
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--fps", type=int, default=120)
    parser.add_argument("--codec", default="h264")
    parser.add_argument("--quality", default="high")
    parser.add_argument("--resolution", default="native")
    args = parser.parse_args()
    host = HostServer({
        "port": args.port,
        "host_name": "BENCH-HOST",
        "fps": args.fps,
        "allow_control": True,
        "codec": args.codec,
        "quality": args.quality,
        "resolution": args.resolution,
        "hardware": True,
        "color_mode": "420",
        "tls": False,
        "web_client": False,
    }, enable_discovery=False, bind_host="127.0.0.1")
    host.start()
    root = tk.Tk()
    root.title("LanDesk 性能基准 - 示例动画")
    root.geometry("640x360+80+80")
    canvas = tk.Canvas(root, bg="#0f172a", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    state = {"t": 0}

    def draw():
        t = state["t"]
        state["t"] = t + 1
        canvas.delete("all")
        for i in range(8):
            x = (t * (3 + i) + i * 80) % 640
            y = (t * (2 + i) + i * 45) % 360
            canvas.create_rectangle(x, y, x + 96, y + 58, fill=("#38bdf8", "#22c55e", "#f59e0b", "#ef4444")[i % 4], outline="")
        canvas.create_text(320, 180, text=f"LanDesk bench {t}", fill="white", font=("Segoe UI", 20, "bold"))
        root.after(16, draw)

    root.after(0, draw)
    try:
        root.mainloop()
    finally:
        host.stop()


if __name__ == "__main__":
    main()
