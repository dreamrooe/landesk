"""Loopback benchmark: UDP video vs WebSocket/TCP video, with optional UDP loss.

Run from windows/:  python tests/bench_udp_vs_tcp.py
The same script can target a real LAN peer by adapting start_server()/connect.
"""

from __future__ import annotations

import json
import os
import select
import socket
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="landesk_udp_bench_"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from landesk_core.client import RemoteClient
from landesk_core.host_server import HostServer
from landesk_core.protocol import DEFAULT_PERMISSIONS


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class BenchCapturer:
    max_width = None

    def __init__(self):
        rng = np.random.default_rng(1234)
        self.frames = [rng.integers(0, 256, (360, 640, 3), dtype=np.uint8) for _ in range(8)]
        self.index = 0
        self.monitor = 0
        self.target_width = None
        self.watermark = ""

    def set_monitor(self, index):
        self.monitor = index

    def set_target_width(self, width):
        self.target_width = width

    def set_watermark(self, text):
        self.watermark = text

    def capture_raw(self):
        frame = self.frames[self.index % len(self.frames)]
        self.index += 1
        return frame, 640, 360

    def capture(self):
        return b"", 640, 360


class BenchInjector:
    def release_all(self):
        pass

    def set_monitor_rect(self, rect):
        pass


class UdpLossRelay:
    """Full-duplex UDP relay that drops video fragments at a fixed rate."""

    def __init__(self, target_host: str, target_port: int, loss_rate: float):
        self.target_host = target_host
        self.target_port = target_port
        self.loss_rate = loss_rate
        self._rng = __import__("random").Random(9)
        self._stop = threading.Event()
        self._front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._front.bind(("0.0.0.0", 0))
        self.port = self._front.getsockname()[1]
        self._front.setblocking(False)
        self._back = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._back.bind(("0.0.0.0", 0))
        self._back.setblocking(False)
        self._client_addr = None
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _drop(self, data: bytes) -> bool:
        if self.loss_rate <= 0:
            return False
        if len(data) < 4 or data[:4] != b"LDU1":
            return False
        return self._rng.random() < self.loss_rate

    def _loop(self):
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select([self._front, self._back], [], [], 0.1)
            except Exception:
                break
            for sock in ready:
                try:
                    data, addr = sock.recvfrom(65535)
                except OSError:
                    continue
                if self._drop(data):
                    continue
                try:
                    if sock is self._front:
                        self._client_addr = addr
                        self._back.sendto(data, (self.target_host, self.target_port))
                    elif self._client_addr is not None:
                        self._front.sendto(data, self._client_addr)
                except OSError:
                    pass

    def close(self):
        self._stop.set()
        try:
            self._front.close()
            self._back.close()
        except Exception:
            pass


def pct(values, ratio):
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round((len(ordered) - 1) * ratio)))]


def run_case(name: str, transport: str, loss_rate: float, duration: float = 4.0) -> dict:
    host = os.environ.get("LANDESK_BENCH_HOST", "127.0.0.1")
    bind_host = "127.0.0.1" if host == "127.0.0.1" else "0.0.0.0"
    port = free_port()
    server = HostServer(
        {
            "port": port,
            "allow_control": True,
            "host_name": "BENCH-UDP",
            "permissions": dict(DEFAULT_PERMISSIONS),
            "virtual_display": "off",
            "fps": 60,
            "quality": "high",
            "hardware": False,
        },
        injector=BenchInjector(),
        capturer=BenchCapturer(),
        enable_discovery=False,
        bind_host=bind_host,
        receive_root=Path(tempfile.mkdtemp()) / "recv",
    )
    server.start()
    relay = None
    send_times: dict[int, float] = {}
    lock = threading.Lock()
    original_distribute = server._distribute_frame

    def timed_distribute(codec, frame, keyframe, seq=None):
        if seq is None:
            seq = int.from_bytes(frame[4:8], "big") if len(frame) >= 8 else 0
        with lock:
            send_times[int(seq)] = time.perf_counter()
        original_distribute(codec, frame, keyframe, seq)

    server._distribute_frame = timed_distribute
    received = []
    first = threading.Event()

    def on_frame(payload, width, height, seq):
        now = time.perf_counter()
        with lock:
            received.append((int(seq), now))
        first.set()

    client = RemoteClient(on_frame=on_frame)
    if loss_rate > 0 and transport == "auto":
        relay = UdpLossRelay(host, server.udp_port, loss_rate)
        original_text = client._handle_text

        def patched_text(raw):
            try:
                message = json.loads(raw)
                if isinstance(message, dict) and message.get("type") == "udp_ready":
                    message["port"] = relay.port
                    raw = json.dumps(message)
            except ValueError:
                pass
            original_text(raw)

        client._handle_text = patched_text
    try:
        started = time.perf_counter()
        client.connect(
            host,
            port,
            "view",
            f"Bench-{name}",
            5.0,
            60,
            "",
            "",
            False,
            "",
            "h264",
            "high",
            "native",
            "420",
            False,
            0,
            20,
            0,
            False,
            False,
            transport,
        )
        first.wait(2.0)
        time.sleep(0.3)
        measure_start = time.perf_counter()
        time.sleep(duration)
        measure_end = time.perf_counter()
        with lock:
            window = [(seq, ts) for seq, ts in received if measure_start <= ts <= measure_end]
            latencies = [(ts - send_times[seq]) * 1000.0 for seq, ts in window if seq in send_times]
        elapsed = max(0.001, measure_end - measure_start)
        stats = {
            "name": name,
            "transport": client.info.get("transport"),
            "requested": transport,
            "loss_rate_requested": loss_rate,
            "frames": len(window),
            "fps": round(len(window) / elapsed, 1),
            "lat_p50_ms": round(pct(latencies, 0.5), 2),
            "lat_p95_ms": round(pct(latencies, 0.95), 2),
            "lat_max_ms": round(max(latencies) if latencies else 0.0, 2),
            "nacks_sent": int(getattr(client, "_udp_nacks_sent", 0)),
            "udp_loss_rate": round(float(client.diag_snapshot().get("udp_loss_rate") or 0.0), 4),
            "host_retransmits": sum(int(c.udp_retransmits) for c in server._clients.values()),
        }
        return stats
    finally:
        try:
            client.disconnect()
        except Exception:
            pass
        try:
            server.stop()
        except Exception:
            pass
        if relay is not None:
            relay.close()


def main():
    cases = [
        ("TCP", "tcp", 0.0),
        ("UDP 0%", "auto", 0.0),
        ("UDP 1%", "auto", 0.01),
        ("UDP 3%", "auto", 0.03),
    ]
    print(f"{'case':<8} {'transport':<9} {'fps':>6} {'p50ms':>7} {'p95ms':>7} {'maxms':>7} {'nacks':>6} {'retx':>6} {'loss%':>7}")
    for name, transport, loss in cases:
        stats = run_case(name, transport, loss)
        print(
            f"{stats['name']:<8} {str(stats['transport']):<9} {stats['fps']:>6.1f} "
            f"{stats['lat_p50_ms']:>7.2f} {stats['lat_p95_ms']:>7.2f} {stats['lat_max_ms']:>7.2f} "
            f"{stats['nacks_sent']:>6d} {stats['host_retransmits']:>6d} {stats['udp_loss_rate']*100:>7.2f}"
        )


if __name__ == "__main__":
    main()
