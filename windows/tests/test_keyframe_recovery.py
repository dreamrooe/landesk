"""Regression tests for keyframe wait recovery and reconnect first-frame latency."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="landesk_keyframe_test_"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from websockets.asyncio.client import connect

from landesk_core.host_server import ClientSession, HostServer, KEYFRAME_MAX_RETRIES
from landesk_core.protocol import DEFAULT_PERMISSIONS, MAX_FRAME_SIZE
from landesk_core.video import VideoEncoder


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class ReconnectCapturer:
    max_width = None

    def __init__(self):
        self.frame = np.zeros((90, 160, 3), dtype=np.uint8)
        self.frame[:, :, 0] = 180
        self.monitor = 0
        self.target_width = None
        self.watermark = ""
        self.calls = 0

    def set_monitor(self, index):
        self.monitor = index

    def set_target_width(self, width):
        self.target_width = width

    def set_watermark(self, text):
        self.watermark = text

    def capture_raw(self):
        self.calls += 1
        return self.frame, 160, 90

    def capture(self):
        return b"", 160, 90


class DummyInjector:
    def release_all(self):
        pass

    def set_monitor_rect(self, rect):
        pass


class KeyframeRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.port = free_port()
        self.capturer = ReconnectCapturer()
        self.server = HostServer(
            {
                "port": self.port,
                "allow_control": True,
                "host_name": "KF-PC",
                "permissions": dict(DEFAULT_PERMISSIONS),
                "virtual_display": "off",
            },
            injector=DummyInjector(),
            capturer=self.capturer,
            enable_discovery=False,
            bind_host="127.0.0.1",
            receive_root=self.root / "receive",
        )
        self.server.start()
        self.sockets = []

    async def asyncTearDown(self):
        for ws in self.sockets:
            try:
                await ws.close()
            except Exception:
                pass
        self.server.stop()
        self.tmpdir.cleanup()

    async def connect_and_wait_first_frame(self, name: str, timeout: float = 1.0) -> float:
        started = time.perf_counter()
        ws = await connect(f"ws://127.0.0.1:{self.port}/", max_size=MAX_FRAME_SIZE)
        self.sockets.append(ws)
        challenge = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
        self.assertEqual(challenge.get("type"), "challenge")
        await ws.send(json.dumps({
            "type": "auth",
            "role": "controller",
            "mode": "view",
            "name": name,
            "codec": "h264",
            "fps": 60,
            "hardware": False,
            "version": "2.5.7",
        }))
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            raw = await asyncio.wait_for(ws.recv(), timeout=max(0.01, deadline - time.perf_counter()))
            if isinstance(raw, bytes):
                return time.perf_counter() - started
            message = json.loads(raw)
            if message.get("type") == "error":
                self.fail(f"connection rejected: {message}")
        self.fail(f"no video frame within {timeout:.2f}s on {name}")

    async def test_quick_reconnect_delivers_first_frame_five_times(self):
        for index in range(5):
            elapsed = await self.connect_and_wait_first_frame(f"Reconnect{index}")
            self.assertLess(elapsed, 1.0, f"connect {index + 1} took {elapsed:.3f}s")
            for ws in list(self.sockets):
                try:
                    await ws.close()
                except Exception:
                    pass
            self.sockets.clear()
            for _ in range(20):
                if not self.server._clients:
                    break
                await asyncio.sleep(0.02)

    async def test_keyframe_wait_cleared_when_keyframe_distributed(self):
        dummy = ClientSession(
            id=998,
            websocket=object(),
            name="dummy",
            ip="127.0.0.1",
            requested_mode="view",
            mode="view",
            codec="h264",
        )
        self.server._clients[dummy.id] = dummy
        try:
            self.server._force_keyframe_for_client(dummy, clear_queue=False)
            self.assertTrue(dummy.needs_keyframe)
            self.server._distribute_frame("h264", b"keyframe", True)
            self.assertFalse(dummy.needs_keyframe)
            self.assertEqual(dummy.keyframe_wait_since, 0.0)
            self.assertEqual(dummy.frame_queue.qsize(), 1)
        finally:
            self.server._clients.pop(dummy.id, None)

    async def test_keyframe_wait_falls_back_after_retries(self):
        dummy = ClientSession(
            id=999,
            websocket=object(),
            name="dummy",
            ip="127.0.0.1",
            requested_mode="view",
            mode="view",
            codec="h264",
            needs_keyframe=True,
            keyframe_wait_since=0.0,
            keyframe_wait_deadline=0.0,
        )
        self.server._clients[dummy.id] = dummy
        dummy.needs_keyframe = True
        dummy.keyframe_wait_since = 1.0
        dummy.keyframe_wait_deadline = 0.1
        dummy.keyframe_retries = KEYFRAME_MAX_RETRIES
        try:
            self.server._recover_keyframe_wait(dummy, now=1.0)
            self.assertFalse(dummy.needs_keyframe)
            self.assertEqual(dummy.keyframe_fallbacks, 1)
        finally:
            self.server._clients.pop(dummy.id, None)

    def test_force_keyframe_across_encoders(self):
        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        for hardware in (False, True):
            for codec in ("h264", "hevc", "av1"):
                encoder = VideoEncoder(160, 90, fps=30, codec=codec, hardware=hardware)
                for _ in range(3):
                    encoder.encode(frame)
                encoder.force_keyframe()
                payload, keyframe = encoder.encode(frame)
                self.assertTrue(payload, f"{codec}/{hardware}/{encoder.encoder_name}")
                self.assertTrue(keyframe, f"force_keyframe failed for {codec}/{hardware}/{encoder.encoder_name}")


if __name__ == "__main__":
    unittest.main()
