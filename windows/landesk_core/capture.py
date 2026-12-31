"""Screen capture and JPEG encoding for the host."""

from __future__ import annotations

import ctypes
import io
import os
import queue
import threading
import time
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageGrab

from .winapi import get_cursor_pos, get_cursor_visible, get_monitor_rect, get_virtual_screen_rect

try:
    import numpy as np
except Exception:  # pragma: no cover - optional fast path
    np = None

try:
    import simplejpeg
except Exception:  # pragma: no cover - optional fast path
    simplejpeg = None

try:
    import dxcam
except Exception:  # pragma: no cover - optional fast path
    dxcam = None

try:
    import mss
except Exception:  # pragma: no cover - optional fast path
    mss = None

_CURSOR_POLYGON = [(0, 0), (0, 17), (4.5, 13), (7.5, 20), (10.2, 19), (7.2, 12), (13, 12)]

try:
    _winmm = ctypes.windll.winmm
except Exception:  # pragma: no cover - non-Windows
    _winmm = None


def _make_cursor_overlay():
    if np is None:
        return None
    image = Image.new("RGBA", (14, 21), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    points = [(x, y) for x, y in _CURSOR_POLYGON]
    draw.polygon(points, fill=(255, 255, 255, 255))
    draw.line(points + [points[0]], fill=(0, 0, 0, 255), width=2)
    return np.array(image, dtype=np.uint8)


_CURSOR_OVERLAY = _make_cursor_overlay()


def _debug_log(message: str) -> None:
    path = os.environ.get("LANDESK_CAPTURE_LOG")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(message + "\n")
    except Exception:
        pass


def _subsampling_name(value: int) -> str:
    if value == 0:
        return "444"
    if value == 1:
        return "422"
    return "420"


def encode_jpeg_rgb(frame, quality: int = 90, subsampling: int = 2) -> bytes:
    colorspace = "RGB"
    if hasattr(frame, "shape") and len(frame.shape) == 3 and frame.shape[2] == 4:
        # dxcam fast path: simplejpeg reads BGRA directly, no intermediate copy.
        colorspace = "BGRA"
    if simplejpeg is not None and np is not None:
        return simplejpeg.encode_jpeg(
            frame,
            quality=max(1, min(100, int(quality))),
            colorspace=colorspace,
            colorsubsampling=_subsampling_name(int(subsampling)),
            fastdct=True,
        )
    if colorspace == "BGRA":
        frame = np.ascontiguousarray(frame[:, :, 2::-1])
    image = Image.fromarray(frame)
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=max(1, min(100, int(quality))), subsampling=int(subsampling))
    return buf.getvalue()


