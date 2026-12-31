"""Low-latency video encoding/decoding helpers for LanDesk (H.264/HEVC/AV1)."""

from __future__ import annotations

import os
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

# PyAV 19.x exposes NVDEC decoders by name on Windows builds that include
# libavcodec's cuvid wrapper.  D3D11VA decoding is not surfaced by PyAV's
# current public hwdevice API, so try NVDEC first and always fall back to the
# software decoder.  Set LANDESK_HWDECODE=0 to force software decoding.
_HARDWARE_DECODERS = {
    "h264": "h264_cuvid",
    "hevc": "hevc_cuvid",
}


class DecodedFrame:
    __slots__ = ("array", "format")

    def __init__(self, array, format: str = "rgb24"):
        self.array = array
        self.format = format

    @property
    def shape(self):
        return self.array.shape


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
        input_format: Optional[str] = None,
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
        self.input_format = input_format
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
        gop = max(30, min(240, self.fps))
        if self.low_latency:
            gop = max(30, min(120, max(30, self.fps // 2)))
        options = {}
        maxrate = max(0, int(self.bitrate_kbps or 0))
        if encoder_name == "libx264":
            options = {
                "preset": "superfast",
                "tune": "zerolatency",
                "crf": str(self.crf),
                "g": str(gop),
                "bf": "0",
                "x264-params": "repeat-headers=1:rc-lookahead=0:sync-lookahead=0:sliced-threads=1",
            }
            if maxrate:
                options.pop("crf", None)
                options["b"] = f"{maxrate}k"
                options["maxrate"] = f"{maxrate}k"
                options["bufsize"] = f"{max(500, maxrate)}k"
                options["x264-params"] = options["x264-params"] + ":vbv-maxrate=%d:vbv-bufsize=%d" % (maxrate, max(500, maxrate))
            if self.color_mode == "444":
                options["profile"] = "high444"
        elif encoder_name == "libx265":
            x265_params = f"repeat-headers=1:bframes=0:keyint={gop}:min-keyint={gop}:rc-lookahead=0"
            options = {
                "preset": "superfast",
                "tune": "zerolatency",
                "crf": str(self.crf),
                "x265-params": x265_params,
            }
            if maxrate:
                options.pop("crf", None)
                options["b"] = f"{maxrate}k"
                options["maxrate"] = f"{maxrate}k"
                options["bufsize"] = f"{max(500, maxrate)}k"
        elif encoder_name == "libsvtav1":
            options = {
                "preset": "10",
                "crf": str(self.crf),
                "g": str(gop),
                "svtav1-params": "pred-struct=1:la-depth=0",
            }
            if maxrate:
                options.pop("crf", None)
                options["b"] = f"{maxrate}k"
                options["maxrate"] = f"{maxrate}k"
        elif encoder_name.endswith("_nvenc"):
            # p4 cannot keep up with 2.5K/4K at 120 fps; switch large frames to
            # the fastest ULL preset while keeping p4 for 1080p and below.
            preset = "p1" if self.width * self.height >= 2_200_000 else "p4"
            options = {
                "preset": preset,
                "tune": "ull",
                "zerolatency": "1",
                "delay": "0",
                "g": str(gop),
                "bf": "0",
                "rc-lookahead": "0",
            }
            if maxrate:
                options["rc"] = "vbr"
                options["b"] = f"{maxrate}k"
                options["maxrate"] = f"{maxrate}k"
                options["bufsize"] = f"{max(500, maxrate)}k"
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

    def _make_video_frame(self, frame):
        if np is None:
            raise RuntimeError("numpy is not available")
        arr = frame
        if hasattr(arr, "shape") and len(arr.shape) == 3:
            channels = arr.shape[2]
            fmt = self.input_format
            if fmt is None:
                fmt = "bgra" if channels == 4 else "rgb24"
            if not arr.flags["C_CONTIGUOUS"]:
                arr = np.ascontiguousarray(arr)
            return av.VideoFrame.from_numpy_buffer(arr, format=fmt)
        return av.VideoFrame.from_image(arr)

    def set_bitrate(self, bitrate_kbps: int) -> None:
        value = max(0, int(bitrate_kbps or 0))
        with self._lock:
            if value == self.bitrate_kbps:
                return
            self.bitrate_kbps = value
            self._open()
            self._force_keyframe = True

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
            force = self._force_keyframe
            # Keep the encoder context alive: forcing an IDR frame avoids a
            # full NVENC/x264 reconfiguration and the resulting stall.
            frame = self._make_video_frame(frame_rgb)
            target_fmt = self._pix_fmt()
            if frame.format.name != target_fmt:
                frame = frame.reformat(format=target_fmt)
            if force:
                try:
                    frame.pict_type = "I"
                except Exception:
                    self._ctx = None
                    self._open()
                self._force_keyframe = False
            frame.pts = self._pts
            self._pts += 1
            packets = self._ctx.encode(frame)
            if not packets:
                return b"", False
            payload = b"".join(bytes(packet) for packet in packets)
            keyframe = any(packet.is_keyframe for packet in packets)
            if force and not keyframe:
                # Some hardware encoders ignore the per-frame picture type.
                # Recreate the context and encode this frame again so a forced
                # keyframe is guaranteed even after a long idle/reconnect.
                try:
                    self._ctx = None
                    self._open()
                    retry = self._make_video_frame(frame_rgb)
                    target_fmt = self._pix_fmt()
                    if retry.format.name != target_fmt:
                        retry = retry.reformat(format=target_fmt)
                    try:
                        retry.pict_type = "I"
                    except Exception:
                        pass
                    retry.pts = self._pts
                    self._pts += 1
                    retry_packets = self._ctx.encode(retry)
                    if retry_packets:
                        retry_payload = b"".join(bytes(packet) for packet in retry_packets)
                        retry_key = any(packet.is_keyframe for packet in retry_packets)
                        if retry_key:
                            payload, keyframe = retry_payload, True
                except Exception:
                    pass
            return payload, keyframe


class H264Encoder(VideoEncoder):
    def __init__(self, width: int, height: int, fps: int = 120, crf: int = 20, **kwargs):
        super().__init__(width, height, fps=fps, crf=crf, codec="h264", **kwargs)


class VideoDecoder:
    """Decodes Annex B H.264/HEVC/AV1 access units into PIL RGB images."""

    def __init__(self, codec: str = "h264", hardware: bool = True):
        if not VIDEO_AVAILABLE:
            raise RuntimeError("PyAV/numpy is not available")
        self.codec = codec if codec in _DECODERS else "h264"
        env = str(os.environ.get("LANDESK_HWDECODE", "1")).strip().lower()
        self.hardware = bool(hardware) and env not in ("0", "false", "off", "no")
        self.decoder_name = ""
        self._using_hw = False
        self._ctx = None
        self._lock = threading.Lock()
        self._open_context(prefer_hw=self.hardware)

    def _new_context(self, name: str):
        ctx = av.CodecContext.create(name, "r")
        if name == "libdav1d":
            ctx.thread_count = 1
        elif name not in _HARDWARE_DECODERS.values():
            ctx.thread_count = max(1, min(4, (os.cpu_count() or 2) // 2))
        ctx.open()
        return ctx

    def _open_context(self, prefer_hw: bool) -> None:
        if prefer_hw:
            hw_name = _HARDWARE_DECODERS.get(self.codec)
            if hw_name and hw_name in av.codecs_available:
                try:
                    self._ctx = self._new_context(hw_name)
                    self.decoder_name = hw_name
                    self._using_hw = True
                    return
                except Exception:
                    self._ctx = None
        self._ctx = self._new_context(_DECODERS[self.codec])
        self.decoder_name = _DECODERS[self.codec]
        self._using_hw = False

    def decode(self, payload: bytes):
        images = []
        for array in self.decode_arrays(payload):
            try:
                from PIL import Image
                images.append(Image.fromarray(array))
            except Exception:
                pass
        return images

    def _frames_to_arrays(self, frames, fit):
        images = []
        for frame in frames:
            try:
                if fit is not None:
                    cw, ch, fullscreen = fit
                    iw, ih = frame.width, frame.height
                    scale = max(cw / float(iw), ch / float(ih)) if fullscreen else min(cw / float(iw), ch / float(ih))
                    dw = max(1, int(iw * scale))
                    dh = max(1, int(ih * scale))
                    arr = frame.reformat(width=dw, height=dh, format="bgra").to_ndarray()
                    if not arr.flags["C_CONTIGUOUS"]:
                        arr = arr.copy()
                    images.append(DecodedFrame(arr, "bgra"))
                else:
                    arr = frame.reformat(width=frame.width, height=frame.height, format="rgb24").to_ndarray()
                    images.append(arr)
            except Exception:
                try:
                    images.append(frame.to_image())
                except Exception:
                    pass
        if frames and not images:
            raise RuntimeError("decoder produced no convertible frames")
        return images

    def decode_arrays(self, payload: bytes, fit=None):
        if not payload:
            return []
        with self._lock:
            if self._ctx is None:
                self._open_context(prefer_hw=self.hardware and not self._using_hw)
            try:
                frames = self._ctx.decode(av.Packet(payload))
                if self._using_hw and not frames:
                    raise RuntimeError("hardware decoder produced no frame")
                return self._frames_to_arrays(frames, fit)
            except Exception:
                if self._using_hw:
                    try:
                        self._open_context(prefer_hw=False)
                        frames = self._ctx.decode(av.Packet(payload))
                        return self._frames_to_arrays(frames, fit)
                    except Exception:
                        return []
                try:
                    self._open_context(prefer_hw=False)
                    frames = self._ctx.decode(av.Packet(payload))
                    return self._frames_to_arrays(frames, fit)
                except Exception:
                    return []

    def close(self) -> None:
        with self._lock:
            self._ctx = None


class H264Decoder(VideoDecoder):
    def __init__(self):
        super().__init__("h264")
