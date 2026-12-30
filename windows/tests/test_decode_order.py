"""Regression test: H.264 compressed access units must never be skipped."""
from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from landesk_core.client import RemoteClient


class FakeDecoder:
    def __init__(self, delay=0.0):
        self.delay = delay

    def decode_arrays(self, payload, fit=None):
        if self.delay:
            time.sleep(self.delay)
        return [np.zeros((4, 4, 3), dtype=np.uint8)]

    def close(self):
        pass


class DecodeOrderTests(unittest.TestCase):
    def _client(self, decoder):
        seen = []
        lock = threading.Lock()

        def on_image(image, width, height, seq):
            with lock:
                seen.append(seq)

        client = RemoteClient(on_image=on_image)
        client._decoders["h264"] = decoder
        client._is_keyframe_payload = lambda payload: payload.startswith(b"K")
        return client, seen, lock

    def test_all_access_units_decoded_in_order(self):
        client, seen, lock = self._client(FakeDecoder(delay=0.001))
        client._start_decode_worker()
        try:
            for seq in range(40):
                client._enqueue_video("h264", seq, 4, 4, b"P")
                time.sleep(0.004)
            deadline = time.time() + 2.0
            while time.time() < deadline:
                with lock:
                    if len(seen) >= 40:
                        break
                time.sleep(0.005)
            with lock:
                self.assertEqual(seen, list(range(40)))
            self.assertEqual(client._decode_overflows, 0)
        finally:
            client._stop_decode_worker()

    def test_h264_keyframe_detection_recognizes_annexb_keyframe(self):
        from landesk_core.video import VideoEncoder
        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        encoder = VideoEncoder(160, 90, fps=30, codec="h264", hardware=False)
        payload, keyframe = encoder.encode(frame)
        self.assertTrue(payload)
        self.assertTrue(keyframe)
        self.assertTrue(RemoteClient._is_keyframe_payload(payload))

    def test_overflow_sends_immediate_keyframe_request(self):
        client, seen, lock = self._client(FakeDecoder(delay=0.05))
        sent = []
        client._send = lambda payload: sent.append(payload)
        client._start_decode_worker()
        try:
            for seq in range(12):
                client._enqueue_video("h264", seq, 4, 4, b"P")
            deadline = time.time() + 3.0
            while time.time() < deadline and not client._await_keyframe:
                time.sleep(0.005)
            self.assertTrue(client._await_keyframe)
            self.assertGreaterEqual(client._keyframe_requests, 1)
            self.assertTrue(any(msg.get("type") == "keyframe" for msg in sent))
        finally:
            client._stop_decode_worker()

    def test_delayed_decoder_requests_keyframe_and_resyncs(self):
        client, seen, lock = self._client(FakeDecoder(delay=0.05))
        client._start_decode_worker()
        try:
            for seq in range(12):
                client._enqueue_video("h264", seq, 4, 4, b"P")
            deadline = time.time() + 3.0
            while time.time() < deadline and not client._await_keyframe:
                time.sleep(0.005)
            self.assertTrue(client._await_keyframe)
            self.assertGreaterEqual(client._decode_overflows, 1)
            self.assertTrue(client._need_keyframe_report)
            with lock:
                before = list(seen)
            # Stale P frames after the overflow must not be decoded.
            client._enqueue_video("h264", 99, 4, 4, b"P")
            time.sleep(0.12)
            with lock:
                self.assertEqual(seen, before)
            # A keyframe resynchronizes the stream once decode catches up.
            client._decoders["h264"].delay = 0.001
            client._enqueue_video("h264", 100, 4, 4, b"K")
            deadline = time.time() + 1.0
            while time.time() < deadline:
                with lock:
                    if 100 in seen:
                        break
                time.sleep(0.01)
            with lock:
                self.assertIn(100, seen)
            self.assertFalse(client._await_keyframe)
        finally:
            client._stop_decode_worker()


if __name__ == "__main__":
    unittest.main(verbosity=2)