class ScreenCapturer:
    def __init__(
        self,
        max_width: Optional[int] = None,
        quality: int = 100,
        subsampling: int = 0,
        draw_cursor: bool = False,
        monitor_index: Optional[int] = None,
        target_width: Optional[int] = None,
        watermark: str = "",
    ):
        self.max_width = max_width
        self.quality = quality
        self.subsampling = subsampling
        self.draw_cursor = draw_cursor
        self.monitor_index = monitor_index
        self.target_width = target_width if target_width is not None else max_width
        self.watermark = watermark
        self._dxcam = None
        self._dxcam_failed = False
        self._dxcam_retry_at = 0.0
        self._dxcam_output_idx: Optional[int] = None
        self._mss = None
        self._mss_failed = False
        self._backend = "dxgi" if dxcam is not None and np is not None else ("mss" if mss is not None and np is not None else "gdi")
        self._capture_ms = 0.0

    @property
    def backend(self) -> str:
        return self._backend or "unknown"

    @property
    def capture_ms(self) -> float:
        return self._capture_ms

    def _release_dxcam(self, failed: bool) -> None:
        cam = self._dxcam
        self._dxcam = None
        self._dxcam_output_idx = None
        if cam is not None:
            for name in ("release", "stop"):
                fn = getattr(cam, name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
                    break
        if failed:
            self._dxcam_failed = True
            self._dxcam_retry_at = time.monotonic() + 1.0
        else:
            self._dxcam_failed = False
            self._dxcam_retry_at = 0.0

    def set_monitor(self, index: Optional[int]) -> None:
        changed = self.monitor_index != index
        self.monitor_index = index
        if changed:
            self._release_dxcam(False)
        else:
            self._dxcam_failed = False
            self._dxcam_retry_at = 0.0
        self._mss_failed = False

    def set_target_width(self, width: Optional[int]) -> None:
        self.target_width = width

    def set_watermark(self, text: str) -> None:
        self.watermark = text or ""

    def _capture_rect(self) -> tuple[int, int, int, int]:
        if self.monitor_index is not None:
            return get_monitor_rect(self.monitor_index)
        return get_virtual_screen_rect()

    def _scale_frame(self, frame, width: int, height: int):
        limit = self.target_width
        if not limit or width <= limit:
            return frame, width, height
        scale = limit / float(width)
        new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        if isinstance(frame, Image.Image):
            return frame.resize(new_size, Image.Resampling.BILINEAR), new_size[0], new_size[1]
        if np is not None:
            try:
                import av as _av
                if getattr(frame, "ndim", 0) == 3 and frame.shape[2] == 4:
                    vf = _av.VideoFrame.from_numpy_buffer(frame, format="bgra")
                    vf = vf.reformat(width=new_size[0], height=new_size[1], format="bgra")
                    out = vf.to_ndarray()
                    if not out.flags["C_CONTIGUOUS"]:
                        out = out.copy()
                    return out, new_size[0], new_size[1]
                vf = _av.VideoFrame.from_numpy_buffer(frame, format="rgb24")
                vf = vf.reformat(width=new_size[0], height=new_size[1], format="rgb24")
                out = vf.to_ndarray()
                if not out.flags["C_CONTIGUOUS"]:
                    out = out.copy()
                return out, new_size[0], new_size[1]
            except Exception:
                pass
            if getattr(frame, "ndim", 0) == 3 and frame.shape[2] == 4:
                image = Image.frombuffer("RGBA", (width, height), frame, "raw", "BGRA", 0, 1)
                resized = np.asarray(image.resize(new_size, Image.Resampling.BILINEAR))
                return np.ascontiguousarray(resized[:, :, [2, 1, 0, 3]]), new_size[0], new_size[1]
            return np.asarray(Image.fromarray(frame).resize(new_size, Image.Resampling.BILINEAR)), new_size[0], new_size[1]
        return frame, width, height

    def _draw_watermark(self, frame, width: int, height: int):
        text = self.watermark
        if not text:
            return frame
        try:
            if isinstance(frame, Image.Image):
                image = frame.convert("RGB")
                draw = ImageDraw.Draw(image)
                draw.text((12, max(8, height - 24)), text, fill=(255, 255, 255))
                draw.text((11, max(7, height - 25)), text, fill=(0, 0, 0))
                return image
            bgra = np is not None and getattr(frame, "ndim", 0) == 3 and frame.shape[2] == 4
            if bgra:
                rgb = np.ascontiguousarray(frame[:, :, 2::-1])
                image = Image.fromarray(rgb)
                draw = ImageDraw.Draw(image)
                draw.text((12, max(8, height - 24)), text, fill=(255, 255, 255))
                draw.text((11, max(7, height - 25)), text, fill=(0, 0, 0))
                out = np.empty_like(frame)
                out[:, :, :3] = np.asarray(image)[:, :, ::-1]
                out[:, :, 3] = frame[:, :, 3]
                return out
            image = Image.fromarray(frame).convert("RGB")
            draw = ImageDraw.Draw(image)
            draw.text((12, max(8, height - 24)), text, fill=(255, 255, 255))
            draw.text((11, max(7, height - 25)), text, fill=(0, 0, 0))
            return np.asarray(image) if np is not None else frame
        except Exception:
            return frame

    def _draw_cursor_numpy(self, frame, px: float, py: float) -> None:
        overlay = _CURSOR_OVERLAY
        if overlay is None or np is None:
            return
        height, width = frame.shape[:2]
        overlay_height, overlay_width = overlay.shape[:2]
        x = int(round(px))
        y = int(round(py))
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(width, x + overlay_width)
        y1 = min(height, y + overlay_height)
        if x1 <= x0 or y1 <= y0:
            return
        sub = overlay[y0 - y:y1 - y, x0 - x:x1 - x]
        alpha = sub[:, :, 3:4].astype(np.float32) / 255.0
        region = frame[y0:y1, x0:x1, :3].astype(np.float32)
        colors = sub[:, :, :3].astype(np.float32)
        if frame.shape[2] == 4:
            colors = colors[:, :, ::-1]
        frame[y0:y1, x0:x1, :3] = (region * (1.0 - alpha) + colors * alpha).astype(np.uint8)

    def _capture_dxcam_raw(self, vx: int, vy: int, vw: int, vh: int):
        if dxcam is None or np is None:
            return None
        if self._dxcam_failed and time.monotonic() < self._dxcam_retry_at:
            return None
        output_idx = int(self.monitor_index) if self.monitor_index is not None and int(self.monitor_index) >= 0 else 0
        if self._dxcam is not None and self._dxcam_output_idx != output_idx:
            self._release_dxcam(False)
        if self._dxcam is None:
            try:
                self._dxcam = dxcam.create(output_idx=output_idx, output_color="BGRA", processor_backend="numpy")
                self._dxcam_output_idx = output_idx
                self._dxcam_failed = False
                self._dxcam_retry_at = 0.0
                _debug_log(f"dxcam created output_idx={output_idx}")
            except Exception as exc:
                _debug_log(f"dxcam create failed: output_idx={output_idx} {exc!r}")
                self._release_dxcam(True)
                return None
        try:
            frame = self._dxcam.grab(new_frame_only=False)
        except Exception as exc:
            _debug_log(f"dxcam grab failed: output_idx={output_idx} {exc!r}")
            self._release_dxcam(True)
            return None
        if frame is None:
            return None
        height, width = frame.shape[:2]
        if width != vw or height != vh:
            _debug_log(f"dxcam size mismatch: frame={width}x{height} virtual={vw}x{vh} origin={vx},{vy} output_idx={output_idx}")
            self._release_dxcam(True)
            return None
        if self.draw_cursor and get_cursor_visible():
            cx, cy = get_cursor_pos()
            self._draw_cursor_numpy(frame, cx - vx, cy - vy)
        frame, width, height = self._scale_frame(frame, width, height)
        frame = self._draw_watermark(frame, width, height)
        return frame, width, height

    def _capture_mss_raw(self, vx: int, vy: int, vw: int, vh: int):
        if mss is None or np is None:
            return None
        if self._mss_failed:
            return None
        if self._mss is None:
            try:
                self._mss = mss.mss()
            except Exception as exc:
                _debug_log(f"mss create failed: {exc!r}")
                self._mss_failed = True
                return None
        try:
            shot = self._mss.grab({"left": vx, "top": vy, "width": vw, "height": vh})
        except Exception as exc:
            _debug_log(f"mss grab failed: {exc!r}")
            self._mss_failed = True
            self._mss = None
            return None
        try:
            bgra = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)
            frame = np.ascontiguousarray(bgra[:, :, :3][:, :, ::-1])
            if self.draw_cursor and get_cursor_visible():
                cx, cy = get_cursor_pos()
                self._draw_cursor_numpy(frame, cx - vx, cy - vy)
            frame, width, height = self._scale_frame(frame, frame.shape[1], frame.shape[0])
            frame = self._draw_watermark(frame, width, height)
            return frame, width, height
        except Exception as exc:
            _debug_log(f"mss raw failed: {exc!r}")
            self._mss_failed = True
            return None

    def _capture_pil_raw(self, vx: int, vy: int, vw: int = 0, vh: int = 0):
        try:
            if self.monitor_index is not None and vw > 0 and vh > 0:
                image = ImageGrab.grab(bbox=(vx, vy, vx + vw, vy + vh))
            else:
                image = ImageGrab.grab(all_screens=True)
        except Exception:
            return None
        if image.mode != "RGB":
            image = image.convert("RGB")
        width, height = image.size
        scale = 1.0
        if self.target_width and width > self.target_width:
            scale = self.target_width / float(width)
            new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
            image = image.resize(new_size, Image.Resampling.BILINEAR)
        if self.draw_cursor and get_cursor_visible():
            cx, cy = get_cursor_pos()
            px = (cx - vx) * scale
            py = (cy - vy) * scale
            if -20 <= px <= image.width + 20 and -20 <= py <= image.height + 20:
                draw = ImageDraw.Draw(image)
                points = [(px + x, py + y) for x, y in _CURSOR_POLYGON]
                draw.polygon(points, fill=(255, 255, 255), outline=(0, 0, 0))
                draw.line(points + [points[0]], fill=(0, 0, 0), width=2)
        image = self._draw_watermark(image, image.width, image.height)
        if np is None:
            return image, image.width, image.height
        return np.asarray(image), image.width, image.height

    def capture_raw(self):
        started = time.perf_counter()
        vx, vy, vw, vh = self._capture_rect()
        wanted = os.environ.get("LANDESK_CAPTURE_BACKEND", "auto").strip().lower()
        result = None
        backend_name = "unknown"
        if wanted in ("auto", "dxcam"):
            result = self._capture_dxcam_raw(vx, vy, vw, vh)
            if result is not None:
                backend_name = "dxgi"
        if result is None and wanted in ("auto", "mss"):
            result = self._capture_mss_raw(vx, vy, vw, vh)
            if result is not None:
                backend_name = "mss"
        if result is None:
            result = self._capture_pil_raw(vx, vy, vw, vh)
            if result is not None:
                backend_name = "gdi"
        if result is not None:
            self._backend = backend_name
        self._capture_ms = (time.perf_counter() - started) * 1000.0
        return result

    def capture(self) -> Optional[tuple[bytes, int, int]]:
        result = self.capture_raw()
        if result is None:
            return None
        frame, width, height = result
        if isinstance(frame, Image.Image):
            buf = io.BytesIO()
            frame.save(buf, format="JPEG", quality=self.quality, subsampling=self.subsampling)
            return buf.getvalue(), width, height
        try:
            jpeg = encode_jpeg_rgb(frame, quality=self.quality, subsampling=self.subsampling)
        except Exception as exc:
            _debug_log(f"encode failed: {exc!r}")
            return None
        return jpeg, width, height


