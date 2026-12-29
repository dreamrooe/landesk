"""Separate-process client used by bench_cross.py."""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from landesk_core.client import RemoteClient  # noqa: E402
from landesk_core.winapi import set_dpi_awareness  # noqa: E402


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = max(0, min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1)))))
    return ordered[index]


def main():
    set_dpi_awareness()
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--codec", default="h264")
    parser.add_argument("--fps", type=int, default=120)
    parser.add_argument("--quality", default="high")
    parser.add_argument("--resolution", default="native")
    parser.add_argument("--seconds", type=float, default=5.0)
    args = parser.parse_args()
    received = []
    host_stats = {}
    lock = threading.Lock()
    connected = threading.Event()

    def on_image(image, width, height, seq):
        with lock:
            received.append(time.perf_counter())

    def on_frame(payload, width, height, seq):
        with lock:
            received.append(time.perf_counter())

    def on_state(state, _message):
        if state == "connected":
            connected.set()

    def on_host_stats(payload):
        if isinstance(payload, dict):
            with lock:
                host_stats.update(payload)

    client = RemoteClient(
        on_frame=on_frame,
        on_image=on_image,
        on_state=on_state,
        on_host_stats=on_host_stats,
    )

    def connect():
        try:
            client.connect(
                "127.0.0.1", args.port, "view", "BENCH-CLIENT",
                timeout=10.0, fps=args.fps, codec=args.codec,
                quality=args.quality, hardware=True, resolution=args.resolution,
            )
        except Exception as exc:
            print(json.dumps({"error": str(exc)}))
            connected.set()
            raise SystemExit(0)

    thread = threading.Thread(target=connect, daemon=True)
    thread.start()
    connected.wait(12.0)
    time.sleep(1.0)
    with lock:
        start_index = len(received)
        host_stats.clear()
    started = time.perf_counter()
    time.sleep(args.seconds)
    elapsed = max(0.001, time.perf_counter() - started)
    with lock:
        times = received[start_index:]
        stats = dict(host_stats)
    result = {
        "seconds": round(elapsed, 2),
        "receive_fps": round(len(times) / elapsed, 2),
        "received_frames": len(times),
        "host_stats": stats,
    }
    try:
        client.disconnect()
    except Exception:
        pass
    print(json.dumps(result))


if __name__ == "__main__":
    main()
