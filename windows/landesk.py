"""LanDesk for Windows: LAN remote desktop host + controller."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import tkinter as tk

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from landesk_core import edition as E
from landesk_core.protocol import VERSION


def _run_selftest() -> None:
    from landesk_core.audio import AUDIO_AVAILABLE, OpusDecoder, OpusEncoder
    from landesk_core.capture import ScreenCapturer
    from landesk_core.protocol import WINDOWS_DEFAULT_COLOR_MODE
    from landesk_core.security import generate_totp_secret, totp_code, verify_totp
    from landesk_core.video import H264_AVAILABLE, VideoDecoder, VideoEncoder

    result = {
        "version": VERSION,
        "edition": E.EDITION,
        "h264": bool(H264_AVAILABLE),
        "audio": bool(AUDIO_AVAILABLE),
        "default_color_mode": WINDOWS_DEFAULT_COLOR_MODE,
    }
    try:
        secret = generate_totp_secret()
        result["totp"] = bool(verify_totp(secret, totp_code(secret)))
    except Exception as exc:
        result["totp_error"] = repr(exc)
    try:
        import numpy as np

        frame = np.zeros((180, 320, 3), dtype=np.uint8)
        frame[:, :, 0] = 180
        for codec in ("h264", "hevc", "av1"):
            try:
                enc = VideoEncoder(320, 180, fps=30, codec=codec, hardware=False)
                payload, keyframe = enc.encode(frame)
                dec = VideoDecoder(codec)
                images = dec.decode(payload)
                result[f"video_{codec}"] = {
                    "bytes": len(payload),
                    "keyframe": bool(keyframe),
                    "decoded": len(images),
                }
            except Exception as exc:
                result[f"video_{codec}_error"] = repr(exc)
        try:
            enc444 = VideoEncoder(320, 180, fps=30, codec="h264", hardware=False, color_mode="444")
            payload444, keyframe444 = enc444.encode(frame)
            dec444 = VideoDecoder("h264", hardware=True)
            images444 = dec444.decode(payload444)
            result["video_h264_444"] = {
                "encoder": enc444.encoder_name,
                "color_mode": enc444.color_mode,
                "bytes": len(payload444),
                "keyframe": bool(keyframe444),
                "decoded": len(images444),
                "decode_backend": getattr(dec444, "backend_label", dec444.decoder_name),
                "hw_fallback": bool(getattr(dec444, "hw_fallback", False)),
            }
        except Exception as exc:
            result["video_h264_444_error"] = repr(exc)
    except Exception as exc:
        result["video_error"] = repr(exc)
    try:
        import numpy as np

        samples = (np.sin(np.linspace(0, 100, 960)) * 10000).astype(np.int16)
        samples = np.stack([samples, samples], axis=1)
        enc = OpusEncoder()
        dec = OpusDecoder()
        packet = enc.encode(samples)
        decoded = dec.decode(packet)
        result["opus"] = {"bytes": len(packet), "decoded": None if decoded is None else list(decoded.shape)}
    except Exception as exc:
        result["opus_error"] = repr(exc)
    try:
        cap = ScreenCapturer(quality=90, subsampling=2, draw_cursor=False)
        raw = cap.capture_raw()
        if raw is not None:
            frame, width, height = raw
            result["capture"] = [int(width), int(height)]
            enc = VideoEncoder(width, height, fps=60, codec="h264", hardware=False)
            started = time.perf_counter()
            payload, keyframe = enc.encode(frame)
            result["encode_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
            result["payload_bytes"] = len(payload)
            result["keyframe"] = bool(keyframe)
            dec = VideoDecoder("h264")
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
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


def _run_host_cli(args) -> int:
    from landesk_core.config import load_config
    from landesk_core.host_server import HostServer
    from landesk_core.winapi import get_local_ips

    cfg = load_config()
    if args.port:
        cfg["port"] = int(args.port)
    if args.password is not None:
        cfg["password"] = args.password
    if args.tls:
        cfg["tls"] = True
    if args.web:
        cfg["web_client"] = True
    if args.web_port:
        cfg["web_port"] = int(args.web_port)
    if args.no_discovery:
        enable_discovery = False
    else:
        enable_discovery = True
    server = HostServer(
        cfg,
        on_approval_request=lambda req: (
            print(f"连接请求：{req.get('name')} ({req.get('ip')}) mode={req.get('mode')}", flush=True),
            server.resolve_approval(req["client_id"], bool(args.approve_all)),
        ),
        enable_discovery=enable_discovery,
        bind_host=args.bind or "0.0.0.0",
    )
    server.start()
    ips = get_local_ips() or ["127.0.0.1"]
    print(f"LanDesk host v{VERSION} listening on:", flush=True)
    for ip in ips:
        print(f"  {ip}:{server.port}", flush=True)
    if server.cert_fingerprint:
        print(f"TLS fingerprint: {server.cert_fingerprint}", flush=True)
    if server.web_client_running:
        scheme = "https" if server.tls else "http"
        print(f"Web 控制端: {scheme}://{ips[0]}:{cfg.get('web_port', 8767)}/", flush=True)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("stopping...", flush=True)
    finally:
        server.stop()
    return 0


def _run_probe(args) -> int:
    from landesk_core.client import RemoteClient

    client = RemoteClient()
    info = client.connect(
        args.host,
        int(args.port or 8765),
        args.mode,
        "LanDesk-CLI",
        timeout=70.0,
        password=args.password or "",
        totp=args.totp or "",
        tls=bool(args.tls),
        fingerprint=args.fingerprint or "",
        codec=args.codec,
        quality=args.quality,
        resolution=args.resolution,
        color_mode=args.color,
        hardware=not args.no_hardware,
        bitrate_kbps=int(args.bitrate or 0),
        monitor=int(args.monitor or 0),
        audio=bool(args.audio),
        mic=bool(args.mic),
    )
    print(json.dumps(info, ensure_ascii=False, indent=2))
    client.disconnect()
    return 0


def main() -> None:
    if os.environ.get("LANDESK_SELFTEST"):
        _run_selftest()
        return
    parser = argparse.ArgumentParser(description=f"{E.APP_NAME}（{E.EDITION_LABEL}）")
    parser.add_argument("--version", action="store_true", help="显示版本")
    parser.add_argument("--selftest", action="store_true", help="运行自检")
    parser.add_argument("--host", action="store_true", help="无界面启动被控端")
    parser.add_argument("--probe", dest="host_addr", metavar="HOST", help="测试连接并打印远端信息")
    parser.add_argument("--bind", default="", help="被控端监听地址（默认 0.0.0.0）")
    parser.add_argument("--port", type=int, default=0, help="端口")
    parser.add_argument("--mode", choices=("control", "view"), default="view")
    parser.add_argument("--password", default="")
    parser.add_argument("--totp", default="")
    parser.add_argument("--tls", action="store_true")
    parser.add_argument("--fingerprint", default="")
    parser.add_argument("--codec", default="h264")
    parser.add_argument("--quality", default="high")
    parser.add_argument("--resolution", default="native")
    parser.add_argument("--color", default="444")
    parser.add_argument("--no-hardware", action="store_true")
    parser.add_argument("--bitrate", type=int, default=0)
    parser.add_argument("--monitor", type=int, default=0)
    parser.add_argument("--audio", action="store_true")
    parser.add_argument("--mic", action="store_true")
    parser.add_argument("--no-discovery", action="store_true")
    parser.add_argument("--approve-all", action="store_true")
    parser.add_argument("--web", action="store_true", help="启用浏览器 Web 控制端")
    parser.add_argument("--web-port", type=int, default=0, help="Web 控制端端口（默认 8767）")
    parser.add_argument("--autostart", action="store_true", help="由系统开机自启启动（默认最小化到托盘）")
    parser.add_argument("--apply-update", nargs=3, metavar=("NEW_EXE", "TARGET_EXE", "PID"), default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.version:
        print(f"{E.APP_NAME} {VERSION}（{E.EDITION_LABEL}）")
        return
    if args.selftest:
        _run_selftest()
        return
    if args.apply_update:
        from landesk_core.updater import apply_update
        new_exe, target_exe, pid_text = args.apply_update
        try:
            pid = int(pid_text)
        except ValueError:
            pid = 0
        raise SystemExit(0 if apply_update(new_exe, target_exe, pid, autostart=bool(args.autostart)) else 1)
    if args.host:
        raise SystemExit(_run_host_cli(args))
    if args.host_addr:
        args.host = args.host_addr
        raise SystemExit(_run_probe(args))
    set_dpi_awareness()
    from landesk_core.winapi import set_app_user_model_id
    set_app_user_model_id()
    try:
        from tkinterdnd2 import TkinterDnD

        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    init_theme(root)
    LanDeskApp(root, startup_from_autostart=bool(args.autostart))
    root.mainloop()


if __name__ == "__main__":
    from landesk_core.ui_app import LanDeskApp
    from landesk_core.ui_theme import init_theme
    from landesk_core.winapi import set_dpi_awareness

    main()