class CaptureWorker:
    """Runs screen capture on a background thread while at least one client is connected."""

    def __init__(self, capturer: ScreenCapturer, on_frame: Callable, fps: float = 120.0, raw_encoder: Optional[Callable] = None):
        self.capturer = capturer
        self.on_frame = on_frame
        self.raw_encoder = raw_encoder
        self.interval = 1.0 / max(1.0, fps)
        self._quality = 100
        self._stop = threading.Event()
        self._active = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._fps = 0.0
        self._encoded_fps = 0.0
        self._raw_dropped = 0
        self._encode_ms_total = 0.0
        self._encode_samples = 0
        self._seq = 0
        self._timer_active = False
        self._raw_queue = None
        self._raw_thread = None

    @property
    def fps(self) -> float:
        with self._lock:
            return self._fps

    @property
    def capture_fps(self) -> float:
        return self.fps

    @property
    def encoded_fps(self) -> float:
        with self._lock:
            return self._encoded_fps

    @property
    def raw_dropped(self) -> int:
        with self._lock:
            return self._raw_dropped

    @property
    def encode_ms(self) -> float:
        with self._lock:
            if not self._encode_samples:
                return 0.0
            return self._encode_ms_total / self._encode_samples

    def set_fps(self, fps: float) -> None:
        with self._lock:
            self.interval = 1.0 / max(1.0, float(fps))

    def set_quality(self, quality: int) -> None:
        quality = max(30, min(100, int(quality)))
        with self._lock:
            self._quality = quality
        try:
            self.capturer.quality = quality
        except Exception:
            pass

    @property
    def quality(self) -> int:
        with self._lock:
            return self._quality

    def start(self) -> None:
        self._stop.clear()
        if _winmm is not None and not self._timer_active:
            try:
                _winmm.timeBeginPeriod(1)
                self._timer_active = True
            except Exception:
                pass
        if self.raw_encoder is not None:
            # Keep a small burst buffer: a single NVENC reconfigure or GIL
            # pause must not silently overwrite capture frames.
            if self._raw_queue is None:
                self._raw_queue = queue.Queue(maxsize=6)
            if self._raw_thread is None or not self._raw_thread.is_alive():
                self._raw_thread = threading.Thread(target=self._raw_run, name="LanDeskEncode", daemon=True)
                self._raw_thread.start()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="LanDeskCapture", daemon=True)
            self._thread.start()

    def ensure_running(self) -> None:
        if self._stop.is_set():
            return
        capture_dead = self._thread is None or not self._thread.is_alive()
        encode_dead = self.raw_encoder is not None and (
            self._raw_thread is None or not self._raw_thread.is_alive()
        )
        if capture_dead or encode_dead:
            self.start()

    def set_active(self, active: bool) -> None:
        if active:
            self.ensure_running()
            self._active.set()
        else:
            self._active.clear()

    def stop(self) -> None:
        self._stop.set()
        self._active.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        raw_thread = self._raw_thread
        if raw_thread and raw_thread.is_alive():
            raw_thread.join(timeout=1.0)
        self._raw_thread = None
        self._raw_queue = None
        if _winmm is not None and self._timer_active:
            try:
                _winmm.timeEndPeriod(1)
            except Exception:
                pass
            self._timer_active = False

    def _wait_until(self, deadline: float) -> bool:
        remaining = deadline - time.perf_counter()
        if remaining <= 0.0005:
            return False
        if remaining > 0.0015 and self._stop.wait(remaining - 0.001):
            return True
        while not self._stop.is_set() and time.perf_counter() < deadline:
            pass
        return self._stop.is_set()

    def _raw_run(self) -> None:
        queue_ = self._raw_queue
        if queue_ is None:
            return
        window_start = time.perf_counter()
        encoded_frames = 0
        while not self._stop.is_set() or not queue_.empty():
            try:
                frame, width, height, seq = queue_.get(timeout=0.05)
            except queue.Empty:
                continue
            encode_started = time.perf_counter()
            try:
                outputs = self.raw_encoder(frame, width, height, seq)
            except Exception as exc:
                _debug_log(f"raw encode failed: {exc!r}")
                outputs = []
            encode_elapsed = (time.perf_counter() - encode_started) * 1000.0
            with self._lock:
                self._encode_ms_total += encode_elapsed
                self._encode_samples += 1
                if self._encode_samples >= 30:
                    self._encode_ms_total *= 0.5
                    self._encode_samples = max(10, self._encode_samples // 2)
            produced = False
            for item in outputs or []:
                produced = True
                try:
                    self.on_frame(*item)
                except Exception:
                    pass
            if produced:
                encoded_frames += 1
            now = time.perf_counter()
            if now - window_start >= 1.0:
                with self._lock:
                    self._encoded_fps = encoded_frames / (now - window_start)
                window_start = now
                encoded_frames = 0

    def _run(self) -> None:
        window_start = time.perf_counter()
        window_frames = 0
        while not self._stop.is_set():
            if not self._active.wait(0.2):
                window_start = time.perf_counter()
                window_frames = 0
                continue
            started = time.perf_counter()
            if self.raw_encoder is not None and hasattr(self.capturer, "capture_raw"):
                queue_now = self._raw_queue
                if queue_now is not None and queue_now.qsize() >= max(1, queue_now.maxsize - 2):
                    raw = None
                else:
                    try:
                        raw = self.capturer.capture_raw()
                    except Exception as exc:
                        _debug_log(f"capture raw failed: {exc!r}")
                        raw = None
                if raw is not None and self._active.is_set() and not self._stop.is_set():
                    frame, width, height = raw
                    self._seq = (self._seq + 1) & 0xFFFFFFFF
                    q = self._raw_queue
                    if q is not None:
                        try:
                            q.put_nowait((frame, width, height, self._seq))
                        except queue.Full:
                            with self._lock:
                                self._raw_dropped += 1
                            try:
                                q.get_nowait()
                            except queue.Empty:
                                pass
                            try:
                                q.put_nowait((frame, width, height, self._seq))
                            except queue.Full:
                                pass
                        window_frames += 1
            else:
                try:
                    result = self.capturer.capture()
                except Exception as exc:
                    _debug_log(f"capture worker failed: {exc!r}")
                    result = None
                if result is not None and self._active.is_set() and not self._stop.is_set():
                    jpeg, width, height = result
                    self._seq = (self._seq + 1) & 0xFFFFFFFF
                    try:
                        self.on_frame(jpeg, width, height, self._seq)
                    except Exception:
                        pass
                    window_frames += 1
            now = time.perf_counter()
            if now - window_start >= 1.0:
                with self._lock:
                    self._fps = window_frames / (now - window_start)
                window_start = now
                window_frames = 0
            if self._wait_until(started + self.interval):
                break
