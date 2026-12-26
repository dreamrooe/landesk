"""LanDesk for Windows: LAN remote desktop host + controller."""

from __future__ import annotations

import os
import sys
import tkinter as tk

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from landesk_core.ui_app import LanDeskApp
from landesk_core.ui_theme import init_theme
from landesk_core.winapi import set_dpi_awareness


def _run_selftest() -> None:
    import json
    import time
    from landesk_core.capture import ScreenCapturer
    from landesk_core.video import H264_AVAILABLE, H264Decoder, H264Encoder

    result = {"h264": bool(H264_AVAILABLE)}
    try:
        cap = ScreenCapturer(quality=90, subsampling=2)
        raw = cap.capture_raw()
        if raw is not None:
            frame, width, height = raw
            result["capture"] = [int(width), int(height)]
            enc = H264Encoder(width, height, fps=240)
            started = time.perf_counter()
            payload, keyframe = enc.encode(frame)
            result["encode_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
            result["payload_bytes"] = len(payload)
            result["keyframe"] = bool(keyframe)
            dec = H264Decoder()
            images = dec.decode(payload)
            result["decoded"] = len(images)
            if images:
                result["decoded_size"] = list(images[0].size)
    except Exception as exc:
        result["error"] = repr(exc)
    out = os.environ.get("LANDESK_SELFTEST_OUT")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False)


def main() -> None:
    if os.environ.get("LANDESK_SELFTEST"):
        _run_selftest()
        return
    set_dpi_awareness()
    try:
        from tkinterdnd2 import TkinterDnD

        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    init_theme(root)
    LanDeskApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
