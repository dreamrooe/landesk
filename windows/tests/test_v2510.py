"""Tests for v2.5.10: snap layout geometry, input priority, 444 defaults and render scaling."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="landesk_v2510_test_"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from landesk_core import input_win
from landesk_core.client import RemoteClient
from landesk_core.config import default_config, load_config, save_config
from landesk_core.host_server import ClientSession, HostServer
from landesk_core.input_win import InputWorker
from landesk_core.net_util import enable_tcp_nodelay
from landesk_core.protocol import WINDOWS_DEFAULT_COLOR_MODE, normalize_color_mode
from landesk_core.render_geometry import SCALE_LANCZOS, SCALE_NEAREST, SCALE_NONE, compute_render_geometry
from landesk_core.snap_layout import (
    MAIN_WINDOW_ZONES,
    SNAP_EDGE_PX,
    ZONE_BOTTOM_LEFT,
    ZONE_BOTTOM_RIGHT,
    ZONE_LEFT,
    ZONE_MAXIMIZE,
    ZONE_RIGHT,
    ZONE_TOP_LEFT,
    ZONE_TOP_RIGHT,
    restore_drag_rect,
    snap_zone_at,
    zone_rect,
)
from landesk_core.video import VideoEncoder


class SnapLayoutTests(unittest.TestCase):
    def test_edges_within_8px(self):
        work = (0, 0, 1920, 1040)
        self.assertEqual(snap_zone_at(0, 500, work), ZONE_LEFT)
        self.assertEqual(snap_zone_at(8, 500, work), ZONE_LEFT)
        self.assertIsNone(snap_zone_at(9, 500, work))
        self.assertEqual(snap_zone_at(1912, 500, work), ZONE_RIGHT)
        self.assertEqual(snap_zone_at(1925, 500, work), ZONE_RIGHT)
        self.assertIsNone(snap_zone_at(1900, 500, work))
        self.assertEqual(snap_zone_at(960, 0, work), ZONE_MAXIMIZE)
        self.assertEqual(snap_zone_at(960, 8, work), ZONE_MAXIMIZE)
        self.assertIsNone(snap_zone_at(960, 9, work))
        # Bottom edge alone is not a snap target (Windows behaviour).
        self.assertIsNone(snap_zone_at(960, 1035, work))

    def test_corners_are_quarters(self):
        work = (0, 0, 1920, 1040)
        self.assertEqual(snap_zone_at(4, 4, work), ZONE_TOP_LEFT)
        self.assertEqual(snap_zone_at(1916, 4, work), ZONE_TOP_RIGHT)
        self.assertEqual(snap_zone_at(4, 1036, work), ZONE_BOTTOM_LEFT)
        self.assertEqual(snap_zone_at(1916, 1036, work), ZONE_BOTTOM_RIGHT)
        self.assertEqual(snap_zone_at(-2, 500, work), ZONE_LEFT)

    def test_zone_rects(self):
        work = (100, 50, 1920, 1040)
        self.assertEqual(zone_rect(ZONE_LEFT, work), (100, 50, 960, 1040))
        self.assertEqual(zone_rect(ZONE_RIGHT, work), (1060, 50, 960, 1040))
        self.assertEqual(zone_rect(ZONE_MAXIMIZE, work), (100, 50, 1920, 1040))
        self.assertEqual(zone_rect(ZONE_TOP_LEFT, work), (100, 50, 960, 520))
        self.assertEqual(zone_rect(ZONE_TOP_RIGHT, work), (1060, 50, 960, 520))
        self.assertEqual(zone_rect(ZONE_BOTTOM_LEFT, work), (100, 570, 960, 520))
        self.assertEqual(zone_rect(ZONE_BOTTOM_RIGHT, work), (1060, 570, 960, 520))

    def test_odd_work_area_sizes_cover_exact_area(self):
        work = (0, 0, 1921, 1041)
        left = zone_rect(ZONE_LEFT, work)
        right = zone_rect(ZONE_RIGHT, work)
        self.assertEqual(left[0], 0)
        self.assertEqual(right[0] + right[2], 1921)
        self.assertEqual(left[2] + right[2], 1921)
        bottom = zone_rect(ZONE_BOTTOM_RIGHT, work)
        self.assertEqual(bottom[1] + bottom[3], 1041)

    def test_multi_monitor_work_area(self):
        # Secondary monitor to the right with a taskbar at the bottom.
        work2 = (1920, 0, 1280, 984)
        self.assertEqual(snap_zone_at(1920, 400, work2), ZONE_LEFT)
        self.assertEqual(snap_zone_at(1923, 400, work2), ZONE_LEFT)
        self.assertIsNone(snap_zone_at(1932, 400, work2))
        self.assertEqual(snap_zone_at(3195, 400, work2), ZONE_RIGHT)
        self.assertEqual(snap_zone_at(2560, 2, work2), ZONE_MAXIMIZE)
        self.assertEqual(zone_rect(ZONE_LEFT, work2), (1920, 0, 640, 984))
        self.assertEqual(zone_rect(ZONE_RIGHT, work2), (2560, 0, 640, 984))
        # Primary monitor still uses its own work area.
        work1 = (0, 0, 1920, 1040)
        self.assertEqual(snap_zone_at(1916, 400, work1), ZONE_RIGHT)
        self.assertEqual(zone_rect(ZONE_RIGHT, work1), (960, 0, 960, 1040))

    def test_main_window_allows_only_half_and_maximize(self):
        work = (0, 0, 1920, 1040)
        self.assertEqual(snap_zone_at(4, 500, work, allowed=MAIN_WINDOW_ZONES), ZONE_LEFT)
        self.assertEqual(snap_zone_at(1916, 500, work, allowed=MAIN_WINDOW_ZONES), ZONE_RIGHT)
        self.assertEqual(snap_zone_at(960, 2, work, allowed=MAIN_WINDOW_ZONES), ZONE_MAXIMIZE)
        self.assertIsNone(snap_zone_at(4, 4, work, allowed=MAIN_WINDOW_ZONES))
        self.assertIsNone(snap_zone_at(1916, 1036, work, allowed=MAIN_WINDOW_ZONES))

    def test_restore_drag_rect_keeps_cursor_ratio(self):
        normal = (200, 150, 1200, 800)
        x, y, w, h = restore_drag_rect(normal, 960, 20, 0.25, 20.0)
        self.assertEqual((w, h), (1200, 800))
        self.assertEqual(x, 960 - 300)
        self.assertEqual(y, 0)
        x2, y2, _, _ = restore_drag_rect(normal, 1900, 30, 1.0, 30.0)
        self.assertEqual(x2, 700)
        self.assertEqual(y2, 0)

    def test_edge_constant_is_8(self):
        self.assertEqual(SNAP_EDGE_PX, 8)


class RenderGeometryTests(unittest.TestCase):
    def test_one_to_one_when_frame_fits(self):
        geo = compute_render_geometry(1920, 1080, 2560, 1440)
        self.assertEqual((geo.dw, geo.dh, geo.ox, geo.oy), (1920, 1080, 320, 180))
        self.assertEqual(geo.scale_mode, SCALE_NONE)

    def test_small_frame_is_never_upscaled_in_window_mode(self):
        geo = compute_render_geometry(960, 540, 1920, 1040)
        self.assertEqual((geo.dw, geo.dh), (960, 540))
        self.assertEqual(geo.scale_mode, SCALE_NONE)
        self.assertEqual(geo.ox, (1920 - 960) // 2)

    def test_larger_frame_uses_lanczos(self):
        geo = compute_render_geometry(1920, 1080, 1016, 600)
        self.assertLess(geo.dw, 1920)
        self.assertLessEqual(geo.dw, 1016)
        self.assertLessEqual(geo.dh, 600)
        self.assertEqual(geo.scale_mode, SCALE_LANCZOS)

    def test_integer_downscale_uses_nearest(self):
        geo = compute_render_geometry(1920, 1080, 960, 540)
        self.assertEqual((geo.dw, geo.dh), (960, 540))
        self.assertEqual(geo.scale_mode, SCALE_NEAREST)

    def test_fullscreen_cover(self):
        geo = compute_render_geometry(1920, 1080, 2560, 1440, fullscreen=True)
        self.assertEqual((geo.dw, geo.dh), (2560, 1440))
        self.assertEqual(geo.scale_mode, SCALE_LANCZOS)
        geo2 = compute_render_geometry(1280, 720, 2560, 1440, fullscreen=True)
        self.assertEqual((geo2.dw, geo2.dh), (2560, 1440))
        self.assertEqual(geo2.scale_mode, SCALE_NEAREST)
        geo3 = compute_render_geometry(1920, 1080, 1920, 1080, fullscreen=True)
        self.assertEqual(geo3.scale_mode, SCALE_NONE)

    def test_no_bilinear_in_render_paths(self):
        viewer_src = (Path(__file__).resolve().parents[1] / "landesk_core" / "ui_viewer.py").read_text(encoding="utf-8")
        capture_src = (Path(__file__).resolve().parents[1] / "landesk_core" / "capture.py").read_text(encoding="utf-8")
        self.assertNotIn("Resampling.BILINEAR", viewer_src)
        self.assertNotIn("Resampling.BILINEAR", capture_src)
        self.assertNotIn('interpolation="BILINEAR"', viewer_src)


class ColorModeDefaultTests(unittest.TestCase):
    def test_windows_default_is_444(self):
        self.assertEqual(WINDOWS_DEFAULT_COLOR_MODE, "444")
        self.assertEqual(default_config()["color_mode"], "444")
        self.assertEqual(normalize_color_mode(None, "420"), "420")
        client = RemoteClient()
        self.assertEqual(client._color_mode, "444")
        self.assertEqual(inspect.signature(RemoteClient.connect).parameters["color_mode"].default, "444")

    def test_old_config_migrates_to_444_but_explicit_420_stays(self):
        tmp = tempfile.mkdtemp(prefix="landesk_cfg_test_")
        old_appdata = os.environ.get("APPDATA")
        try:
            os.environ["APPDATA"] = tmp
            cfg = default_config()
            cfg["color_mode"] = "420"
            cfg.pop("color_mode_explicit", None)
            save_config(cfg)
            self.assertEqual(load_config()["color_mode"], "444")
            cfg["color_mode"] = "420"
            cfg["color_mode_explicit"] = True
            save_config(cfg)
            self.assertEqual(load_config()["color_mode"], "420")
        finally:
            if old_appdata is not None:
                os.environ["APPDATA"] = old_appdata

    def test_encoder_falls_back_to_420_when_444_unavailable(self):
        original = VideoEncoder._open_with
        seen = []

        def fake_open(self, encoder_name):
            seen.append(self._pix_fmt())
            if self._pix_fmt() == "yuv444p":
                raise RuntimeError("444 unsupported")
            return original(self, encoder_name)

        with mock.patch.object(VideoEncoder, "_open_with", fake_open):
            encoder = VideoEncoder(160, 90, fps=30, codec="h264", hardware=False, color_mode="444")
        self.assertTrue(encoder.color_fallback)
        self.assertEqual(encoder.color_mode, "420")
        self.assertEqual(encoder.requested_color_mode, "444")
        self.assertIn("yuv444p", seen)
        self.assertIn("yuv420p", seen)
        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        payload, keyframe = encoder.encode(frame)
        self.assertTrue(payload)
        self.assertTrue(keyframe)


class EncoderLatencyRegressionTests(unittest.TestCase):
    def test_forced_keyframe_does_not_reopen_encoder(self):
        from landesk_core import video as video_module
        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        for hardware in (False, True):
            calls = []
            original = video_module.VideoEncoder._open_with

            def counting_open(self, encoder_name):
                calls.append(encoder_name)
                return original(self, encoder_name)

            with mock.patch.object(video_module.VideoEncoder, "_open_with", counting_open):
                encoder = VideoEncoder(160, 90, fps=30, crf=18, codec="h264", hardware=hardware, color_mode="444")
                first, key1 = encoder.encode(frame)
                second, key2 = encoder.encode(frame)
                self.assertTrue(first and key1)
                self.assertTrue(second)
                opens_before = len(calls)
                encoder.force_keyframe()
                third, key3 = encoder.encode(frame)
                self.assertTrue(third)
                self.assertTrue(key3, f"forced keyframe not emitted ({encoder.encoder_name})")
                self.assertEqual(len(calls), opens_before, "force_keyframe must not reopen the encoder")

    def test_adaptive_bitrate_does_not_rebuild_encoder(self):
        from test_v2 import FakeRawCapturer

        server = HostServer(
            {
                "port": 0,
                "host_name": "TEST-HOST",
                "fps": 60,
                "codec": "h264",
                "quality": "high",
                "resolution": "native",
                "hardware": False,
                "color_mode": "444",
            },
            capturer=FakeRawCapturer(),
            enable_discovery=False,
            bind_host="127.0.0.1",
        )
        client = ClientSession(
            id=9,
            websocket=object(),
            name="Tester",
            ip="127.0.0.1",
            requested_mode="control",
            mode="control",
            codec="h264",
            quality="high",
            resolution="native",
            hardware=False,
            color_mode="444",
        )
        server._clients[9] = client
        server._controller_id = 9
        try:
            frame = np.zeros((90, 160, 3), dtype=np.uint8)
            first = server._encode_raw_frame(frame, 160, 90, 1)
            self.assertTrue(first)
            encoder = server._encoders["h264"]
            self.assertEqual(server._encoder_rebuilds, 1)
            encoder.set_bitrate(500)
            second = server._encode_raw_frame(frame, 160, 90, 2)
            self.assertTrue(second)
            self.assertIs(server._encoders["h264"], encoder, "adaptive bitrate must not rebuild the encoder")
            self.assertEqual(server._encoder_rebuilds, 1)
        finally:
            server._clients.clear()
            server._controller_id = None
            server._input_worker.stop()

    def test_444_decode_reports_backend_and_fallback(self):
        from landesk_core.video import VideoDecoder
        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        frame[:, :, 0] = 200
        encoder = VideoEncoder(160, 90, fps=30, codec="h264", hardware=False, color_mode="444")
        payload, _ = encoder.encode(frame)
        decoder = VideoDecoder("h264", hardware=True)
        decoded = decoder.decode_arrays(payload)
        self.assertEqual(len(decoded), 1)
        self.assertEqual(decoded[0].format, "bgra")
        self.assertEqual(decoded[0].array.shape, (90, 160, 4))
        if decoder.hw_fallback:
            self.assertTrue(decoder.backend_label.endswith("(sw)"))
            self.assertTrue(decoder.hw_fallback_reason)


class FakeInjector:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def _add(self, *args):
        with self.lock:
            self.calls.append(args)

    def snapshot(self):
        with self.lock:
            return list(self.calls)

    def move(self, nx, ny):
        self._add("move", nx, ny)
        return True

    def move_relative(self, dx, dy):
        self._add("move_relative", dx, dy)
        return True

    def button(self, action, button="left", nx=None, ny=None):
        self._add("button", action, button, nx, ny)
        return True

    def wheel(self, delta):
        self._add("wheel", delta)
        return True

    def key(self, action, name):
        self._add("key", action, name)
        return True

    def combo(self, keys):
        self._add("combo", tuple(keys))
        return True

    def text(self, value):
        self._add("text", value)
        return True

    def release_all(self):
        self._add("release_all")


class InputWorkerTests(unittest.TestCase):
    def test_priority_coalescing_and_immediate_injection(self):
        fake = FakeInjector()
        acked = []
        priority_calls = []

        def fake_priority():
            priority_calls.append(threading.current_thread().name)
            return True

        with mock.patch.object(input_win, "set_current_thread_high_priority", fake_priority):
            worker = InputWorker(fake, high_priority=True, on_ack=lambda *a: acked.append(a))
            try:
                self.assertTrue(worker.priority_applied)
                deadline = time.monotonic() + 1.0
                while not priority_calls and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertEqual(priority_calls, ["LanDeskInput"])
                started = time.perf_counter()
                worker.submit("key", ("down", "a"), ("c1", 1.0))
                worker.submit("move", ("abs", 0.1, 0.1), ("c1", 2.0))
                worker.submit("move", ("abs", 0.2, 0.2), ("c1", 3.0))
                worker.submit("move", ("abs", 0.3, 0.3), ("c1", 4.0))
                worker.submit("button", ("down", "left", 0.3, 0.3), ("c1", 5.0))
                deadline = time.monotonic() + 1.5
                while time.monotonic() < deadline:
                    with fake.lock:
                        if len(fake.calls) >= 3:
                            break
                    time.sleep(0.005)
                elapsed = time.perf_counter() - started
                calls = fake.snapshot()
                self.assertEqual(calls[0], ("key", "down", "a"))
                self.assertEqual(calls[1], ("move", 0.3, 0.3))
                self.assertEqual(calls[2], ("button", "down", "left", 0.3, 0.3))
                self.assertLess(elapsed, 0.5, "input injection must not add artificial delay")
                self.assertGreaterEqual(worker.stats()["coalesced"], 2)
                self.assertGreaterEqual(worker.stats()["processed"], 3)
                self.assertEqual(worker.stats()["priority"], True)
                deadline = time.monotonic() + 1.0
                while len(acked) < 3 and time.monotonic() < deadline:
                    time.sleep(0.005)
                # The three queued moves collapse into one latest-position ack.
                self.assertEqual(len(acked), 3)
                self.assertEqual(acked[-1][0], ("c1", 5.0))
                self.assertTrue(acked[-1][1])
                self.assertGreaterEqual(acked[-1][2], 0.0)
                self.assertGreaterEqual(acked[-1][3], 0.0)
            finally:
                worker.stop()

    def test_clear_pending(self):
        gate = threading.Event()
        fake = FakeInjector()
        with mock.patch.object(input_win, "set_current_thread_high_priority", lambda: True):
            worker = InputWorker(fake, high_priority=True)
            try:
                worker.submit("key", ("down", "a"), None)
                worker.submit("key", ("down", "b"), None)
                worker.submit("key", ("down", "c"), None)
                cleared = worker.clear_pending()
                self.assertGreaterEqual(cleared, 0)
                self.assertEqual(worker.pending(), 0)
            finally:
                worker.stop()
        gate.set()

    def test_default_priority_helper_does_not_raise(self):
        self.assertIn(input_win.set_current_thread_high_priority(), (True, False))


class HostInputPathTests(unittest.TestCase):
    def test_host_routes_input_through_worker_and_acks(self):
        from test_v2 import FakeRawCapturer

        async def run():
            server = HostServer(
                {
                    "port": 0,
                    "host_name": "TEST-HOST",
                    "fps": 120,
                    "allow_control": True,
                    "codec": "h264",
                    "quality": "high",
                    "resolution": "native",
                    "hardware": False,
                    "color_mode": "444",
                },
                injector=FakeInjector(),
                capturer=FakeRawCapturer(),
                enable_discovery=False,
                bind_host="127.0.0.1",
            )
            sent = []

            class DummyWS:
                async def send(self, data):
                    sent.append(data)

            client = ClientSession(
                id=3,
                websocket=DummyWS(),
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
                color_mode="444",
            )
            server._clients[3] = client
            server._controller_id = 3
            server._loop = asyncio.get_running_loop()
            try:
                t0 = time.perf_counter()
                await server._handle_message(client, json.dumps({"type": "mouse", "action": "move", "x": 0.5, "y": 0.25, "t": t0}))
                await server._handle_message(client, json.dumps({"type": "key", "action": "tap", "key": "a", "t": t0 + 1}))
                deadline = time.monotonic() + 1.5
                while time.monotonic() < deadline:
                    calls = server._injector.snapshot()
                    if len(calls) >= 2:
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual(server._injector.snapshot()[:2], [("move", 0.5, 0.25), ("key", "tap", "a")])
                deadline = time.monotonic() + 1.5
                acks = []
                while time.monotonic() < deadline:
                    acks = [json.loads(item) for item in sent if isinstance(item, str) and '"input_ack"' in item]
                    if len(acks) >= 2:
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual(len(acks), 2)
                self.assertEqual([ack["t"] for ack in acks], [t0, t0 + 1])
                self.assertTrue(all(ack["ok"] for ack in acks))
                self.assertTrue(all("queue_ms" in ack and "apply_ms" in ack for ack in acks))
            finally:
                server._clients.clear()
                server._controller_id = None
                server._loop = None
                server._input_worker.stop()

        asyncio.run(run())


class DecodeQueueTests(unittest.TestCase):
    class SlowDecoder:
        def __init__(self, delay=0.05):
            self.delay = delay

        def decode_arrays(self, payload, fit=None):
            time.sleep(self.delay)
            return [np.zeros((4, 4, 4), dtype=np.uint8)]

        def close(self):
            pass

    def test_only_latest_pending_frame_is_kept(self):
        seen = []
        lock = threading.Lock()

        def on_image(image, width, height, seq):
            with lock:
                seen.append(seq)

        client = RemoteClient(on_image=on_image)
        decoder = self.SlowDecoder(0.05)
        client._decoders["h264"] = decoder
        client._is_keyframe_payload = lambda payload: payload.startswith(b"K")
        client._send = lambda payload: None
        client._start_decode_worker()
        try:
            client._enqueue_video("h264", 1, 4, 4, b"P")
            time.sleep(0.01)
            client._enqueue_video("h264", 2, 4, 4, b"P")
            client._enqueue_video("h264", 3, 4, 4, b"P")
            self.assertTrue(client._await_keyframe)
            self.assertGreaterEqual(client._decode_overflows, 1)
            client._enqueue_video("h264", 4, 4, 4, b"K")
            deadline = time.time() + 2.0
            while time.time() < deadline:
                with lock:
                    if 4 in seen:
                        break
                time.sleep(0.01)
            with lock:
                self.assertEqual(seen, [1, 4])
        finally:
            client._stop_decode_worker()


class AdaptiveResolutionTests(unittest.TestCase):
    def test_view_size_sets_capture_target_width(self):
        from landesk_core.winapi import get_monitor_rect
        from test_v2 import FakeRawCapturer

        server = HostServer(
            {
                "port": 0,
                "host_name": "TEST-HOST",
                "fps": 60,
                "codec": "h264",
                "quality": "high",
                "resolution": "native",
                "hardware": False,
                "color_mode": "444",
                "adaptive_resolution": True,
            },
            capturer=FakeRawCapturer(),
            enable_discovery=False,
            bind_host="127.0.0.1",
        )
        client = ClientSession(
            id=1,
            websocket=object(),
            name="Tester",
            ip="127.0.0.1",
            requested_mode="control",
            mode="control",
            resolution="native",
            color_mode="444",
            view_width=960,
            view_height=540,
        )
        server._clients[1] = client
        server._controller_id = 1
        try:
            _mx, _my, mw, mh = get_monitor_rect(0)
            expected = min(960, int(540 * mw / float(mh))) & ~1
            server._apply_capture_settings()
            self.assertEqual(server._capturer.target_width, max(320, expected))
            client.resolution = "720p"
            server._apply_capture_settings()
            self.assertEqual(server._capturer.target_width, 1280)
            client.resolution = "native"
            server._config["adaptive_resolution"] = False
            server._apply_capture_settings()
            self.assertIsNone(server._capturer.target_width)
        finally:
            server._clients.clear()
            server._controller_id = None
            server._input_worker.stop()


class NetUtilTests(unittest.TestCase):
    def test_enable_tcp_nodelay(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            self.assertEqual(sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY), 0)
            self.assertTrue(enable_tcp_nodelay(sock))
            self.assertEqual(sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY), 1)
        finally:
            sock.close()
        self.assertFalse(enable_tcp_nodelay(None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
