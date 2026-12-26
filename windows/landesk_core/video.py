"""Low-latency video encoding/decoding helpers for LanDesk (H.264/HEVC/AV1)."""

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
VIDEO_AVAILABLE = H264_AVAILABLE

_SOFTWARE_ENCODERS = {
    "h264": "libx264",
    "hevc": "libx265",
    "av1": "libsvtav1",
}

_HARDWARE_ENCODERS = {
    "h264": ("h264_nvenc", "h264_qsv", "h264_amf"),
    "hevc": ("hevc_nvenc", "hevc_qsv", "hevc_amf"),
    "av1": ("av1_nvenc",),
}

_DECODERS = {
    "h264": "h264",
    "hevc": "hevc",
    "av1": "libdav1d",
}


class VideoEncoder:
    """Low-latency Annex B encoder with software/hardware fallback."""

    def __init__(
        self,
        width: int,
        height: int,
        fps: int = 120,
        crf: int = 20,
        codec: str = "h264",
        hardware: bool = False,
        bitrate_kbps: int = 0,
        color_mode: str = "420",
        low_latency: bool = False,
    ):
        if not VIDEO_AVAILABLE:
            raise RuntimeError("PyAV/numpy is not available")
        self.width = max(2, int(width))
        self.height = max(2, int(height))
        self.fps = max(1, int(fps))
        self.crf = max(0, min(51, int(crf)))
        self.codec = codec if codec in _SOFTWARE_ENCODERS else "h264"
        self.hardware = bool(hardware)
        self.bitrate_kbps = max(0, int(bitrate_kbps or 0))
        self.color_mode = "420" if self.codec == "av1" else ("444" if str(color_mode) == "444" else "420")
        self.low_latency = bool(low_latency)
        self.encoder_name = ""
        self._lock = threading.Lock()
        self._ctx = None
        self._pts = 0
        self._force_keyframe = False
        self._open()

    def _pix_fmt(self) -> str:
        if self.color_mode == "444":
            return "yuv444p"
        return "yuv420p"

    def _open_with(self, encoder_name: str) -> None:
        ctx = av.CodecContext.create(encoder_name, "w")
        ctx.width = self.width
        ctx.height = self.height
        ctx.pix_fmt = self._pix_fmt()
        ctx.time_base = Fraction(1, self.fps)
        ctx.framerate = Fraction(self.fps, 1)
        gop = max(30, min(240, self.fps * 2))
        if self.low_latency:
            gop = max(30, min(240, self.fps))
        options = {}
        if encoder_name == "libx264":
            options = {
                "preset": "ultrafast",
                "tune": "zerolatency",
                "crf": str(self.crf),
                "g": str(gop),
                "bf": "0",
                "x264-params": "repeat-headers=1",
            }
            if self.low_latency:
                options["x264-params"] = "repeat-headers=1:rc-lookahead=0:sync-lookahead=0:sliced-threads=1"
            if self.color_mode == "444":
                options["profile"] = "high444"
        elif encoder_name == "libx265":
            x265_params = f"repeat-headers=1:bframes=0:keyint={gop}:min-keyint={gop}"
            if self.low_latency:
                x265_params += ":rc-lookahead=0"
            options = {
                "preset": "ultrafast",
                "tune": "zerolatency",
                "crf": str(self.crf),
                "x265-params": x265_params,
            }
        elif encoder_name == "libsvtav1":
            options = {
                "preset": "12",
                "crf": str(self.crf),
                "g": str(gop),
                "svtav1-params": "pred-struct=1:la-depth=0",
            }
        elif encoder_name.endswith("_nvenc"):
            options = {
                "preset": "p1",
                "tune": "ull",
                "zerolatency": "1",
                "delay": "0",
                "g": str(gop),
                "bf": "0",
            }
            if self.low_latency:
                options["rc-lookahead"] = "0"
            if self.bitrate_kbps:
                options["rc"] = "cbr"
                options["b"] = f"{self.bitrate_kbps}k"
                options["maxrate"] = f"{self.bitrate_kbps}k"
                options["bufsize"] = f"{max(1000, self.bitrate_kbps)}k"
            else:
                options["rc"] = "constqp"
                options["qp"] = str(max(1, min(51, self.crf)))
        elif encoder_name.endswith("_qsv") or encoder_name.endswith("_amf"):
            options = {"preset": "veryfast", "g": str(gop), "bf": "0"}
        ctx.options = options
        if self.bitrate_kbps and encoder_name in ("libx264", "libx265", "libsvtav1"):
            ctx.bit_rate = self.bitrate_kbps * 1000
        ctx.open()
        self._ctx = ctx
        self.encoder_name = encoder_name

    def _open(self) -> None:
        candidates = []
        if self.hardware:
            candidates.extend(_HARDWARE_ENCODERS.get(self.codec, ()))
        candidates.append(_SOFTWARE_ENCODERS.get(self.codec, "libx264"))
        last_error = None
        for name in candidates:
            try:
                self._open_with(name)
                return
            except Exception as exc:
                last_error = exc
                self._ctx = None
        raise RuntimeError(f"no video encoder available: {last_error}")

    def force_keyframe(self) -> None:
        with self._lock:
            self._force_keyframe = True

    def set_quality(self, crf: Optional[int] = None, bitrate_kbps: Optional[int] = None) -> None:
        with self._lock:
            changed = False
            if crf is not None and int(crf) != self.crf:
                self.crf = max(0, min(51, int(crf)))
                changed = True
            if bitrate_kbps is not None and int(bitrate_kbps) != self.bitrate_kbps:
                self.bitrate_kbps = max(0, int(bitrate_kbps))
                changed = True
            if changed:
                self._open()
                self._force_keyframe = True

    def encode(self, frame_rgb) -> tuple[bytes, bool]:
        if not VIDEO_AVAILABLE:
            raise RuntimeError("PyAV/numpy is not available")
        with self._lock:
            if self._ctx is None:
                self._open()
            height, width = frame_rgb.shape[:2]
            if width != self.width or height != self.height:
                self.width = max(2, int(width))
                self.height = max(2, int(height))
                self._open()
            if self._force_keyframe:
                self._ctx = None
                self._open()
                self._force_keyframe = False
            frame = av.VideoFrame.from_numpy_buffer(np.ascontiguousarray(frame_rgb), format="rgb24")
            frame.pts = self._pts
            self._pts += 1
            packets = self._ctx.encode(frame)
            if not packets:
                return b"", False
            payload = b"".join(bytes(packet) for packet in packets)
            keyframe = any(packet.is_keyframe for packet in packets)
            return payload, keyframe


class H264Encoder(VideoEncoder):
    def __init__(self, width: int, height: int, fps: int = 120, crf: int = 20, **kwargs):
        super().__init__(width, height, fps=fps, crf=crf, codec="h264", **kwargs)


class VideoDecoder:
    """Decodes Annex B H.264/HEVC/AV1 access units into PIL RGB images."""

    def __init__(self, codec: str = "h264"):
        if not VIDEO_AVAILABLE:
            raise RuntimeError("PyAV/numpy is not available")
        self.codec = codec if codec in _DECODERS else "h264"
        self._ctx = av.CodecContext.create(_DECODERS[self.codec], "r")
        if self.codec == "av1":
            self._ctx.thread_count = 1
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
                    self._ctx = av.CodecContext.create(_DECODERS[self.codec], "r")
                    if self.codec == "av1":
                        self._ctx.thread_count = 1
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


class H264Decoder(VideoDecoder):
    def __init__(self):
        super().__init__("h264")
