"""Host-side adaptive rx_report regression tests (A1)."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from landesk_core.host_server import ClientSession, HostServer
from landesk_core.protocol import quality_bitrate_kbps
from landesk_core.video import VideoEncoder
from test_v2 import FakeRawCapturer, make_frame


class DummyWebsocket:
    async def send(self, data):
        return None


class RxAdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.server = HostServer(
            {
                "port": 0,
                "host_name": "TEST-HOST",
                "fps": 120,
                "allow_control": True,
                "codec": "h264",
                "quality": "high",
                "resolution": "native",
                "hardware": False,
                "color_mode": "420",
                "adaptive_bitrate": True,
            },
            capturer=FakeRawCapturer(),
            enable_discovery=False,
            bind_host="127.0.0.1",
        )
        self.client = ClientSession(
            id=7,
            websocket=DummyWebsocket(),
            name="Tester",
            ip="127.0.0.1",
            requested_mode="control",
            mode="control",
            fps=120,
            effective_fps=120,
            codec="h264",
            quality="high",
            resolution="native",
            hardware=False,
        )
        self.client.connected_at = time.monotonic() - 5.0
        self.server._clients[7] = self.client
        self.server._controller_id = 7
        self.high_bitrate = quality_bitrate_kbps("high")
        self.encoder = VideoEncoder(160, 90, fps=120, crf=20, codec="h264", hardware=False, bitrate_kbps=self.high_bitrate)
        self.server._encoders["h264"] = self.encoder

    def tearDown(self):
        self.server.stop()

    def report(self, fps, dropped=0, decode_ms=1.0, need_keyframe=False):
        self.server._handle_rx_report(
            self.client,
            {
                "rx_fps": fps,
                "dropped": dropped,
                "decode_ms": decode_ms,
                "need_keyframe": need_keyframe,
            },
        )

    def test_connected_at_guard_uses_same_clock(self):
        self.client.connected_at = time.monotonic()
        self.report(20.0)
        self.assertEqual(self.client.effective_fps, 120)
        self.assertEqual(self.server._encoders["h264"].bitrate_kbps, self.high_bitrate)

    def test_bad_reports_degrade_fps_and_bitrate_then_recover(self):
        self.report(40.0)
        self.assertEqual(self.client.effective_fps, 120)
        self.report(40.0)
        self.assertEqual(self.client.effective_fps, 90)
        self.assertLess(self.encoder.bitrate_kbps, self.high_bitrate)

        self.report(30.0)
        self.report(30.0)
        self.assertEqual(self.client.effective_fps, 60)
        self.assertLess(self.encoder.bitrate_kbps, self.high_bitrate)

        self.client.bitrate_recovery_at = time.monotonic() - 10.0
        for _ in range(3):
            self.report(120.0)
        self.assertEqual(self.client.effective_fps, 90)
        self.assertGreater(self.encoder.bitrate_kbps, 5120)
        for _ in range(4):
            self.client.bitrate_recovery_at = time.monotonic() - 10.0
            for _ in range(3):
                self.report(120.0)
        self.assertEqual(self.client.effective_fps, 120)
        self.assertEqual(self.encoder.bitrate_kbps, self.high_bitrate)

    def test_need_keyframe_works_during_connect_guard(self):
        self.client.connected_at = time.monotonic()
        before = self.server._keyframe_requests
        self.report(20.0, need_keyframe=True)
        self.assertTrue(self.client.needs_keyframe)
        self.assertEqual(self.server._keyframe_requests, before + 1)
        self.assertEqual(self.client.effective_fps, 120)

    def test_queue_full_forces_keyframe_immediately(self):
        import asyncio
        self.client.frame_queue = asyncio.Queue(maxsize=1)
        self.client.frame_queue.put_nowait(b"stale")
        self.client.needs_keyframe = False
        before = self.server._keyframe_requests
        self.server._distribute_frame("h264", b"frame", False)
        self.assertTrue(self.client.needs_keyframe)
        self.assertEqual(self.server._keyframe_requests, before + 1)
        self.assertTrue(self.client.frame_queue.empty())

    def test_moderate_lan_fps_jitter_does_not_degrade(self):
        self.report(90.0)
        self.report(90.0)
        self.assertEqual(self.client.effective_fps, 120)
        self.assertEqual(self.encoder.bitrate_kbps, self.high_bitrate)

    def test_udp_loss_and_rtt_reports_degrade_bitrate_and_fps(self):
        bad = {
            "rx_fps": 120.0,
            "dropped": 0,
            "decode_ms": 1.0,
            "need_keyframe": False,
            "loss_rate": 0.05,
            "rtt_ms": 150.0,
        }
        self.server._handle_rx_report(self.client, dict(bad))
        self.assertEqual(self.client.effective_fps, 120)
        self.server._handle_rx_report(self.client, dict(bad))
        self.assertEqual(self.client.effective_fps, 90)
        self.assertLess(self.encoder.bitrate_kbps, self.high_bitrate)
        self.assertEqual(self.client.udp_loss_rate, 0.05)
        self.assertEqual(self.client.udp_rtt_ms, 150.0)

    def test_need_keyframe_emits_real_keyframe(self):
        frame = make_frame()
        self.assertTrue(self.server._encode_raw_frame(frame, 160, 90, 1))
        second = self.server._encode_raw_frame(frame, 160, 90, 2)
        self.assertTrue(second)
        self.assertFalse(second[0][5])
        before = self.server._keyframe_requests
        self.report(120.0, need_keyframe=True)
        self.assertTrue(self.client.needs_keyframe)
        self.assertEqual(self.server._keyframe_requests, before + 1)
        third = self.server._encode_raw_frame(frame, 160, 90, 3)
        self.assertTrue(third)
        self.assertTrue(third[0][5], "encoder did not emit a keyframe after request")


if __name__ == "__main__":
    unittest.main(verbosity=2)
