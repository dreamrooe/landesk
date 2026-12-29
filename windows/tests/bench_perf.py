"""One-command loopback performance benchmark for LanDesk.

Usage:
    python tests/bench_perf.py --codec h264 --quality high --fps 120 --seconds 10
    python tests/bench_perf.py --codec jpeg --quality high --fps 120 --seconds 10
    python tests/bench_perf.py --motion --json out.json

The host captures this machine's screen. Run only on a machine you own. The
optional motion window draws harmless animated rectangles so benchmarks are
reproducible without opening private content.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from landesk_core.client import RemoteClient  # noqa: E402
from landesk_core.host_server import HostServer  # noqa: E402
from landesk_core.winapi import set_dpi_awareness  # noqa: E402
import landesk_core.video as video_module  # noqa: E402


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = max(0, min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1)))))
    return ordered[index]


class MotionWindow:
    def __init__(self):
        self.root = None
        self._after = None

    def start(self):
        try:
            import tkinter as tk
        except Exception:
            return False
        self.root = tk.Tk()
        self.root.title("LanDesk 性能基准 - 示例动画")
        self.root.geometry("960x540+80+80")
        canvas = tk.Canvas(self.root, bg="#0f172a", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        state = {"t": 0}

        def draw():
            t = state["t"]
            state["t"] = t + 1
            canvas.delete("all")
            for i in range(8):
                x = (t * (3 + i) + i * 90) % 960
                y = (t * (2 + i) + i * 55) % 540
                canvas.create_rectangle(x, y, x + 110, y + 70, fill=("#38bdf8", "#22c55e", "#f59e0b", "#ef4444")[i % 4], outline="")
            canvas.create_text(480, 270, text=f"LanDesk bench frame {t}", fill="white", font=("Segoe UI", 28, "bold"))
            self._after = self.root.after(8, draw)

        draw()
        return True

    def stop(self):
        if self.root is not None:
            try:
                self.root.after_cancel(self._after)
                self.root.destroy()
            except Exception:
                pass
            self.root = None


def run_bench(args) -> dict:
    port = args.port
    config = {
        "port": port,
        "host_name": "BENCH-HOST",
        "fps": args.fps,
        "allow_control": True,
        "codec": args.codec,
        "quality": args.quality,
        "resolution": args.resolution,
        "hardware": not args.no_hardware,
        "color_mode": "420",
        "tls": False,
        "web_client": False,
    }
    host = HostServer(config, enable_discovery=False, bind_host="127.0.0.1")
    capture_times = {}
    lock = threading.Lock()
    original_capture = host._on_capture_frame

    def timed_capture(*items):
        now = time.perf_counter()
        try:
            seq = items[3] if len(items) == 4 else items[4]
            with lock:
                capture_times[seq] = now
                if len(capture_times) > 4096:
                    for key in list(capture_times)[:2048]:
                        capture_times.pop(key, None)
        except Exception:
            pass
        return original_capture(*items)

    host._on_capture_frame = timed_capture
    host._capture_worker.on_frame = timed_capture

    received = []
    decode_ms = []
    recv_times = []
    total_bytes = [0]
    mouse_sent = []
    mouse_echo = []
    frames_lock = threading.Lock()
    original_decode = video_module.VideoDecoder.decode_arrays

    def timed_decode(self, payload, fit=None):
        started = time.perf_counter()
        try:
            return original_decode(self, payload, fit=fit)
        finally:
            with frames_lock:
                decode_ms.append((time.perf_counter() - started) * 1000.0)

    video_module.VideoDecoder.decode_arrays = timed_decode
    connected = threading.Event()
    error = []

    def on_image(image, width, height, seq):
        now = time.perf_counter()
        with frames_lock:
            recv_times.append(now)
            with lock:
                started = capture_times.get(seq)
            if started is not None:
                received.append({"seq": seq, "e2e_ms": (now - started) * 1000.0, "at": now})

    def on_frame(payload, width, height, seq):
        now = time.perf_counter()
        with frames_lock:
            recv_times.append(now)
            with lock:
                started = capture_times.get(seq)
            if started is not None:
                received.append({"seq": seq, "e2e_ms": (now - started) * 1000.0, "at": now})

    def on_state(state, message):
        if state == "connected":
            connected.set()
        elif state == "closed":
            pass

    client = RemoteClient(on_frame=on_frame, on_image=on_image, on_state=on_state)
    original_handle = client._handle_binary

    def timed_handle(raw):
        total_bytes[0] += len(raw)
        return original_handle(raw)

    client._handle_binary = timed_handle
    host.start()
    original_move = host._injector.move

    def timed_move(nx, ny):
        now = time.perf_counter()
        with frames_lock:
            if mouse_sent:
                sent_at = mouse_sent.pop()
                mouse_echo.append((now - sent_at) * 1000.0)
        return original_move(nx, ny)

    host._injector.move = timed_move
    motion = MotionWindow()
    motion_ok = motion.start() if args.motion else False

    def connector():
        try:
            client.connect(
                "127.0.0.1", port, "control", "BENCH-CLIENT",
                timeout=10.0, fps=args.fps, codec=args.codec, quality=args.quality,
                resolution=args.resolution, hardware=not args.no_hardware,
            )
        except Exception as exc:
            error.append(str(exc))
            connected.set()

    thread = threading.Thread(target=connector, name="BenchClient", daemon=True)
    thread.start()
    connected.wait(12.0)
    start = time.perf_counter()
    # Let the capture pipeline settle before recording.
    time.sleep(1.0)
    start_index = len(recv_times)
    start_time = time.perf_counter()
    deadline = time.perf_counter() + args.seconds
    max_gap = 0.0
    last_t = start_time
    next_mouse = time.perf_counter()
    mouse_seq = 0
    while time.perf_counter() < deadline:
        if motion.root is not None:
            try:
                motion.root.update()
            except Exception:
                pass
        now = time.perf_counter()
        if now >= next_mouse:
            next_mouse = now + 0.02
            mouse_seq += 1
            with frames_lock:
                mouse_sent.append(now)
            client.send_mouse_move(0.2 + 0.6 * ((mouse_seq * 37) % 100) / 100.0, 0.2 + 0.6 * ((mouse_seq * 53) % 100) / 100.0)
        time.sleep(0.004)
        with frames_lock:
            now_len = len(recv_times)
        if now_len and now_len > start_index:
            last = recv_times[now_len - 1]
            if last > last_t:
                max_gap = max(max_gap, (last - last_t) * 1000.0)
                last_t = last
    elapsed = time.perf_counter() - start_time
    motion.stop()
    with frames_lock:
        times = recv_times[start_index:]
        frames = list(received)
    with lock:
        # Use receive stats from frames whose capture timestamp is recorded.
        pass

    allocated = sum(max(0, int((b - a) * 1000)) for a, b in zip([start_time] + times[:-1], times))
    fps = (len(times) / elapsed) if elapsed > 0 else 0.0
    e2e = [f["e2e_ms"] for f in frames if start_time <= f["at"] <= start_time + elapsed]
    bytes_sent = total_bytes[0]
    encoder_name = ""
    try:
        encoders = host._encoders
        if encoders:
            encoder_name = ",".join(f"{k}:{v.encoder_name}" for k, v in sorted(encoders.items()))
    except Exception:
        pass
    result = {
        "codec": args.codec,
        "quality": args.quality,
        "fps_mode": args.fps,
        "seconds": args.seconds,
        "capture_fps": round(float(getattr(host._capture_worker, "fps", 0.0) or 0.0), 2),
        "encoded_fps": round(float(getattr(host._capture_worker, "encoded_fps", 0.0) or 0.0), 2),
        "raw_dropped": int(getattr(host._capture_worker, "raw_dropped", 0) or 0),
        "target_fps": host.target_fps,
        "client_fps": getattr(next(iter(host._clients.values()), None), "fps", None),
        "client_effective_fps": getattr(next(iter(host._clients.values()), None), "effective_fps", None),
        "encoder_name": encoder_name,
        "receive_fps": round(fps, 2),
        "received_frames": len(times),
        "bytes_sent": bytes_sent,
        "avg_mbps": round((bytes_sent * 8.0 / max(0.001, elapsed)) / 1_000_000.0, 2),
        "e2e_p50_ms": round(percentile(e2e, 50), 2) if e2e else None,
        "e2e_p95_ms": round(percentile(e2e, 95), 2) if e2e else None,
        "e2e_samples": len(e2e),
        "max_gap_ms": round(max_gap, 2),
        "decode_ms_p50": round(percentile(decode_ms, 50), 2) if decode_ms else None,
        "decode_ms_p95": round(percentile(decode_ms, 95), 2) if decode_ms else None,
        "mouse_echo_p50_ms": round(percentile(mouse_echo, 50), 2) if mouse_echo else None,
        "mouse_echo_p95_ms": round(percentile(mouse_echo, 95), 2) if mouse_echo else None,
        "dropped": sum(getattr(c, "dropped_total", 0) for c in host._clients.values()),
        "motion_window": motion_ok,
        "error": error[0] if error else None,
        "connected_info": {
            "encoder_name": (client.info or {}).get("encoder_name"),
            "codec": (client.info or {}).get("codec"),
        },
    }
    try:
        client.disconnect()
    except Exception:
        pass
    try:
        host.stop()
    except Exception:
        pass
    return result


def main():
    set_dpi_awareness()
    parser = argparse.ArgumentParser()
    parser.add_argument("--codec", default="h264", choices=("h264", "jpeg", "hevc", "av1"))
    parser.add_argument("--quality", default="high")
    parser.add_argument("--fps", type=int, default=120)
    parser.add_argument("--resolution", default="native")
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--no-hardware", action="store_true")
    parser.add_argument("--motion", action="store_true")
    parser.add_argument("--json", default="")
    args = parser.parse_args()
    result = run_bench(args)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
