import unittest
from unittest import mock

import numpy as np

from landesk_core import capture as cap


class FakeCamera:
    def __init__(self, frame):
        self.frame = frame
        self.released = False
        self.grabs = 0

    def grab(self, new_frame_only=False):
        self.grabs += 1
        return self.frame

    def release(self):
        self.released = True


class FakeDxcam:
    def __init__(self, frames=None, fail_create_times=0):
        self.frames = list(frames or [])
        self.fail_create_times = fail_create_times
        self.calls = []
        self.cameras = []

    def create(self, output_idx=0, output_color="BGRA", processor_backend="numpy"):
        self.calls.append(output_idx)
        if self.fail_create_times > 0:
            self.fail_create_times -= 1
            raise RuntimeError("dxcam create failed")
        frame = self.frames.pop(0) if self.frames else np.zeros((180, 320, 4), dtype=np.uint8)
        cam = FakeCamera(frame)
        self.cameras.append(cam)
        return cam


class CaptureBackendTests(unittest.TestCase):
    def test_dxcam_failure_retries_and_recovers(self):
        clock = [0.0]
        fake = FakeDxcam(fail_create_times=1)
        with mock.patch.object(cap, "dxcam", fake), \
                mock.patch.object(cap, "np", np), \
                mock.patch.object(cap.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(cap, "mss", None), \
                mock.patch.object(cap.ImageGrab, "grab", side_effect=RuntimeError("no gdi")):
            capturer = cap.ScreenCapturer()
            capturer._capture_rect = lambda: (0, 0, 320, 180)
            self.assertIsNone(capturer.capture_raw())
            self.assertEqual(len(fake.calls), 1)
            self.assertTrue(capturer._dxcam_failed)

            self.assertIsNone(capturer.capture_raw())
            self.assertEqual(len(fake.calls), 1)

            clock[0] = 1.1
            result = capturer.capture_raw()
            self.assertIsNotNone(result)
            self.assertEqual(len(fake.calls), 2)
            self.assertEqual(capturer.backend, "dxgi")
            self.assertFalse(capturer._dxcam_failed)

    def test_dxcam_uses_selected_monitor_output_idx_and_rebuilds_on_monitor_change(self):
        fake = FakeDxcam()
        with mock.patch.object(cap, "dxcam", fake), mock.patch.object(cap, "np", np):
            capturer = cap.ScreenCapturer(monitor_index=1)
            capturer._capture_rect = lambda: (1920, 0, 320, 180)
            result = capturer.capture_raw()
            self.assertIsNotNone(result)
            self.assertEqual(fake.calls, [1])
            self.assertEqual(capturer.backend, "dxgi")

            capturer.set_monitor(2)
            capturer._capture_rect = lambda: (3840, 0, 320, 180)
            self.assertIsNotNone(capturer.capture_raw())
            self.assertEqual(fake.calls, [1, 2])
            self.assertTrue(fake.cameras[0].released)

    def test_mss_fallback_reports_backend_and_capture_ms(self):
        class FakeShot:
            width = 320
            height = 180
            bgra = bytes(320 * 180 * 4)

        class FakeMss:
            def grab(self, rect):
                return FakeShot()

        with mock.patch.object(cap, "dxcam", None), \
                mock.patch.object(cap, "mss", mock.Mock(mss=mock.Mock(return_value=FakeMss()))), \
                mock.patch.object(cap, "np", np):
            capturer = cap.ScreenCapturer()
            capturer._capture_rect = lambda: (0, 0, 320, 180)
            result = capturer.capture_raw()
            self.assertIsNotNone(result)
            self.assertEqual(capturer.backend, "mss")
            self.assertGreaterEqual(capturer.capture_ms, 0.0)


if __name__ == "__main__":
    unittest.main()
