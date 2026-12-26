"""H.264 encoding/decoding helpers for low-latency remote video."""

from __future__ import annotations

import threading
from fractions import Fraction
from typing import Optional

try:
    import av
except Exception:  # pragma: no cover - optional fast path
    av = None

try:
    import numpy as np
except Exception:  # pragma: no cover - optional fast path
    np = None


H264_AVAILABLE = av is not None and np is not None


class H264Encoder:
    """Low-latency H.264 Annex B encoder (libx264 ultrafast/zerolatency)."""

    def __init__(self, width: int, height: int, fps: int = 120, crf: int = 20):
        if not H264_AVAILABLE:
            raise RuntimeError("PyAV/numpy is not available")
        self.width = max(2, int(width))
        self.height = max(2, int(height))
        self.fps = max(1, int(fps))
        self.crf = max(0, min(51, int(crf)))
        self._lock = threading.Lock()
        self._ctx = None
        self._pts = 0
        self._force_keyframe = False
        self._open()

    def _open(self) -> None:
        ctx = av.CodecContext.create("libx264", "w")
        ctx.width = self.width
        ctx.height = self.height
        ctx.pix_fmt = "yuv420p"
        ctx.time_base = Fraction(1, self.fps)
        ctx.framerate = Fraction(self.fps, 1)
        gop = max(30, min(240, self.fps * 2))
        ctx.options = {
            "preset": "ultrafast",
            "tune": "zerolatency",
            "crf": str(self.crf),
            "g": str(gop),
            "bf": "0",
            "x264-params": "repeat-headers=1",
        }
        ctx.open()
        self._ctx = ctx

    def force_keyframe(self) -> None:
        with self._lock:
            self._force_keyframe = True

    def encode(self, frame_rgb) -> tuple[bytes, bool]:
        if not H264_AVAILABLE:
            raise RuntimeError("PyAV/numpy is not available")
        with self._lock:
            if self._ctx is None:
                self._open()
            height, width = frame_rgb.shape[:2]
            if width != self.width or height != self.height:
                self.width = max(2, int(width))
                self.height = max(2, int(height))
                self._open()
            frame = av.VideoFrame.from_numpy_buffer(np.ascontiguousarray(frame_rgb), format="rgb24")
            frame.pts = self._pts
            self._pts += 1
            if self._force_keyframe:
                frame.pict_type = av.video.frame.PictureType.I
                self._force_keyframe = False
            packets = self._ctx.encode(frame)
            if not packets:
                return b"", False
            payload = b"".join(bytes(packet) for packet in packets)
            keyframe = any(packet.is_keyframe for packet in packets)
            return payload, keyframe


class H264Decoder:
    """Decodes Annex B H.264 access units into PIL RGB images."""

    def __init__(self):
        if not H264_AVAILABLE:
            raise RuntimeError("PyAV/numpy is not available")
        self._ctx = av.CodecContext.create("h264", "r")
        self._ctx.open()
        self._lock = threading.Lock()

    def decode(self, payload: bytes):
        if not payload:
            return []
        with self._lock:
            try:
                frames = self._ctx.decode(av.Packet(payload))
            except Exception:
                try:
                    self._ctx = av.CodecContext.create("h264", "r")
                    self._ctx.open()
                    frames = self._ctx.decode(av.Packet(payload))
                except Exception:
                    return []
            images = []
            for frame in frames:
                try:
                    images.append(frame.to_image())
                except Exception:
                    pass
            return images

    def close(self) -> None:
        with self._lock:
            self._ctx = None
