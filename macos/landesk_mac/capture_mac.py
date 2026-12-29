"""Quartz-based macOS screen capture used by the shared host server."""
from __future__ import annotations

import io
import threading
import time
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import macapi


def _quartz():
    try:
        import Quartz
        return Quartz
    except Exception:
        return None


def encode_jpeg_rgb(frame, quality: int = 90, subsampling: int = 2) -> bytes:
    if isinstance(frame, Image.Image):
        image = frame
    else:
        array = np.asarray(frame)
        if array.ndim == 3 and array.shape[2] == 4:
            array = array[:, :, :3]
        image = Image.fromarray(array)
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=max(1, min(100, int(quality))), subsampling=max(0, min(2, int(subsampling))))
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
        self.last_error = ""

    def set_monitor(self, index: Optional[int]) -> None:
        self.monitor_index = index

    def set_target_width(self, width: Optional[int]) -> None:
        self.target_width = width

    def set_watermark(self, text: str) -> None:
        self.watermark = text or ""

    def _capture_rect(self) -> tuple[int, int, int, int]:
        if self.monitor_index is not None:
            return macapi.get_monitor_rect(self.monitor_index)
        return macapi.get_virtual_screen_rect()

    def _capture_quartz(self) -> Optional[Image.Image]:
        Q = _quartz()
        if Q is None:
            return None
        try:
            main = Q.CGMainDisplayID()
            ids = []
            try:
                result = Q.CGGetActiveDisplayList(16, None, None)
                ids = result[1] if len(result) >= 3 else []
            except Exception:
                ids = []
            if self.monitor_index is not None and 0 <= int(self.monitor_index) < len(ids):
                display = ids[int(self.monitor_index)]
            else:
                display = main
            cg_image = Q.CGDisplayCreateImage(display)
            if cg_image is None:
                return None
            width = int(Q.CGImageGetWidth(cg_image))
            height = int(Q.CGImageGetHeight(cg_image))
            bpr = int(Q.CGImageGetBytesPerRow(cg_image))
            provider = Q.CGImageGetDataProvider(cg_image)
            data = Q.CGDataProviderCopyData(provider)
            raw = bytes(data)
            image = Image.frombuffer("RGBA", (width, height), raw, "raw", "BGRA", bpr, 1)
            return image.convert("RGB")
        except Exception as exc:
            self.last_error = f"Quartz capture failed: {exc}"
            return None

    def _capture_pil(self) -> Optional[Image.Image]:
        try:
            x, y, w, h = self._capture_rect()
            grabber = getattr(Image, "Grab", None)
            if grabber is not None:
                return grabber.grab(bbox=(x, y, x + w, y + h)).convert("RGB")
            return ImageGrab.grab(bbox=(x, y, x + w, y + h)).convert("RGB")
        except Exception as exc:
            self.last_error = f"PIL capture failed: {exc}"
            return None

    def _prepare(self, image: Image.Image) -> Image.Image:
        target = self.target_width or self.max_width
        if target and image.width > int(target):
            ratio = float(target) / float(image.width)
            image = image.resize((max(1, int(image.width * ratio)), max(1, int(image.height * ratio))), Image.Resampling.BILINEAR)
        if self.watermark:
            try:
                draw = ImageDraw.Draw(image, "RGBA")
                draw.text((18, max(10, image.height - 36)), self.watermark, fill=(255, 255, 255, 150))
            except Exception:
                pass
        return image

    def capture_raw(self):
        image = self._capture_quartz()
        if image is None:
            image = self._capture_pil()
        if image is None:
            return None
        image = self._prepare(image)
        return np.asarray(image), image.width, image.height

    def capture(self) -> Optional[tuple[bytes, int, int]]:
        image = self._capture_quartz()
        if image is None:
            image = self._capture_pil()
        if image is None:
            return None
        image = self._prepare(image)
        jpeg = encode_jpeg_rgb(image, quality=self.quality, subsampling=self.subsampling)
        return jpeg, image.width, image.height
