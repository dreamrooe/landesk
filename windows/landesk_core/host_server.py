"""Host (controlled side) server: connection handshake, frame streaming, input injection."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import socket
import ssl
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from . import edition as E
from .audio import AUDIO_AVAILABLE, AudioCaptureWorker, AudioPlayer, MicCaptureWorker
from .capture import CaptureWorker, ScreenCapturer, encode_jpeg_rgb
from .config import host_name as default_host_name, receive_dir, recordings_dir
from .discovery import DiscoveryResponder
from .gamepad_win import GamepadInjector
from .input_win import InputInjector, InputWorker
from .net_util import enable_tcp_nodelay
from .protocol import (
    APP_NAME,
    APPROVAL_TIMEOUT,
    AUTH_TIMEOUT,
    CODECS,
    DEFAULT_FPS,
    DEFAULT_PERMISSIONS,
    DISCOVERY_PORT,
    FPS_OPTIONS,
    MAX_CHAT_LENGTH,
    MAX_CLIPBOARD_LENGTH,
    MAX_FRAME_SIZE,
    MAX_TERMINAL_OUTPUT,
    MAX_TEXT_LENGTH,
    VERSION,
    WEB_PORT,
    clamp01,
    normalize_codec,
    normalize_color_mode,
    normalize_fps,
    normalize_mode,
    normalize_permissions,
    normalize_quality,
    normalize_resolution,
    pack_audio_frame,
    pack_file_chunk,
    pack_frame,
    pack_h264_frame,
    pack_mic_frame,
    pack_video_frame,
    quality_bitrate_kbps,
    quality_crf,
    quality_jpeg,
    resolution_width,
    unpack_audio_frame,
    unpack_file_chunk,
)
from .security import (
    AuditLog,
    AudioMute,
    PhysicalInputLock,
    PowerController,
    PreventSleep,
    SessionRecorder,
    WallpaperHider,
    cert_fingerprint,
    host_ssl_context,
    run_terminal_command,
    send_magic_packet,
    verify_password,
    verify_totp,
)
from .video import H264_AVAILABLE, VIDEO_AVAILABLE, VideoEncoder
from .udp_video import (
    FrameRing,
    UDP_ACK_MAGIC,
    UDP_CONTROL_HEADER,
    UDP_DEFAULT_PORT_OFFSET,
    UDP_HELLO_MAGIC,
    UDP_KEYFRAME_MAGIC,
    UDP_MTU,
    UDP_NACK_MAGIC,
    UDP_PING_MAGIC,
    UDP_PONG_MAGIC,
    UDP_TOKEN_SIZE,
    fragment_frame,
    pack_ack,
    pack_pong,
    parse_bitmap,
    parse_nack,
    parse_ping,
    retransmit_packets,
)
from .virtual_display import VirtualDisplayManager, list_displays as list_display_adapters, preference_enabled
from .web_client import WebClientServer
from .winapi import (
    enumerate_monitors,
    get_clipboard_image,
    get_clipboard_text,
    get_cursor_pos,
    get_cursor_state,
    get_mac_address,
    get_monitor_rect,
    get_virtual_screen_rect,
    set_clipboard_image,
    set_clipboard_text,
)

_INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN_NAMES = {
    "con", "prn", "aux", "nul",
    *{f"com{i}" for i in range(1, 10)},
    *{f"lpt{i}" for i in range(1, 10)},
}

KEYFRAME_TIMEOUT_S = 0.6
KEYFRAME_MAX_RETRIES = 2


def _friendly_bind_error(exc: Exception, port: int) -> str:
    code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
    if code == 10048:
        return f"端口 {port} 已被占用，请更换端口或关闭占用该端口的程序"
    if code == 10013:
        return f"端口 {port} 被系统禁止访问，请更换端口"
    return f"无法启动被控服务：{exc}"


def _sanitize_name(value: object) -> str:
    if not isinstance(value, str):
        return "未知设备"
    name = "".join(ch for ch in value if ch.isprintable()).strip()
    return name[:40] or "未知设备"


def _sanitize_rel_path(value: object) -> Optional[list[str]]:
    if not isinstance(value, str):
        return None
    raw = value.replace("\\", "/").strip("/")
    if not raw:
        return None
    parts: list[str] = []
    for component in raw.split("/"):
        component = component.strip()
        if component in ("", ".", ".."):
            continue
        component = _INVALID_WIN_CHARS.sub("_", component).strip(" .")
        if not component:
            component = "_"
        if component.lower() in _RESERVED_WIN_NAMES:
            component = "_" + component
        if len(component) > 120:
            stem, dot, ext = component.rpartition(".")
            if dot and len(ext) <= 16:
                component = stem[: 120 - len(ext) - 1] + "." + ext
            else:
                component = component[:120]
        parts.append(component)
        if len(parts) >= 12:
            break
    return parts or None


def _unique_name(root: Path, name: str) -> str:
    if not (root / name).exists():
        return name
    stem, dot, suffix = name.rpartition(".")
    if not dot or len(suffix) > 16:
        stem, suffix = name, ""
    index = 1
    while True:
        candidate = f"{stem} ({index}){('.' + suffix) if suffix else ''}"
        if not (root / candidate).exists():
            return candidate
        index += 1


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, dot, suffix = path.name.rpartition(".")
    if not dot or len(suffix) > 16:
        stem, suffix = path.name, ""
    index = 1
    while True:
        candidate = path.with_name(f"{stem} ({index}){('.' + suffix) if suffix else ''}")
        if not candidate.exists():
            return candidate
        index += 1


def _coerce_transfer_id(value: object) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number < 0 or number > 0xFFFFFFFF:
        return None
    return number


@dataclass
class ClientSession:
    id: int
    websocket: object
    name: str
    ip: str
    requested_mode: str
    mode: str
    client_version: str = ""
    reason: str = ""
    fps: int = DEFAULT_FPS
    codec: str = "jpeg"
    monitor: int = 0
    quality: str = "high"
    resolution: str = "native"
    color_mode: str = "420"
    hardware: bool = True
    bitrate_kbps: int = 0
    custom_crf: int = 20
    audio: bool = False
    mic: bool = False
    needs_keyframe: bool = False
    keyframe_wait_since: float = 0.0
    keyframe_wait_deadline: float = 0.0
    keyframe_retries: int = 0
    keyframe_fallbacks: int = 0
    frames_dropped: int = 0
    connected_at: float = field(default_factory=time.monotonic)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    video_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    frame_event: asyncio.Event = field(default_factory=asyncio.Event)
    latest_frame: Optional[bytes] = None
    frame_queue: Optional[asyncio.Queue] = None
    sender_task: Optional[asyncio.Task] = None
    bytes_sent: int = 0
    last_denied_toast: float = 0.0
    game_mode: bool = False
    game_prev: Optional[dict] = None
    dropped_total: int = 0
    effective_fps: int = DEFAULT_FPS
    rx_fps: float = 0.0
    rx_decode_ms: float = 0.0
    rx_dropped: int = 0
    rx_bad_reports: int = 0
    rx_good_reports: int = 0
    rx_last_report: float = 0.0
    bitrate_recovery_at: float = 0.0
    udp_token: Optional[bytes] = None
    udp_addr: Optional[tuple] = None
    udp_transport: object = None
    udp_ready: bool = False
    udp_fec: bool = False
    udp_ring: FrameRing = field(default_factory=FrameRing)
    udp_frames_sent: int = 0
    udp_nacks: int = 0
    udp_retransmits: int = 0
    udp_loss_rate: float = 0.0
    udp_rtt_ms: float = 0.0
    udp_jitter_ms: float = 0.0
    udp_reorder: int = 0
    view_width: int = 0
    view_height: int = 0
    view_fullscreen: bool = False


class HostUdpProtocol(asyncio.DatagramProtocol):
    """DatagramProtocol adapter forwarding packets into HostServer."""

    def __init__(self, server: "HostServer"):
        self._server = server
        self.transport = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        self._server._handle_udp_datagram(data, addr, self.transport)

    def error_received(self, exc: Exception) -> None:
        return


class HostServer:
    def __init__(
        self,
        config: dict,
        on_clients_changed: Optional[Callable[[list[dict]], None]] = None,
        on_status: Optional[Callable[[dict], None]] = None,
        on_file_received: Optional[Callable[[dict], None]] = None,
        on_file_batch: Optional[Callable[[dict], None]] = None,
        on_approval_request: Optional[Callable[[dict], None]] = None,
        on_chat: Optional[Callable[[dict], None]] = None,
        on_annotation: Optional[Callable[[dict], None]] = None,
        on_terminal: Optional[Callable[[dict], None]] = None,
        on_power: Optional[Callable[[dict], None]] = None,
        injector: Optional[InputInjector] = None,
        capturer: Optional[ScreenCapturer] = None,
        enable_discovery: bool = True,
        bind_host: str = "0.0.0.0",
        discovery_port: int = DISCOVERY_PORT,
        receive_root: Optional[Path] = None,
    ):
        self._config = dict(config)
        self._config.setdefault("host_name", default_host_name())
        self._config_lock = threading.Lock()
        self.on_clients_changed = on_clients_changed
        self.on_status = on_status
        self.on_file_received = on_file_received
        self.on_file_batch = on_file_batch
        self.on_approval_request = on_approval_request
        self.on_chat = on_chat
        self.on_annotation = on_annotation
        self.on_terminal = on_terminal
        self.on_power = on_power
        self._injector = injector or InputInjector()
        self._input_worker = InputWorker(self._injector, high_priority=True, on_ack=self._on_input_ack)
        self._gamepad = GamepadInjector()
        default_capturer = capturer is None
        self._capturer = capturer or ScreenCapturer(quality=90, subsampling=2, draw_cursor=False)
        self._bind_host = bind_host
        self._receive_root = Path(receive_root) if receive_root is not None else receive_dir()
        self._receive_root.mkdir(parents=True, exist_ok=True)
        self._file_roots = [Path(item).expanduser().resolve() for item in (config.get("file_roots") or [str(Path.home())])]
        self._h264_lock = threading.Lock()
        self._encoders: dict[str, VideoEncoder] = {}
        self._h264_encoder = None
        self._h264_available = VIDEO_AVAILABLE
        self._video_available = VIDEO_AVAILABLE
        raw_encoder = self._encode_raw_frame if hasattr(self._capturer, "capture_raw") else None
        self._capture_worker = CaptureWorker(self._capturer, self._on_capture_frame, fps=float(self.fps), raw_encoder=raw_encoder)
        self._quality = 90 if default_capturer else 100
        self._quality_lock = threading.Lock()
        self._last_quality_change = time.monotonic()
        self._discovery = DiscoveryResponder(self._discovery_info, port=discovery_port) if enable_discovery else None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._server = None
        self._servers: list = []
        self._clients: dict[int, ClientSession] = {}
        self._udp_transports: list = []
        self._udp_sessions: dict[bytes, ClientSession] = {}
        self.udp_port: int = 0
        self._clients_snapshot: list[dict] = []
        self._controller_id: Optional[int] = None
        self._next_client_id = 1
        self._stats_task: Optional[asyncio.Task] = None
        self._clipboard_task: Optional[asyncio.Task] = None
        self._cursor_task: Optional[asyncio.Task] = None
        self._last_stats_time = time.monotonic()
        self._last_dropped_total = 0
        self._encoder_rebuilds = 0
        self._keyframe_requests = 0
        self._last_clipboard = ""
        self._last_clipboard_image = b""
        self._file_transfers: dict[int, dict] = {}
        self._file_batches: dict[str, dict[str, str]] = {}
        self._approval_events: dict[int, asyncio.Event] = {}
        self._approval_results: dict[int, bool] = {}
        self._audit = AuditLog()
        self._permissions = normalize_permissions(config.get("permissions"))
        self._tls = bool(config.get("tls", False))
        self._ssl_context = None
        self._cert_fingerprint = ""
        self._audio_worker: Optional[AudioCaptureWorker] = None
        self._mic_player: Optional[AudioPlayer] = None
        self._web_server: Optional[WebClientServer] = None
        self._web_port = int(config.get("web_port", WEB_PORT) or WEB_PORT)
        self._web_enabled = bool(config.get("web_client", False))
        self._audio_seq = 0
        self._recorder: Optional[SessionRecorder] = None
        self._recording_path: Optional[Path] = None
        self._host_mute = AudioMute()
        self._physical_lock = PhysicalInputLock()
        self._prevent_sleep = PreventSleep()
        self._wallpaper = WallpaperHider()
        self._virtual_display = VirtualDisplayManager(
            resolution=str(config.get("virtual_display_resolution") or "1920x1080"),
            refresh=int(config.get("virtual_display_refresh") or 60),
        )
        try:
            self._virtual_display.recover_pending()
        except Exception:
            pass
        self._monitors = self._enumerate_typed_monitors()
        self._annotations: list[dict] = []
        self._chat_history: list[dict] = []
        self._ready = threading.Event()
        self._start_error: Optional[str] = None
        self._running = False

    # ------------------------------------------------------------------ config
    @property
    def port(self) -> int:
        with self._config_lock:
            return int(self._config.get("port", 8765))

    @property
    def fps(self) -> int:
        with self._config_lock:
            try:
                value = int(self._config.get("fps", DEFAULT_FPS))
            except (TypeError, ValueError):
                return DEFAULT_FPS
            return value if value in FPS_OPTIONS else DEFAULT_FPS

    @property
    def allow_control(self) -> bool:
        with self._config_lock:
            return bool(self._config.get("allow_control", True))

    @property
    def host_name(self) -> str:
        with self._config_lock:
            return str(self._config.get("host_name") or default_host_name())

    def set_host_name(self, name: str) -> None:
        value = str(name or "").strip() or default_host_name()
        with self._config_lock:
            self._config["host_name"] = value

    @property
    def is_running(self) -> bool:
        return self._running

    def _active_encoder_name(self, codec: str) -> str:
        with self._h264_lock:
            encoder = self._encoders.get(codec)
            return str(getattr(encoder, "encoder_name", "") or "")

    @property
    def target_fps(self) -> int:
        clients = list(self._clients.values())
        if clients:
            return max(getattr(client, "effective_fps", client.fps) for client in clients)
        return DEFAULT_FPS

    @property
    def quality(self) -> int:
        with self._quality_lock:
            return self._quality

    def set_fps(self, fps: int) -> None:
        try:
            value = int(fps)
        except (TypeError, ValueError):
            return
        if value not in FPS_OPTIONS:
            return
        with self._config_lock:
            self._config["fps"] = value
        self._apply_capture_fps()

    def _apply_capture_fps(self) -> None:
        self._capture_worker.set_fps(float(self.target_fps))

    def _adjust_quality(self, delta: int, min_interval: float) -> None:
        now = time.monotonic()
        with self._quality_lock:
            if now - self._last_quality_change < min_interval:
                return
            new_quality = max(80, min(100, self._quality + delta))
            if new_quality == self._quality:
                return
            self._quality = new_quality
            self._last_quality_change = now
        self._capture_worker.set_quality(new_quality)

    def _note_congestion(self) -> None:
        controller = self._active_controller()
        if controller is not None and controller.game_mode:
            return
        self._adjust_quality(-10, 0.5)

    def _note_healthy(self) -> None:
        self._adjust_quality(10, 2.0)

    def set_allow_control(self, allow: bool) -> None:
        with self._config_lock:
            self._config["allow_control"] = bool(allow)
        if not allow:
            self._schedule(self._enforce_view_only())

    @property
    def password(self) -> str:
        with self._config_lock:
            return str(self._config.get("password") or "")

    @property
    def totp_secret(self) -> str:
        with self._config_lock:
            return str(self._config.get("totp_secret") or "")

    @property
    def require_approval(self) -> bool:
        with self._config_lock:
            return bool(self._config.get("require_approval", False))

    @property
    def allow_multi_control(self) -> bool:
        with self._config_lock:
            return bool(self._config.get("allow_multi_control", False))

    @property
    def permissions(self) -> dict:
        with self._config_lock:
            return dict(self._permissions)

    @property
    def tls(self) -> bool:
        return self._tls

    @property
    def cert_fingerprint(self) -> str:
        return self._cert_fingerprint

    @property
    def monitors(self) -> list[dict]:
        return [dict(item) for item in self._monitors]

    def _enumerate_typed_monitors(self) -> list[dict]:
        monitors = enumerate_monitors()
        adapters = {}
        try:
            adapters = {item.device: item for item in list_display_adapters()}
        except Exception:
            adapters = {}
        for item in monitors:
            adapter = adapters.get(str(item.get("device") or ""))
            item["virtual"] = bool(getattr(adapter, "virtual", False))
            item["name"] = str(getattr(adapter, "name", "") or "")
            item["monitor"] = str(getattr(adapter, "monitor", "") or "")
        return monitors

    def refresh_monitors(self) -> list[dict]:
        self._monitors = self._enumerate_typed_monitors()
        return self.monitors

    def virtual_display_status(self) -> dict:
        return self._virtual_display.status()

    def _virtual_monitor_index(self) -> Optional[int]:
        target = str(self._virtual_display.status().get("device") or "")
        for index, item in enumerate(self._monitors):
            if not item.get("virtual"):
                continue
            if not target or str(item.get("device") or "") == target:
                return index
        for index, item in enumerate(self._monitors):
            if item.get("virtual"):
                return index
        return None

    def _maybe_enable_virtual_display(self) -> dict:
        with self._config_lock:
            enabled = preference_enabled(self._config.get("virtual_display", "auto"))
            resolution = str(self._config.get("virtual_display_resolution") or "1920x1080")
            refresh = int(self._config.get("virtual_display_refresh") or 60)
        if not enabled:
            return {"ok": False, "disabled": True}
        if os.environ.get("LANDESK_TEST_MODE"):
            return {"ok": False, "disabled": True, "test_mode": True}
        result = self._virtual_display.enable(resolution, refresh)
        self.refresh_monitors()
        return result

    def _maybe_disable_virtual_display(self) -> None:
        result = self._virtual_display.disable(restore=True)
        self.refresh_monitors()
        if not result.get("ok"):
            self._audit.write("virtual_display_restore_failed", error=str(result.get("error") or ""))
        elif result.get("restored"):
            self._audit.write("virtual_display_restored")

    def set_virtual_display(self, enabled: bool, resolution: Optional[str] = None,
                            refresh: Optional[int] = None) -> dict:
        with self._config_lock:
            self._config["virtual_display"] = "auto" if enabled else "off"
            if resolution:
                self._config["virtual_display_resolution"] = str(resolution)
            if refresh:
                try:
                    self._config["virtual_display_refresh"] = int(refresh)
                except (TypeError, ValueError):
                    pass
        if resolution or refresh:
            self._virtual_display.configure(resolution, refresh)
        if not enabled:
            self._maybe_disable_virtual_display()
            for item in list(self._clients.values()):
                if item.monitor >= len(self._monitors):
                    item.monitor = 0
            self._apply_capture_settings()
            return {"ok": True, "enabled": False}
        return {"ok": True, "enabled": True}

    def set_virtual_display_options(self, resolution: Optional[str] = None,
                                    refresh: Optional[int] = None) -> None:
        with self._config_lock:
            if resolution:
                self._config["virtual_display_resolution"] = str(resolution)
            if refresh:
                try:
                    self._config["virtual_display_refresh"] = int(refresh)
                except (TypeError, ValueError):
                    pass
        self._virtual_display.configure(resolution, refresh)

    def restore_virtual_display_topology(self) -> dict:
        result = self._virtual_display.disable(restore=True)
        self.refresh_monitors()
        return result

    def _has_permission(self, key: str) -> bool:
        with self._config_lock:
            return bool(self._permissions.get(key, True))

    def set_permissions(self, permissions: dict) -> None:
        with self._config_lock:
            self._permissions = normalize_permissions(permissions)
        if not self._has_permission("audio"):
            for client in list(self._clients.values()):
                client.audio = False
        if not self._has_permission("mic"):
            for client in list(self._clients.values()):
                client.mic = False
        self._sync_audio()
        self._publish_clients()

    def set_password(self, password: str) -> None:
        with self._config_lock:
            self._config["password"] = str(password or "")

    def set_totp_secret(self, secret: str) -> None:
        with self._config_lock:
            self._config["totp_secret"] = str(secret or "")

    def set_require_approval(self, required: bool) -> None:
        with self._config_lock:
            self._config["require_approval"] = bool(required)

    def set_allow_multi_control(self, allow: bool) -> None:
        with self._config_lock:
            self._config["allow_multi_control"] = bool(allow)

    def set_auto_lock(self, enabled: bool) -> None:
        with self._config_lock:
            self._config["auto_lock"] = bool(enabled)

    def _start_web_client(self) -> None:
        if self._web_server is not None:
            return
        try:
            server = WebClientServer(
                port=self._web_port,
                bind_host=self._bind_host,
                ssl_context=self._ssl_context if self._tls else None,
            )
            server.start()
            self._web_server = server
            self._audit.write("web_client_start", port=self._web_port)
        except Exception as exc:
            self._audit.write("web_client_error", error=str(exc))

    def _stop_web_client(self) -> None:
        server = self._web_server
        self._web_server = None
        if server is not None:
            server.stop()

    def set_web_client(self, enabled: bool) -> None:
        enabled = bool(enabled)
        with self._config_lock:
            self._config["web_client"] = enabled
        if enabled:
            self._start_web_client()
        else:
            self._stop_web_client()

    def set_web_port(self, port: int) -> None:
        try:
            value = int(port)
        except (TypeError, ValueError):
            return
        if not (1 <= value <= 65535):
            return
        with self._config_lock:
            self._web_port = value
            self._config["web_port"] = value
        if self._web_server is not None:
            self._stop_web_client()
            self._start_web_client()

    @property
    def web_client_running(self) -> bool:
        return self._web_server is not None

    def set_file_roots(self, roots: list[str]) -> None:
        cleaned = [Path(item).expanduser().resolve() for item in roots if str(item).strip()]
        if not cleaned:
            cleaned = [Path.home().resolve()]
        with self._config_lock:
            self._file_roots = cleaned
            self._config["file_roots"] = [str(item) for item in cleaned]

    def send_chat(self, text: str, sender: str = "被控端") -> None:
        value = str(text or "").strip()[:MAX_CHAT_LENGTH]
        if not value:
            return
        payload = {"type": "chat", "from": sender, "text": value, "time": time.time()}
        self._chat_history.append(payload)
        self._chat_history = self._chat_history[-200:]
        self._schedule(self._broadcast_json(payload))

    def resolve_approval(self, client_id: int, approved: bool) -> None:
        self._approval_results[int(client_id)] = bool(approved)
        event = self._approval_events.get(int(client_id))
        if event is not None:
            loop = self._loop
            if loop and loop.is_running():
                loop.call_soon_threadsafe(event.set)

    def set_host_mute(self, muted: bool) -> bool:
        ok = self._host_mute.set_muted(muted)
        with self._config_lock:
            self._config["host_mute"] = bool(muted)
        self._audit.write("host_mute", muted=bool(muted), ok=ok)
        return ok

    def set_physical_input_lock(self, locked: bool) -> bool:
        locked = bool(locked)
        with self._config_lock:
            self._config["physical_input_lock"] = locked
        should_lock = locked and self._active_controller() is not None
        if should_lock or self._physical_lock.locked:
            ok = self._physical_lock.set_locked(should_lock)
        else:
            ok = True
        self._audit.write("physical_input_lock", locked=should_lock, ok=ok)
        return ok

    def set_hide_wallpaper(self, hidden: bool) -> bool:
        ok = self._wallpaper.set_hidden(hidden)
        with self._config_lock:
            self._config["hide_wallpaper"] = bool(hidden)
        return ok

    def set_prevent_sleep(self, active: bool) -> None:
        self._prevent_sleep.set_active(active)
        with self._config_lock:
            self._config["prevent_sleep"] = bool(active)

    def set_watermark(self, text: str) -> None:
        with self._config_lock:
            self._config["watermark"] = str(text or "")
        try:
            self._capturer.set_watermark(str(text or ""))
        except Exception:
            pass

    def start_recording(self, path: Optional[Path] = None) -> Optional[Path]:
        if self._recorder is not None:
            return self._recording_path
        if path is None:
            path = recordings_dir() / time.strftime("LanDesk-%Y%m%d-%H%M%S.mp4")
        vx, vy, vw, vh = get_virtual_screen_rect()
        self._recorder = SessionRecorder(path, vw, vh, fps=min(30, max(10, self.target_fps)))
        self._recording_path = path
        with self._config_lock:
            self._config["recording"] = True
        self._audit.write("recording_start", path=str(path))
        return path

    def stop_recording(self) -> Optional[str]:
        recorder = self._recorder
        self._recorder = None
        with self._config_lock:
            self._config["recording"] = False
        if recorder is None:
            return None
        error = recorder.close()
        self._audit.write("recording_stop", path=str(self._recording_path or ""), frames=recorder.frames, error=error or "")
        return error

    @property
    def recording(self) -> bool:
        return self._recorder is not None

    def _active_controller(self) -> Optional[ClientSession]:
        if self._controller_id is not None:
            client = self._clients.get(self._controller_id)
            if client is not None:
                return client
        for client in self._clients.values():
            if client.mode == "control":
                return client
        return None

    def _active_video_settings(self) -> dict:
        controller = self._active_controller()
        source = controller or next(iter(self._clients.values()), None)
        if source is None:
            with self._config_lock:
                return {
                    "codec": normalize_codec(self._config.get("codec"), "h264"),
                    "quality": normalize_quality(self._config.get("quality"), "high"),
                    "resolution": normalize_resolution(self._config.get("resolution"), "native"),
                    "color_mode": normalize_color_mode(self._config.get("color_mode"), "420"),
                    "hardware": bool(self._config.get("hardware", True)),
                    "bitrate_kbps": int(self._config.get("bitrate_kbps", 0) or 0),
                    "custom_crf": int(self._config.get("custom_crf", 20) or 20),
                    "adaptive_bitrate": bool(self._config.get("adaptive_bitrate", True)),
                    "bandwidth_limit_kbps": int(self._config.get("bandwidth_limit_kbps", 0) or 0),
                }
        return {
            "codec": source.codec,
            "quality": source.quality,
            "resolution": source.resolution,
            "color_mode": source.color_mode,
            "hardware": source.hardware,
            "bitrate_kbps": source.bitrate_kbps,
            "custom_crf": source.custom_crf,
            "adaptive_bitrate": bool(self._config.get("adaptive_bitrate", True)),
            "bandwidth_limit_kbps": int(self._config.get("bandwidth_limit_kbps", 0) or 0),
        }

    def _apply_capture_settings(self) -> None:
        controller = self._active_controller()
        source = controller or next(iter(self._clients.values()), None)
        monitor = source.monitor if source is not None else 0
        try:
            self._capturer.set_monitor(monitor)
        except Exception:
            pass
        try:
            self._injector.set_monitor_rect(get_monitor_rect(monitor))
        except Exception:
            pass
        resolution = source.resolution if source is not None else "native"
        target_width = resolution_width(resolution)
        if (
            target_width is None
            and source is not None
            and bool(self._config.get("adaptive_resolution", True))
            and int(getattr(source, "view_width", 0) or 0) > 0
        ):
            try:
                _mx, _my, mw, mh = get_monitor_rect(monitor)
                view_w = int(source.view_width)
                view_h = int(getattr(source, "view_height", 0) or 0)
                fit_w = view_w
                if view_h > 0 and mw > 0 and mh > 0:
                    fit_w = min(view_w, int(view_h * mw / float(mh)))
                target_width = max(320, fit_w & ~1)
            except Exception:
                target_width = None
        try:
            self._capturer.set_target_width(target_width)
        except Exception:
            pass
        self._capture_worker.set_fps(float(self.target_fps))
        self._capture_worker.set_active(bool(self._clients))
        self._sync_audio()

    def _sync_audio(self) -> None:
        want_audio = any(client.audio for client in self._clients.values()) and self._has_permission("audio") and AUDIO_AVAILABLE
        if want_audio and self._audio_worker is None:
            self._audio_worker = AudioCaptureWorker(self._on_audio_packet, loopback=True)
            self._audio_worker.start()
        elif not want_audio and self._audio_worker is not None:
            self._audio_worker.stop()
            self._audio_worker = None
        want_mic = any(client.mic for client in self._clients.values()) and self._has_permission("mic") and AUDIO_AVAILABLE
        if want_mic and self._mic_player is None:
            self._mic_player = AudioPlayer()
        elif not want_mic and self._mic_player is not None:
            self._mic_player.close()
            self._mic_player = None

    def _on_audio_packet(self, payload: bytes, sample_rate: int, channels: int) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        self._audio_seq = (self._audio_seq + 1) & 0xFFFFFFFF
        frame = pack_audio_frame(self._audio_seq, sample_rate, channels, payload)
        try:
            loop.call_soon_threadsafe(self._distribute_audio, frame)
        except RuntimeError:
            pass

    def _distribute_audio(self, frame: bytes) -> None:
        for client in list(self._clients.values()):
            if not client.audio:
                continue
            try:
                asyncio.create_task(self._send_binary(client, frame))
            except Exception:
                pass

    async def _send_binary(self, client: ClientSession, data: bytes) -> None:
        try:
            async with client.send_lock:
                await client.websocket.send(data)
        except Exception:
            pass

    def _on_mic_packet(self, payload: bytes, sample_rate: int, channels: int) -> None:
        player = self._mic_player
        if player is not None:
            player.play(payload)

    def get_clients(self) -> list[dict]:
        return [dict(item) for item in self._clients_snapshot]

    # --------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        try:
            # Large native/2K/4K frames need the asyncio sender to get GIL
            # slices often; 1080p is faster with the standard 5 ms interval.
            resolution = str(self._config.get("resolution") or "native")
            sys.setswitchinterval(0.001 if resolution in ("native", "1440p", "4k") else 0.005)
        except Exception:
            pass
        self._ready.clear()
        self._start_error = None
        self._thread = threading.Thread(target=self._thread_main, name="LanDeskHost", daemon=True)
        self._thread.start()
        if not self._ready.wait(6.0):
            raise RuntimeError("启动被控服务超时")
        if self._start_error:
            error = self._start_error
            self._thread = None
            raise RuntimeError(error)

    def stop(self) -> None:
        loop = self._loop
        if loop and loop.is_running():
            try:
                future = asyncio.run_coroutine_threadsafe(self._stop_async(), loop)
                future.result(timeout=5.0)
            except Exception:
                pass
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        self._thread = None
        self._loop = None
        self._running = False
        try:
            self._input_worker.stop()
        except Exception:
            pass

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._start_async())
        except Exception as exc:
            self._start_error = _friendly_bind_error(exc, self.port)
            self._ready.set()
            try:
                loop.close()
            except Exception:
                pass
            return
        try:
            loop.run_forever()
        finally:
            try:
                loop.run_until_complete(self._shutdown_async())
            except Exception:
                pass
            try:
                pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass

    async def _start_async(self) -> None:
        port = self.port
        ssl_context = None
        if self._tls:
            try:
                ssl_context = host_ssl_context(self.host_name)
                cert_path = Path(__file__).resolve().parent.parent / "certs" / "server.crt"
                from .config import cert_dir
                self._cert_fingerprint = cert_fingerprint(cert_dir() / "server.crt")
            except Exception as exc:
                self._start_error = f"TLS 证书初始化失败：{exc}"
                self._ready.set()
                raise
        self._ssl_context = ssl_context
        bind_host = str(self._bind_host or "0.0.0.0")
        if bind_host in ("0.0.0.0", "::", "", "dual"):
            hosts = ["0.0.0.0", "::"] if E.SUPPORTS_PUBLIC_IPV6 else ["0.0.0.0"]
        else:
            hosts = [bind_host]
        last_error: Optional[Exception] = None
        for host in hosts:
            try:
                server = await serve(
                    self._handle_connection,
                    host,
                    port,
                    ssl=ssl_context,
                    max_size=MAX_FRAME_SIZE,
                    compression=None,
                    write_limit=2 * 1024 * 1024,
                    ping_interval=20,
                    ping_timeout=20,
                )
                self._servers.append(server)
            except Exception as exc:
                last_error = exc
                if host == "::":
                    continue
                raise
        if not self._servers:
            raise last_error or OSError("无法监听端口")
        self._server = self._servers[0]
        await self._start_udp()
        self._running = True
        if self._config.get("prevent_sleep", True):
            self._prevent_sleep.set_active(True)
        if self._config.get("hide_wallpaper", False):
            self._wallpaper.set_hidden(True)
        if self._config.get("host_mute", False):
            self._host_mute.set_muted(True)
        if self._config.get("recording", False):
            self.start_recording()
        self._last_stats_time = time.monotonic()
        try:
            self._last_clipboard = (await asyncio.to_thread(get_clipboard_text))[:MAX_CLIPBOARD_LENGTH]
        except Exception:
            self._last_clipboard = ""
        self._capture_worker.start()
        if self._discovery is not None:
            self._discovery.start()
        if self._web_enabled:
            self._start_web_client()
        self._stats_task = asyncio.create_task(self._stats_loop())
        self._clipboard_task = asyncio.create_task(self._clipboard_loop())
        self._cursor_task = asyncio.create_task(self._cursor_loop())
        self._ready.set()

    async def _start_udp(self) -> None:
        loop = asyncio.get_running_loop()
        bind_host = str(self._bind_host or "0.0.0.0")
        if bind_host in ("0.0.0.0", "::", "", "dual"):
            targets = [("0.0.0.0", socket.AF_INET)]
            if E.SUPPORTS_PUBLIC_IPV6:
                targets.append(("::", socket.AF_INET6))
        elif ":" in bind_host:
            targets = [(bind_host, socket.AF_INET6)]
        else:
            targets = [(bind_host, socket.AF_INET)]
        preferred = self.port + UDP_DEFAULT_PORT_OFFSET
        if not (1 <= preferred <= 65535):
            preferred = 0
        for host, family in targets:
            if self.udp_port:
                candidates = [self.udp_port]
            else:
                candidates = [preferred] if preferred else [0]
                if 0 not in candidates:
                    candidates.append(0)
            for port_candidate in candidates:
                sock = None
                try:
                    sock = socket.socket(family, socket.SOCK_DGRAM)
                    sock.setblocking(False)
                    if family == socket.AF_INET6:
                        try:
                            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                        except OSError:
                            pass
                    sock.bind((host, port_candidate))
                    transport, protocol = await loop.create_datagram_endpoint(
                        lambda: HostUdpProtocol(self),
                        sock=sock,
                    )
                    self._udp_transports.append(transport)
                    if not self.udp_port:
                        try:
                            self.udp_port = int(transport.get_extra_info("sockname")[1])
                        except Exception:
                            self.udp_port = port_candidate
                    break
                except Exception:
                    try:
                        if sock is not None:
                            sock.close()
                    except Exception:
                        pass
                    continue

    def _stop_udp(self) -> None:
        for transport in list(self._udp_transports):
            try:
                transport.close()
            except Exception:
                pass
        self._udp_transports.clear()
        self._udp_sessions.clear()
        for client in list(self._clients.values()):
            client.udp_ready = False
            client.udp_addr = None
            client.udp_transport = None
            client.udp_ring.clear()
        self.udp_port = 0

    def _handle_udp_datagram(self, data: bytes, addr, transport) -> None:
        if not data or len(data) < 8:
            return
        magic = data[:4]
        if magic == UDP_HELLO_MAGIC:
            if len(data) != UDP_CONTROL_HEADER.size:
                return
            _, token = UDP_CONTROL_HEADER.unpack_from(data, 0)
            client = self._udp_sessions.get(token)
            if client is None:
                return
            client.udp_token = token
            client.udp_addr = addr
            client.udp_transport = transport
            if not client.udp_ready:
                client.udp_ready = True
                client.udp_ring.clear()
                self._drop_client_queue(client)
                self._force_keyframe_for_client(client, clear_queue=True)
            try:
                transport.sendto(pack_ack(token), addr)
            except Exception:
                pass
            return
        if magic == UDP_NACK_MAGIC:
            parsed = parse_nack(data)
            if parsed is None:
                return
            token, seq, bitmap = parsed
            client = self._udp_sessions.get(token)
            if client is None or client.udp_addr is None or addr != client.udp_addr:
                return
            packets = client.udp_ring.get(seq)
            if not packets:
                return
            missing = parse_bitmap(bitmap, len(packets))
            client.udp_nacks += 1
            client.udp_fec = True
            selected = retransmit_packets(packets, missing)
            for packet in selected:
                try:
                    transport.sendto(packet, addr)
                except Exception:
                    break
            client.udp_retransmits += len(selected)
            return
        if magic == UDP_PING_MAGIC:
            parsed_ping = parse_ping(data, UDP_PING_MAGIC)
            if parsed_ping is None:
                return
            token, timestamp = parsed_ping
            client = self._udp_sessions.get(token)
            if client is None or client.udp_addr is None or addr != client.udp_addr:
                return
            try:
                transport.sendto(pack_pong(token, timestamp), addr)
            except Exception:
                pass
            return
        if magic == UDP_KEYFRAME_MAGIC:
            if len(data) != UDP_CONTROL_HEADER.size:
                return
            _, token = UDP_CONTROL_HEADER.unpack_from(data, 0)
            client = self._udp_sessions.get(token)
            if client is None or client.udp_addr is None or addr != client.udp_addr:
                return
            self._force_keyframe_for_client(client, clear_queue=False)
            return

    def _disable_udp(self, client: ClientSession) -> None:
        if client.udp_token is not None:
            self._udp_sessions.pop(client.udp_token, None)
        client.udp_ready = False
        client.udp_addr = None
        client.udp_transport = None
        client.udp_token = None
        client.udp_ring.clear()

    async def _stop_async(self) -> None:
        self._running = False
        self._stop_udp()
        if self._stats_task is not None:
            self._stats_task.cancel()
            self._stats_task = None
        if self._clipboard_task is not None:
            self._clipboard_task.cancel()
            self._clipboard_task = None
        if self._cursor_task is not None:
            self._cursor_task.cancel()
            self._cursor_task = None
        for server in list(self._servers):
            server.close()
            try:
                await asyncio.wait_for(server.wait_closed(), timeout=2.0)
            except Exception:
                pass
        self._servers.clear()
        self._server = None
        for client in list(self._clients.values()):
            await self._close_client(client, 1001, "host stopped")
        self._clients.clear()
        self._controller_id = None
        self._abort_all_file_transfers()
        self._file_batches.clear()
        self._publish_clients()
        self._capture_worker.stop()
        self._gamepad.release_all()
        if self._audio_worker is not None:
            self._audio_worker.stop()
            self._audio_worker = None
        if self._mic_player is not None:
            self._mic_player.close()
            self._mic_player = None
        if self._recorder is not None:
            self.stop_recording()
        self._prevent_sleep.set_active(False)
        self._wallpaper.set_hidden(False)
        self._host_mute.set_muted(False)
        if self._physical_lock.locked:
            self._physical_lock.set_locked(False)
        if self._discovery is not None:
            self._discovery.stop()
        self._stop_web_client()
        self._injector.release_all()
        try:
            await asyncio.to_thread(self._maybe_disable_virtual_display)
        except Exception:
            pass
        try:
            await asyncio.to_thread(self._maybe_disable_virtual_display)
        except Exception:
            pass

    async def _shutdown_async(self) -> None:
        self._stop_udp()
        for server in list(self._servers):
            server.close()
            try:
                await asyncio.wait_for(server.wait_closed(), timeout=1.0)
            except Exception:
                pass
        self._servers.clear()
        self._server = None
        for client in list(self._clients.values()):
            if client.sender_task is not None:
                client.sender_task.cancel()
        self._clients.clear()
        self._abort_all_file_transfers()
        self._file_batches.clear()
        self._capture_worker.stop()
        if self._audio_worker is not None:
            self._audio_worker.stop()
            self._audio_worker = None
        if self._mic_player is not None:
            self._mic_player.close()
            self._mic_player = None
        if self._recorder is not None:
            self.stop_recording()
        if self._discovery is not None:
            self._discovery.stop()
        self._stop_web_client()

    def _schedule(self, coro) -> None:
        loop = self._loop
        if loop and loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(coro, loop)
                return
            except RuntimeError:
                pass
        coro.close()

    # --------------------------------------------------------------- discovery
    def _discovery_info(self) -> dict:
        _, _, vw, vh = get_virtual_screen_rect()
        return {
            "name": self.host_name,
            "port": self.port,
            "screen_w": vw,
            "screen_h": vh,
            "allow_control": self.allow_control,
            "tls": self._tls,
            "fingerprint": self._cert_fingerprint,
            "mac": get_mac_address(),
            "version": VERSION,
            "monitors": len(self._monitors),
            "auth_required": bool(self.password or self.totp_secret),
            "approval_required": self.require_approval,
            "web_port": self._web_port,
            "web_client": self.web_client_running,
        }

    # ------------------------------------------------------------- connections
    async def _handle_connection(self, websocket) -> None:
        enable_tcp_nodelay(websocket)
        try:
            remote_ip = websocket.remote_address[0]
        except Exception:
            remote_ip = "?"
        nonce = secrets.token_hex(16)
        try:
            await websocket.send(json.dumps({
                "type": "challenge",
                "app": APP_NAME,
                "version": VERSION,
                "nonce": nonce,
                "auth_required": bool(self.password or self.totp_secret),
                "totp_required": bool(self.totp_secret),
                "approval_required": self.require_approval,
                "tls": self._tls,
                "fingerprint": self._cert_fingerprint,
            }))
            raw = await asyncio.wait_for(websocket.recv(), timeout=AUTH_TIMEOUT)
        except Exception:
            return
        if not isinstance(raw, str):
            await self._reject(websocket, "bad_request", "无效的连接请求", 4000)
            return
        try:
            message = json.loads(raw)
        except ValueError:
            await self._reject(websocket, "bad_request", "无效的连接请求", 4000)
            return
        if not isinstance(message, dict) or message.get("type") != "auth":
            await self._reject(websocket, "bad_request", "无效的连接请求", 4000)
            return
        if message.get("role") != "controller":
            await self._reject(websocket, "bad_role", "仅支持控制端连接", 4003)
            return
        if not verify_password(self.password, nonce, message):
            self._audit.write("auth_failed", ip=remote_ip, reason="bad_password")
            await self._reject(websocket, "bad_password", "访问密码错误", 4001)
            return
        if not verify_totp(self.totp_secret, message.get("totp")):
            self._audit.write("auth_failed", ip=remote_ip, reason="bad_totp")
            await self._reject(websocket, "bad_totp", "两步验证码错误", 4001)
            return

        requested_mode = normalize_mode(message.get("mode"))
        conflict_choice = bool(message.get("conflict_choice", False))
        client_name = _sanitize_name(message.get("name"))
        requested_fps = normalize_fps(message.get("fps"), DEFAULT_FPS)
        requested_codec = normalize_codec(message.get("codec"), "jpeg")
        if requested_codec != "jpeg" and (not self._video_available or not hasattr(self._capturer, "capture_raw")):
            requested_codec = "jpeg"
        if requested_codec not in CODECS:
            requested_codec = "jpeg"
        client_id = self._next_client_id
        self._next_client_id += 1
        if self.require_approval:
            event = asyncio.Event()
            self._approval_events[client_id] = event
            self._approval_results.pop(client_id, None)
            try:
                await websocket.send(json.dumps({"type": "approval_pending", "message": "等待被控端批准连接"}, ensure_ascii=False))
            except Exception:
                pass
            if self.on_approval_request is not None:
                try:
                    self.on_approval_request({"client_id": client_id, "name": client_name, "ip": remote_ip, "mode": requested_mode})
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(event.wait(), timeout=APPROVAL_TIMEOUT)
                except asyncio.TimeoutError:
                    self._approval_results[client_id] = False
            else:
                self._approval_results[client_id] = True
            approved = bool(self._approval_results.pop(client_id, False))
            self._approval_events.pop(client_id, None)
            if not approved:
                self._audit.write("approval_denied", ip=remote_ip, name=client_name)
                await self._reject(websocket, "approval_denied", "被控端拒绝了连接", 4004)
                return
        reason = ""
        if requested_mode == "control":
            if not self.allow_control:
                mode = "view"
                reason = "被控端已关闭控制权限"
            elif self._controller_id is not None and not self.allow_multi_control:
                current = self._clients.get(self._controller_id)
                if conflict_choice and current is not None:
                    try:
                        await websocket.send(json.dumps({
                            "type": "control_conflict",
                            "current_controller": current.name,
                            "options": ["view", "takeover"],
                        }, ensure_ascii=False))
                        raw_choice = await asyncio.wait_for(websocket.recv(), timeout=30.0)
                        chosen = json.loads(raw_choice) if isinstance(raw_choice, str) else {}
                    except Exception:
                        chosen = {}
                    decision = ""
                    if isinstance(chosen, dict) and chosen.get("type") == "conflict_choice":
                        decision = str(chosen.get("choice") or "")
                    if decision == "takeover":
                        await self._notify_and_kick(self._controller_id, client_name)
                        mode = "control"
                        self._controller_id = None
                    else:
                        mode = "view"
                        reason = "你在冲突选择中选择了观看模式" if decision == "view" else "已有其他控制端正在操作"
                else:
                    mode = "view"
                    reason = "已有其他控制端正在操作"
            else:
                mode = "control"
                if self._controller_id is None:
                    self._controller_id = client_id
        else:
            mode = "view"

        if preference_enabled(self._config.get("virtual_display", "auto")):
            try:
                await asyncio.to_thread(self._maybe_enable_virtual_display)
            except Exception:
                pass
        requested_monitor = message.get("monitor", 0)
        try:
            requested_monitor = int(requested_monitor)
        except (TypeError, ValueError):
            requested_monitor = 0
        virtual_monitor = self._virtual_monitor_index()
        if virtual_monitor is not None and preference_enabled(self._config.get("virtual_display", "auto")):
            requested_monitor = virtual_monitor
        if requested_monitor < 0 or requested_monitor >= len(self._monitors):
            requested_monitor = 0
        client = ClientSession(
            id=client_id,
            websocket=websocket,
            name=client_name,
            ip=remote_ip,
            requested_mode=requested_mode,
            client_version=str(message.get("version") or ""),
            mode=mode,
            reason=reason,
            fps=requested_fps,
            effective_fps=requested_fps,
            codec=requested_codec,
            monitor=requested_monitor,
            quality=normalize_quality(message.get("quality"), "high"),
            resolution=normalize_resolution(message.get("resolution"), "native"),
            color_mode=normalize_color_mode(message.get("color_mode"), "420"),
            hardware=bool(message.get("hardware", True)),
            bitrate_kbps=max(0, int(message.get("bitrate_kbps") or 0)),
            custom_crf=max(12, min(40, int(message.get("custom_crf") or 20))),
            audio=bool(message.get("audio", False)) and self._has_permission("audio"),
            mic=bool(message.get("mic", False)) and self._has_permission("mic") and mode == "control",
            needs_keyframe=False,
        )
        self._clients[client_id] = client
        if requested_codec != "jpeg":
            self._force_keyframe_for_client(client, clear_queue=False)
        if mode == "control" and self._controller_id is None:
            self._controller_id = client_id
        if mode == "control" and self._config.get("physical_input_lock", False):
            self._physical_lock.set_locked(True)
        self._publish_clients()
        self._apply_capture_settings()
        self._audit.write("connect", client_id=client_id, name=client_name, ip=remote_ip, mode=mode, codec=requested_codec)

        vx, vy, vw, vh = get_monitor_rect(client.monitor)
        max_width = getattr(self._capturer, "target_width", None) or getattr(self._capturer, "max_width", None)
        scale = min(1.0, max_width / float(vw or 1)) if max_width else 1.0
        frame_w = max(1, round(vw * scale))
        frame_h = max(1, round(vh * scale))
        cx, cy = get_cursor_pos()
        cursor_visible, cursor_x, cursor_y, cursor_clipped = get_cursor_state()
        cursor_relative = not cursor_visible
        display_is_virtual = bool(
            0 <= client.monitor < len(self._monitors) and self._monitors[client.monitor].get("virtual")
        )
        hello = {
            "type": "hello_ok",
            "client_id": client_id,
            "host_name": self.host_name,
            "mode": mode,
            "requested_mode": requested_mode,
            "mode_reason": reason,
            "screen_w": vw,
            "screen_h": vh,
            "frame_w": frame_w,
            "frame_h": frame_h,
            "fps": client.fps,
            "codec": client.codec,
            "encoder_name": self._active_encoder_name(client.codec),
            "target_fps": self.target_fps,
            "quality": self.quality,
            "quality_preset": client.quality,
            "resolution": client.resolution,
            "color_mode": client.color_mode,
            "hardware": client.hardware,
            "bitrate_kbps": client.bitrate_kbps,
            "custom_crf": client.custom_crf,
            "allow_control": self.allow_control,
            "allow_multi_control": self.allow_multi_control,
            "permissions": self.permissions,
            "monitors": self.monitors,
            "monitor": client.monitor,
            "virtual_display": self._virtual_display.status(),
            "virtual_display_available": bool(self._virtual_display.status().get("available")),
            "virtual_display_enabled": preference_enabled(self._config.get("virtual_display", "auto")),
            "virtual_display_active": display_is_virtual,
            "display_mode": "virtual" if display_is_virtual else "physical",
            "capture_backend": getattr(self._capturer, "backend", "unknown"),
            "capture_ms": round(float(getattr(self._capturer, "capture_ms", 0.0) or 0.0), 2),
            "audio_available": AUDIO_AVAILABLE,
            "audio": client.audio,
            "mic": client.mic,
            "tls": self._tls,
            "fingerprint": self._cert_fingerprint,
            "mac": get_mac_address(),
            "web_port": self._web_port,
            "web_client": self.web_client_running,
            "udp_available": bool(self._udp_transports),
            "udp_port": self.udp_port,
            "recording": self.recording,
            "version": VERSION,
            "cursor_x": round(clamp01((cx - vx) / float(vw or 1)), 5),
            "cursor_y": round(clamp01((cy - vy) / float(vh or 1)), 5),
            "cursor_visible": cursor_visible,
            "cursor_relative": cursor_relative,
            "game_mode": client.game_mode,
            "gamepad_available": self._gamepad.available,
            "gamepad_backend": self._gamepad.backend,
            "clients": len(self._clients),
        }
        try:
            await self._send_json(client, hello)
            try:
                clipboard = (await asyncio.to_thread(get_clipboard_text))[:MAX_CLIPBOARD_LENGTH]
            except Exception:
                clipboard = self._last_clipboard
            self._last_clipboard = clipboard
            if clipboard:
                await self._send_json(client, {"type": "clipboard", "text": clipboard})
        except Exception:
            await self._remove_client(client)
            return
        client.sender_task = asyncio.create_task(self._sender_loop(client))

        try:
            async for raw in websocket:
                if isinstance(raw, str):
                    await self._handle_message(client, raw)
                else:
                    await self._handle_binary(client, raw)
        except ConnectionClosed:
            pass
        except Exception:
            pass
        finally:
            await self._remove_client(client)

    async def _reject(self, websocket, code: str, message: str, close_code: int) -> None:
        try:
            await websocket.send(json.dumps({"type": "error", "code": code, "message": message}, ensure_ascii=False))
        except Exception:
            pass
        try:
            await asyncio.wait_for(websocket.close(code=close_code, reason=code), timeout=1.0)
        except Exception:
            pass

    async def _send_json(self, client: ClientSession, payload: dict) -> None:
        async with client.send_lock:
            await client.websocket.send(json.dumps(payload, ensure_ascii=False))

    async def _sender_loop(self, client: ClientSession) -> None:
        try:
            while True:
                await client.frame_event.wait()
                client.frame_event.clear()
                if client.codec != "jpeg":
                    queue = client.frame_queue
                    if queue is None:
                        continue
                    try:
                        frame = queue.get_nowait()
                    except asyncio.QueueEmpty:
                        continue
                    started = time.monotonic()
                    async with client.video_lock:
                        await client.websocket.send(frame)
                    elapsed = time.monotonic() - started
                    client.bytes_sent += len(frame)
                    if elapsed > max(0.05, 2.0 / max(1, self.target_fps)):
                        self._note_congestion()
                    else:
                        self._note_healthy()
                    continue
                frame = client.latest_frame
                if frame is None:
                    continue
                # Only the latest frame is kept per client. If the network is
                # slower than the capture rate, intermediate frames are skipped
                # and the host lowers JPEG quality (bitrate) to keep motion
                # smooth; resolution stays unchanged.
                started = time.monotonic()
                async with client.video_lock:
                    await client.websocket.send(frame)
                elapsed = time.monotonic() - started
                client.bytes_sent += len(frame)
                dropped = client.frames_dropped
                client.frames_dropped = 0
                if dropped > 0 or elapsed > max(0.05, 2.0 / max(1, self.target_fps)):
                    self._note_congestion()
                else:
                    self._note_healthy()
        except asyncio.CancelledError:
            raise
        except (ConnectionClosed, Exception):
            return

    async def _remove_client(self, client: ClientSession) -> None:
        if self._clients.pop(client.id, None) is None:
            return
        self._disable_udp(client)
        if client.sender_task is not None:
            client.sender_task.cancel()
            client.sender_task = None
        if self._controller_id == client.id:
            self._controller_id = None
            try:
                self._input_worker.clear_pending()
            except Exception:
                pass
            self._injector.release_all()
            self._gamepad.release_all()
        self._abort_client_transfers(client.id)
        try:
            await asyncio.wait_for(client.websocket.close(), timeout=0.5)
        except Exception:
            pass
        self._publish_clients()
        self._apply_capture_settings()
        self._sync_audio()
        if self._physical_lock.locked and self._active_controller() is None:
            self._physical_lock.set_locked(False)
        if not self._clients:
            self._capture_worker.set_active(False)
            with self._h264_lock:
                self._encoders.clear()
                self._h264_encoder = None
            self._adjust_quality(100, 0.0)
            try:
                await asyncio.to_thread(self._maybe_disable_virtual_display)
            except Exception:
                pass
            if self._config.get("auto_lock", False):
                PowerController.lock()
                self._audit.write("auto_lock")

    async def _close_client(self, client: ClientSession, code: int, reason: str) -> None:
        if client.sender_task is not None:
            client.sender_task.cancel()
            client.sender_task = None
        try:
            await asyncio.wait_for(client.websocket.close(code=code, reason=reason), timeout=0.8)
        except Exception:
            pass

    async def _kick_client(self, client_id: int) -> None:
        client = self._clients.get(client_id)
        if client is None:
            return
        await self._close_client(client, 4002, "disconnected by host")
        await self._remove_client(client)

    async def _notify_and_kick(self, client_id: int, new_name: str) -> None:
        old = self._clients.get(client_id)
        if old is None:
            return
        message = f"已被控制端 {new_name} 接管，连接断开"
        try:
            await self._send_json(old, {"type": "taken_over", "by": new_name, "message": message})
            await self._safe_toast(old, message)
        except Exception:
            pass
        await self._kick_client(client_id)

    def disconnect_client(self, client_id: int) -> None:
        self._schedule(self._kick_client(client_id))

    def disconnect_all(self) -> None:
        self._schedule(self._kick_all())

    async def _kick_all(self) -> None:
        for client_id in list(self._clients.keys()):
            await self._kick_client(client_id)

    async def _enforce_view_only(self) -> None:
        changed = False
        for client in list(self._clients.values()):
            if client.mode == "control":
                client.mode = "view"
                client.reason = "被控端已关闭控制权限"
                changed = True
                if self._controller_id == client.id:
                    self._controller_id = None
                self._injector.release_all()
                self._abort_client_transfers(client.id)
                try:
                    await self._send_json(client, {"type": "mode_changed", "mode": "view", "reason": client.reason})
                except Exception:
                    pass
        if changed:
            self._publish_clients()

    # ------------------------------------------------------------------ frames
    def _encode_raw_frame(self, frame, width: int, height: int, seq: int):
        clients = list(self._clients.values())
        settings = self._active_video_settings()
        wanted = {
            client.codec for client in clients
            if client.codec != "jpeg"
        }
        want_jpeg = any(client.codec == "jpeg" for client in clients)
        outputs = []
        if self._recorder is not None:
            try:
                self._recorder.add_frame(frame)
            except Exception:
                pass
        low_latency = any(client.game_mode for client in clients)
        effective_bitrate = settings["bitrate_kbps"] or quality_bitrate_kbps(settings["quality"])
        limit = int(settings.get("bandwidth_limit_kbps") or 0)
        if limit > 0:
            effective_bitrate = min(effective_bitrate, limit) if effective_bitrate else limit
        fallback_color_codecs = set()
        for codec in list(wanted):
            try:
                effective_color = "420" if codec == "av1" else settings["color_mode"]
                with self._h264_lock:
                    encoder = self._encoders.get(codec)
                    desired_crf = quality_crf(settings["quality"], settings.get("custom_crf", 20))
                    if (
                        encoder is None
                        or encoder.width != width
                        or encoder.height != height
                        or encoder.color_mode != effective_color
                        or encoder.hardware != settings["hardware"]
                        or getattr(encoder, "desired_bitrate_kbps", encoder.bitrate_kbps) != effective_bitrate
                        or encoder.crf != desired_crf
                        or encoder.low_latency != low_latency
                    ):
                        encoder = VideoEncoder(
                            width,
                            height,
                            fps=self.target_fps,
                            crf=desired_crf,
                            codec=codec,
                            hardware=settings["hardware"],
                            bitrate_kbps=effective_bitrate,
                            color_mode=effective_color,
                            low_latency=low_latency,
                        )
                        self._encoders[codec] = encoder
                        self._encoder_rebuilds += 1
                        if codec == "h264":
                            self._h264_encoder = encoder
                        if any(c.needs_keyframe for c in clients if c.codec == codec):
                            encoder.force_keyframe()
                    if getattr(encoder, "color_fallback", False) and effective_color == "444":
                        fallback_color_codecs.add(codec)
                    payload, keyframe = encoder.encode(frame)
                if payload:
                    outputs.append((codec, payload, width, height, seq, keyframe))
            except Exception:
                self._encoders.pop(codec, None)
                for client in clients:
                    if client.codec == codec:
                        client.codec = "jpeg"
                        self._clear_keyframe_wait(client)
                want_jpeg = True
        if fallback_color_codecs:
            self._notify_color_fallback(fallback_color_codecs)
        if want_jpeg:
            try:
                jpeg = encode_jpeg_rgb(frame, quality=quality_jpeg(settings["quality"], self.quality), subsampling=2)
                outputs.append(("jpeg", jpeg, width, height, seq, False))
            except Exception:
                pass
        return outputs

    def _notify_color_fallback(self, codecs) -> None:
        for client in list(self._clients.values()):
            if client.codec in codecs and client.color_mode == "444":
                client.color_mode = "420"
                self._schedule(self._send_color_fallback(client))
        try:
            self._publish_clients()
        except Exception:
            pass

    async def _send_color_fallback(self, client: ClientSession) -> None:
        try:
            await self._send_json(client, {
                "type": "video_changed",
                "codec": client.codec,
                "quality": client.quality,
                "resolution": client.resolution,
                "color_mode": "420",
                "hardware": client.hardware,
                "bitrate_kbps": client.bitrate_kbps,
                "custom_crf": client.custom_crf,
                "color_fallback": True,
            })
            await self._safe_toast(client, "当前显卡或编码器不支持 4:4:4，已自动回退 4:2:0")
        except Exception:
            pass

    def _on_input_ack(self, token, ok: bool, queue_ms: float, apply_ms: float) -> None:
        try:
            client_id, t = token
        except Exception:
            return
        client = self._clients.get(client_id)
        if client is None:
            return
        payload = {
            "type": "input_ack",
            "t": t,
            "ok": bool(ok),
            "queue_ms": round(float(queue_ms), 2),
            "apply_ms": round(float(apply_ms), 2),
        }
        self._schedule(self._send_input_ack(client, payload))

    async def _send_input_ack(self, client: ClientSession, payload: dict) -> None:
        try:
            await self._send_json(client, payload)
        except Exception:
            pass

    def _on_capture_frame(self, *args) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        if len(args) == 4:
            jpeg, width, height, seq = args
            codec = "jpeg"
            payload = jpeg
            keyframe = False
        else:
            codec, payload, width, height, seq, keyframe = args
        frame = pack_video_frame(codec, seq, width, height, payload)
        try:
            loop.call_soon_threadsafe(self._distribute_frame, codec, frame, bool(keyframe), seq)
        except RuntimeError:
            pass

    def _send_udp_frame(self, client: ClientSession, seq: int, frame: bytes, keyframe: bool) -> bool:
        token = client.udp_token
        transport = client.udp_transport
        addr = client.udp_addr
        if not token or transport is None or addr is None:
            return False
        try:
            packets = fragment_frame(token, seq, frame, keyframe=keyframe, mtu=UDP_MTU, fec=client.udp_fec)
            if not packets:
                return False
            client.udp_ring.add(seq, packets)
            for packet in packets:
                transport.sendto(packet, addr)
            client.udp_frames_sent += 1
            client.bytes_sent += len(frame)
            return True
        except Exception:
            self._disable_udp(client)
            self._drop_client_queue(client)
            self._force_keyframe_for_client(client, clear_queue=True)
            return False

    def _distribute_frame(self, codec: str, frame: bytes, keyframe: bool, seq: Optional[int] = None) -> None:
        for client in list(self._clients.values()):
            if client.codec != codec:
                continue
            if seq is None:
                seq = int.from_bytes(frame[4:8], "big") if len(frame) >= 8 else 0
            if codec != "jpeg":
                if client.needs_keyframe and not keyframe:
                    now = time.monotonic()
                    if client.keyframe_wait_deadline and now >= client.keyframe_wait_deadline:
                        self._recover_keyframe_wait(client, now)
                        if client.needs_keyframe:
                            continue
                    else:
                        continue
                if keyframe:
                    self._clear_keyframe_wait(client)
                if client.udp_ready:
                    self._send_udp_frame(client, seq, frame, keyframe)
                    continue
                queue = client.frame_queue
                if queue is None:
                    queue = asyncio.Queue(maxsize=1)
                    client.frame_queue = queue
                if queue.full():
                    client.frames_dropped += 1
                    client.dropped_total += 1
                    client.rx_dropped += 1
                    self._drop_client_queue(client)
                    # The sender is behind: drop the stale queued frame and ask
                    # for an IDR immediately instead of waiting for GOP expiry.
                    if not client.needs_keyframe:
                        self._force_keyframe_for_client(client, clear_queue=False)
                    continue
                queue.put_nowait(frame)
                client.frame_event.set()
                continue
            if client.udp_ready:
                self._send_udp_frame(client, seq, frame, keyframe)
                continue
            if client.frame_event.is_set():
                client.frames_dropped += 1
                client.dropped_total += 1
            client.latest_frame = frame
            client.frame_event.set()

    async def _cursor_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(0.1)
                clients = list(self._clients.values())
                if not clients:
                    continue
                try:
                    visible, cx, cy, clipped = await asyncio.to_thread(get_cursor_state)
                except Exception:
                    continue
                controller = self._active_controller()
                monitor = controller.monitor if controller is not None else 0
                try:
                    vx, vy, vw, vh = get_monitor_rect(monitor)
                except Exception:
                    vx, vy, vw, vh = get_virtual_screen_rect()
                payload = {
                    "type": "cursor_state",
                    "visible": bool(visible),
                    "relative": bool(not visible),
                    "x": round(clamp01((cx - vx) / float(vw or 1)), 5),
                    "y": round(clamp01((cy - vy) / float(vh or 1)), 5),
                }
                for client in clients:
                    try:
                        await self._send_json(client, payload)
                    except Exception:
                        pass
        except asyncio.CancelledError:
            raise

    async def _stats_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(1.0)
                now = time.monotonic()
                elapsed = max(0.001, now - self._last_stats_time)
                self._last_stats_time = now
                clients = list(self._clients.values())
                if clients:
                    self._capture_worker.ensure_running()
                    self._watchdog_keyframes(now)
                total_bytes = sum(client.bytes_sent for client in clients)
                for client in clients:
                    client.bytes_sent = 0
                total_dropped = sum(client.dropped_total for client in clients)
                dropped = max(0, total_dropped - self._last_dropped_total)
                self._last_dropped_total = total_dropped
                kbps = round(total_bytes / elapsed / 1024.0, 1)
                capture_fps = round(self._capture_worker.fps, 1)
                encoded_fps = round(self._capture_worker.encoded_fps, 1)
                fps = encoded_fps
                target_fps = self.target_fps
                quality = self.quality
                capture_backend = getattr(self._capturer, "backend", "unknown")
                capture_ms = round(float(getattr(self._capturer, "capture_ms", 0.0) or 0.0), 2)
                stats = {
                    "type": "stats",
                    "version": VERSION,
                    "fps": fps,
                    "capture_fps": capture_fps,
                    "encoded_fps": encoded_fps,
                    "capture_backend": capture_backend,
                    "capture_ms": capture_ms,
                    "encode_ms": round(self._capture_worker.encode_ms, 2),
                    "raw_dropped": self._capture_worker.raw_dropped,
                    "target_fps": target_fps,
                    "quality": quality,
                    "kbps": kbps,
                    "dropped": dropped,
                    "clients": len(clients),
                    "audio": self._audio_worker is not None,
                    "recording": self.recording,
                    "monitor": self._active_controller().monitor if self._active_controller() else 0,
                    "encoder_name": self._active_encoder_name(self._active_controller().codec if self._active_controller() else "h264"),
                    "encoder_rebuilds": self._encoder_rebuilds,
                    "keyframe_requests": self._keyframe_requests,
                }
                input_stats = self._input_worker.stats()
                stats["input_queue_ms"] = input_stats.get("queue_p95_ms", 0.0)
                stats["input_apply_ms"] = input_stats.get("apply_p95_ms", 0.0)
                stats["input_coalesced"] = input_stats.get("coalesced", 0)
                stats["input_priority"] = bool(input_stats.get("priority", False))
                for client in clients:
                    try:
                        client_stats = dict(stats)
                        client_stats["effective_fps"] = client.effective_fps
                        client_stats["client_fps"] = client.fps
                        client_stats["needs_keyframe"] = client.needs_keyframe
                        client_stats["keyframe_fallbacks"] = client.keyframe_fallbacks
                        client_stats["queue_dropped"] = client.frames_dropped
                        client_stats["rx_fps"] = client.rx_fps
                        client_stats["rx_decode_ms"] = client.rx_decode_ms
                        client_stats["rx_dropped"] = client.rx_dropped
                        client_stats["transport"] = "udp" if client.udp_ready else "tcp"
                        client_stats["udp_frames"] = client.udp_frames_sent
                        client_stats["udp_nacks"] = client.udp_nacks
                        client_stats["udp_retransmits"] = client.udp_retransmits
                        client_stats["udp_loss_rate"] = round(client.udp_loss_rate, 4)
                        client_stats["udp_rtt_ms"] = round(client.udp_rtt_ms, 2)
                        client_stats["udp_jitter_ms"] = round(client.udp_jitter_ms, 2)
                        await self._send_json(client, client_stats)
                    except Exception:
                        pass
                if str(os.environ.get("LANDESK_DIAG_LOG", "")).strip().lower() in ("1", "true", "yes", "on"):
                    try:
                        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
                        log_path = Path(base) / "LanDesk" / "logs" / "host_diag.log"
                        log_path.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
                                os.replace(log_path, log_path.with_name("host_diag.prev.log"))
                        except OSError:
                            pass
                        client_parts = []
                        for client in clients:
                            client_parts.append(
                                f"{client.id}:{client.codec}:v={client.client_version or '?'}:eff={client.effective_fps}/{client.fps}:"
                                f"q={client.frame_queue.qsize() if client.frame_queue else 0}:drop={client.frames_dropped}:"
                                f"kf={int(client.needs_keyframe)}:rxfps={client.rx_fps:.0f}:rxdec={client.rx_decode_ms:.1f}"
                            )
                        line = (
                            f"{time.strftime('%Y-%m-%d %H:%M:%S')} fps={encoded_fps:.1f} target={target_fps} "
                            f"capture={capture_backend} cap_ms={capture_ms:.2f} enc_ms={stats['encode_ms']:.2f} "
                            f"raw_drop={stats['raw_dropped']} rebuilds={self._encoder_rebuilds} kf_req={self._keyframe_requests} "
                            f"kbps={kbps:.1f} dropped={dropped} clients={';'.join(client_parts)}"
                        )
                        with log_path.open("a", encoding="utf-8") as fh:
                            fh.write(line + "\n")
                    except Exception:
                        pass
                controller = next((c for c in clients if c.id == self._controller_id), None)
                self._publish_status(
                    {
                        "fps": fps,
                        "target_fps": target_fps,
                        "quality": quality,
                        "clients": len(clients),
                        "controller": controller.name if controller else "",
                        "kbps": kbps,
                        "capture_backend": capture_backend,
                        "capture_ms": capture_ms,
                    }
                )
        except asyncio.CancelledError:
            raise

    # ------------------------------------------------------------------- input
    def _arm_keyframe_wait(self, client: ClientSession) -> None:
        if client.codec == "jpeg":
            self._clear_keyframe_wait(client)
            return
        now = time.monotonic()
        if not client.needs_keyframe or client.keyframe_wait_since <= 0.0:
            client.keyframe_wait_since = now
            client.keyframe_retries = 0
        client.needs_keyframe = True
        if client.keyframe_wait_deadline <= 0.0:
            client.keyframe_wait_deadline = now + KEYFRAME_TIMEOUT_S

    def _clear_keyframe_wait(self, client: ClientSession) -> None:
        client.needs_keyframe = False
        client.keyframe_wait_since = 0.0
        client.keyframe_wait_deadline = 0.0
        client.keyframe_retries = 0

    def _drop_client_queue(self, client: ClientSession) -> None:
        if client.frame_queue is not None:
            while not client.frame_queue.empty():
                try:
                    client.frame_queue.get_nowait()
                except asyncio.QueueEmpty:
                    break

    def _force_keyframe_for_client(self, client: ClientSession, clear_queue: bool = True) -> None:
        if client.codec == "jpeg":
            self._clear_keyframe_wait(client)
            return
        self._arm_keyframe_wait(client)
        if clear_queue:
            self._drop_client_queue(client)
        with self._h264_lock:
            encoder = self._encoders.get(client.codec)
            if encoder is not None:
                encoder.force_keyframe()
                self._keyframe_requests += 1

    def _force_keyframes_for_all(self) -> None:
        for item in list(self._clients.values()):
            if item.codec != "jpeg":
                self._force_keyframe_for_client(item)

    def _recover_keyframe_wait(self, client: ClientSession, now: Optional[float] = None) -> None:
        if client.codec == "jpeg":
            self._clear_keyframe_wait(client)
            return
        if client.keyframe_retries >= KEYFRAME_MAX_RETRIES:
            client.keyframe_fallbacks += 1
            self._clear_keyframe_wait(client)
            return
        client.keyframe_retries += 1
        now = time.monotonic() if now is None else now
        if client.keyframe_retries == 1:
            self._force_keyframe_for_client(client, clear_queue=True)
        else:
            with self._h264_lock:
                self._encoders.pop(client.codec, None)
                self._encoder_rebuilds += 1
            self._drop_client_queue(client)
        client.keyframe_wait_deadline = now + KEYFRAME_TIMEOUT_S

    def _watchdog_keyframes(self, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        for client in list(self._clients.values()):
            if client.codec == "jpeg":
                continue
            if client.needs_keyframe and client.keyframe_wait_deadline and now >= client.keyframe_wait_deadline:
                self._recover_keyframe_wait(client, now)

    def _handle_rx_report(self, client: ClientSession, message: dict) -> None:
        try:
            fps = float(message.get("rx_fps") or 0.0)
            decode_ms = float(message.get("decode_ms") or 0.0)
            dropped = int(message.get("dropped") or 0)
            loss_rate = float(message.get("loss_rate") or 0.0)
            rtt_ms = float(message.get("rtt_ms") or 0.0)
            jitter_ms = float(message.get("jitter_ms") or 0.0)
            reorder = int(message.get("reorder") or 0)
        except (TypeError, ValueError):
            return
        client.rx_fps = fps
        client.rx_decode_ms = decode_ms
        client.rx_dropped += max(0, dropped)
        client.udp_loss_rate = max(0.0, loss_rate)
        client.udp_rtt_ms = max(0.0, rtt_ms)
        client.udp_jitter_ms = max(0.0, jitter_ms)
        client.udp_reorder += max(0, reorder)
        now = time.monotonic()
        client.rx_last_report = now
        target = max(1, client.fps)
        adaptive = bool(self._config.get("adaptive_bitrate", True))
        need_keyframe = bool(message.get("need_keyframe"))
        if need_keyframe and client.codec != "jpeg":
            self._force_keyframe_for_client(client)
            client.rx_bad_reports = 0
            client.rx_good_reports = 0
            return
        if now - client.connected_at < 1.2:
            return
        bad = (
            dropped > 1
            or fps < target * 0.75
            or decode_ms > max(45.0, 0.8 * (1000.0 / target))
            or loss_rate > 0.025
            or rtt_ms > 120.0
        )
        if bad and not adaptive:
            return
        if bad:
            client.rx_bad_reports += 1
            client.rx_good_reports = 0
            if client.rx_bad_reports >= 2:
                lower = [item for item in FPS_OPTIONS if item < client.effective_fps]
                if lower:
                    client.effective_fps = max(30, max(lower))
                    self._apply_capture_fps()
                client.rx_bad_reports = 0
                with self._h264_lock:
                    encoder = self._encoders.get(client.codec)
                    if encoder is not None:
                        current = max(500, encoder.bitrate_kbps or quality_bitrate_kbps(client.quality))
                        encoder.set_bitrate(max(400, int(current * 0.8)))
                        self._keyframe_requests += 1
                        client.bitrate_recovery_at = now
        else:
            client.rx_good_reports += 1
            client.rx_bad_reports = 0
            if client.rx_good_reports >= 3:
                if client.effective_fps < client.fps:
                    higher = [item for item in FPS_OPTIONS if item > client.effective_fps and item <= client.fps]
                    if higher:
                        client.effective_fps = min(higher)
                        self._apply_capture_fps()
                client.rx_good_reports = 0
                if now - client.bitrate_recovery_at >= 3.0:
                    desired = client.bitrate_kbps or quality_bitrate_kbps(client.quality)
                    if desired:
                        with self._h264_lock:
                            encoder = self._encoders.get(client.codec)
                            if encoder is not None and encoder.bitrate_kbps < desired:
                                current = max(400, encoder.bitrate_kbps or desired // 5)
                                encoder.set_bitrate(min(desired, int(current * 1.2)))
                                self._keyframe_requests += 1
                                client.bitrate_recovery_at = now

    def _is_controller(self, client: ClientSession) -> bool:
        if client.mode != "control" or not self.allow_control:
            return False
        if self.allow_multi_control:
            return True
        return self._controller_id == client.id

    async def _handle_message(self, client: ClientSession, raw: str) -> None:
        try:
            message = json.loads(raw)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "rx_report":
            self._handle_rx_report(client, message)
            return
        if kind == "udp_open":
            if not self._udp_transports or self.udp_port <= 0:
                try:
                    await self._send_json(client, {"type": "udp_unavailable"})
                except Exception:
                    pass
                return
            if client.udp_token is None:
                client.udp_token = secrets.token_bytes(UDP_TOKEN_SIZE)
                self._udp_sessions[client.udp_token] = client
            try:
                await self._send_json(
                    client,
                    {
                        "type": "udp_ready",
                        "port": self.udp_port,
                        "token": client.udp_token.hex(),
                        "mtu": UDP_MTU,
                    },
                )
            except Exception:
                pass
            return
        if kind == "udp_fallback":
            self._disable_udp(client)
            self._drop_client_queue(client)
            if client.codec != "jpeg":
                self._force_keyframe_for_client(client, clear_queue=True)
            return
        if kind == "set_fps":
            fps = normalize_fps(message.get("fps"), 0)
            client.effective_fps = fps if fps in FPS_OPTIONS else client.effective_fps
            if fps in FPS_OPTIONS:
                client.fps = fps
                self._apply_capture_settings()
                self._publish_clients()
                try:
                    await self._send_json(
                        client,
                        {"type": "fps_changed", "fps": fps, "target_fps": self.target_fps},
                    )
                except Exception:
                    pass
            return
        if kind == "set_codec":
            requested = normalize_codec(message.get("codec"), "h264")
            if requested != "jpeg" and not self._video_available:
                requested = "jpeg"
            client.codec = requested
            if requested != "jpeg":
                self._force_keyframe_for_client(client)
            else:
                self._clear_keyframe_wait(client)
                self._drop_client_queue(client)
            self._publish_clients()
            try:
                await self._send_json(client, {"type": "codec_changed", "codec": requested})
            except Exception:
                pass
            return
        if kind == "set_video":
            old_resolution = client.resolution
            if "codec" in message:
                requested = normalize_codec(message.get("codec"), client.codec)
                if requested != "jpeg" and not self._video_available:
                    requested = "jpeg"
                client.codec = requested
                if requested != "jpeg":
                    self._force_keyframe_for_client(client)
                else:
                    self._clear_keyframe_wait(client)
                    self._drop_client_queue(client)
                client.latest_frame = None
            if "quality" in message:
                client.quality = normalize_quality(message.get("quality"), client.quality)
                if client.quality != "custom" and "bitrate_kbps" not in message:
                    client.bitrate_kbps = 0
            if "resolution" in message:
                client.resolution = normalize_resolution(message.get("resolution"), client.resolution)
            if "color_mode" in message:
                client.color_mode = normalize_color_mode(message.get("color_mode"), client.color_mode)
            if "hardware" in message:
                client.hardware = bool(message.get("hardware"))
            if "bitrate_kbps" in message:
                try:
                    client.bitrate_kbps = max(0, int(message.get("bitrate_kbps") or 0))
                except (TypeError, ValueError):
                    pass
            if "custom_crf" in message:
                try:
                    client.custom_crf = max(12, min(40, int(message.get("custom_crf") or 20)))
                except (TypeError, ValueError):
                    pass
            self._apply_capture_settings()
            self._force_keyframes_for_all()
            self._publish_clients()
            try:
                await self._send_json(client, {
                    "type": "video_changed",
                    "codec": client.codec,
                    "quality": client.quality,
                    "resolution": client.resolution,
                    "color_mode": client.color_mode,
                    "hardware": client.hardware,
                    "bitrate_kbps": client.bitrate_kbps,
                    "custom_crf": client.custom_crf,
                })
            except Exception:
                pass
            return
        if kind == "display_size":
            try:
                view_w = max(0, int(message.get("width") or 0))
                view_h = max(0, int(message.get("height") or 0))
            except (TypeError, ValueError):
                view_w = view_h = 0
            client.view_width = view_w
            client.view_height = view_h
            client.view_fullscreen = bool(message.get("fullscreen", False))
            self._apply_capture_settings()
            return
        if kind == "set_monitor":
            try:
                monitor = int(message.get("monitor", 0))
            except (TypeError, ValueError):
                monitor = 0
            if 0 <= monitor < len(self._monitors):
                client.monitor = monitor
                self._apply_capture_settings()
                self._force_keyframes_for_all()
                self._publish_clients()
                virtual = bool(self._monitors[monitor].get("virtual"))
                try:
                    await self._send_json(client, {
                        "type": "monitor_changed",
                        "monitor": monitor,
                        "display_mode": "virtual" if virtual else "physical",
                    })
                except Exception:
                    pass
            return
        if kind == "set_virtual_display":
            if not self._is_controller(client):
                return
            enabled = bool(message.get("enabled"))
            resolution = message.get("resolution")
            refresh = message.get("refresh")
            self.set_virtual_display(enabled, resolution, refresh)
            result = {"ok": True, "enabled": enabled}
            if enabled:
                result = await asyncio.to_thread(self._maybe_enable_virtual_display)
            else:
                await asyncio.to_thread(self._maybe_disable_virtual_display)
            self.refresh_monitors()
            virtual_index = self._virtual_monitor_index()
            if enabled and result.get("ok") and virtual_index is not None:
                client.monitor = virtual_index
            if not enabled:
                for item in list(self._clients.values()):
                    if item.monitor >= len(self._monitors):
                        item.monitor = 0
            self._apply_capture_settings()
            payload = {
                "type": "virtual_display_changed",
                "status": self._virtual_display.status(),
                "monitors": self.monitors,
                "monitor": client.monitor,
                "display_mode": "virtual" if (0 <= client.monitor < len(self._monitors) and self._monitors[client.monitor].get("virtual")) else "physical",
                "ok": bool(result.get("ok")),
                "message": str(result.get("message") or ""),
            }
            for item in list(self._clients.values()):
                try:
                    await self._send_json(item, payload)
                except Exception:
                    pass
            return
        if kind == "set_audio":
            client.audio = bool(message.get("enabled", message.get("audio", False))) and self._has_permission("audio")
            self._sync_audio()
            try:
                await self._send_json(client, {"type": "audio_changed", "enabled": client.audio})
            except Exception:
                pass
            return
        if kind == "set_mic":
            if not self._is_controller(client):
                await self._safe_toast(client, "当前为仅观看模式，无法使用麦克风")
                return
            client.mic = bool(message.get("enabled", message.get("mic", False))) and self._has_permission("mic")
            self._sync_audio()
            try:
                await self._send_json(client, {"type": "mic_changed", "enabled": client.mic})
            except Exception:
                pass
            return
        if kind == "set_game_mode":
            if not self._is_controller(client):
                await self._safe_toast(client, "当前为仅观看模式，无法开启游戏模式")
                return
            enabled = bool(message.get("enabled"))
            if enabled:
                if not client.game_mode:
                    client.game_prev = {
                        "quality": client.quality,
                        "resolution": client.resolution,
                        "color_mode": client.color_mode,
                        "hardware": client.hardware,
                        "bitrate_kbps": client.bitrate_kbps,
                    }
                client.game_mode = True
                client.quality = "ultra"
                client.resolution = "native"
                client.color_mode = "420" if client.codec == "av1" else "444"
                client.hardware = True
                client.bitrate_kbps = max(client.bitrate_kbps, quality_bitrate_kbps("ultra"))
            else:
                client.game_mode = False
                previous = client.game_prev or {}
                for key in ("quality", "resolution", "color_mode", "hardware", "bitrate_kbps"):
                    if key in previous:
                        setattr(client, key, previous[key])
                client.game_prev = None
                self._gamepad.release_all()
            self._apply_capture_settings()
            self._force_keyframes_for_all()
            self._publish_clients()
            try:
                await self._send_json(client, {
                    "type": "game_mode_changed",
                    "enabled": client.game_mode,
                    "quality": client.quality,
                    "resolution": client.resolution,
                    "color_mode": client.color_mode,
                    "hardware": client.hardware,
                    "bitrate_kbps": client.bitrate_kbps,
                    "low_latency": client.game_mode,
                    "gamepad_available": self._gamepad.available,
                    "gamepad_backend": self._gamepad.backend,
                })
            except Exception:
                pass
            return
        if kind == "keyframe":
            self._force_keyframe_for_client(client)
            return
        if kind == "ping":
            try:
                await self._send_json(client, {"type": "pong", "t": message.get("t")})
            except Exception:
                pass
            return
        if kind in ("file_offer", "file_end", "file_cancel", "file_batch_end", "file_probe", "file_download_request", "file_list", "file_accept"):
            if not self._is_controller(client) or not self._has_permission("files"):
                now = time.monotonic()
                if now - client.last_denied_toast > 2.0:
                    client.last_denied_toast = now
                    await self._safe_toast(client, "当前为仅观看模式或未授权文件操作")
                if kind == "file_offer":
                    await self._send_file_error(client, message.get("transfer_id"), "当前为仅观看模式，无法发送文件")
                return
            if kind == "file_offer":
                await self._handle_file_offer(client, message)
            elif kind == "file_end":
                await self._handle_file_end(client, message)
            elif kind == "file_cancel":
                self._handle_file_cancel(client, message)
            elif kind == "file_batch_end":
                await self._handle_file_batch_end(client, message)
            elif kind == "file_probe":
                await self._handle_file_probe(client, message)
            elif kind == "file_download_request":
                await self._handle_file_download_request(client, message)
            elif kind == "file_list":
                await self._handle_file_list(client, message)
            elif kind == "file_accept":
                await self._handle_file_accept(client, message)
            return
        if kind == "clipboard_image":
            if not self._is_controller(client) or not self._has_permission("clipboard"):
                await self._safe_toast(client, "当前为仅观看模式或未授权剪贴板")
                return
            data = message.get("data")
            if isinstance(data, str):
                try:
                    raw = base64.b64decode(data, validate=True)
                except Exception:
                    raw = b""
                if raw and set_clipboard_image(raw):
                    self._last_clipboard_image = raw
                    self._audit.write("clipboard_image", client=client.name, size=len(raw))
                else:
                    await self._safe_toast(client, "设置电脑图片剪贴板失败")
            return
        if kind == "chat":
            if not self._has_permission("chat"):
                await self._safe_toast(client, "聊天功能已关闭")
                return
            text = message.get("text")
            if isinstance(text, str) and text.strip():
                payload = {"type": "chat", "from": client.name, "text": text[:MAX_CHAT_LENGTH], "time": time.time()}
                self._chat_history.append(payload)
                self._chat_history = self._chat_history[-200:]
                if self.on_chat is not None:
                    try:
                        self.on_chat(payload)
                    except Exception:
                        pass
                await self._broadcast_json(payload)
            return
        if kind == "annotation":
            if not self._is_controller(client) or not self._has_permission("annotation"):
                await self._safe_toast(client, "当前为仅观看模式或未授权批注")
                return
            payload = {"type": "annotation", "from": client.name, "data": message.get("data")}
            self._annotations.append(payload)
            self._annotations = self._annotations[-200:]
            if self.on_annotation is not None:
                try:
                    self.on_annotation(payload)
                except Exception:
                    pass
            await self._broadcast_json(payload)
            return
        if kind == "terminal":
            if not self._is_controller(client) or not self._has_permission("terminal"):
                await self._safe_toast(client, "当前为仅观看模式或未授权终端")
                return
            command = str(message.get("command") or "")
            request_id = message.get("request_id")
            result = await asyncio.to_thread(run_terminal_command, command, float(message.get("timeout") or 30.0))
            payload = {"type": "terminal_result", "request_id": request_id, "command": command, **result}
            self._audit.write("terminal", client=client.name, command=command[:200], ok=result.get("ok"))
            if self.on_terminal is not None:
                try:
                    self.on_terminal(payload)
                except Exception:
                    pass
            try:
                await self._send_json(client, payload)
            except Exception:
                pass
            return
        if kind == "power":
            if not self._is_controller(client) or not self._has_permission("power"):
                await self._safe_toast(client, "当前为仅观看模式或未授权电源操作")
                return
            action = str(message.get("action") or "").lower()
            delay = 0
            try:
                delay = max(0, int(message.get("delay") or 0))
            except (TypeError, ValueError):
                delay = 0
            ok = False
            if action == "lock":
                ok = PowerController.lock()
            elif action == "shutdown":
                ok = PowerController.shutdown(delay)
            elif action == "reboot":
                ok = PowerController.reboot(delay)
            elif action == "sleep":
                ok = PowerController.sleep()
            elif action == "logoff":
                ok = PowerController.logoff()
            payload = {"type": "power_result", "action": action, "ok": bool(ok), "delay": delay}
            self._audit.write("power", client=client.name, action=action, ok=bool(ok))
            if self.on_power is not None:
                try:
                    self.on_power(payload)
                except Exception:
                    pass
            try:
                await self._send_json(client, payload)
            except Exception:
                pass
            return
        if kind == "wol":
            if not self._has_permission("wol"):
                await self._safe_toast(client, "远程开机功能已关闭")
                return
            mac = str(message.get("mac") or get_mac_address())
            broadcast = str(message.get("broadcast") or "255.255.255.255")
            ok = send_magic_packet(mac, broadcast)
            self._audit.write("wol", client=client.name, mac=mac, ok=bool(ok))
            try:
                await self._send_json(client, {"type": "wol_result", "ok": bool(ok), "mac": mac})
            except Exception:
                pass
            return
        if kind == "gamepad":
            if not self._is_controller(client):
                await self._safe_toast(client, "当前为仅观看模式，无法使用手柄")
                return
            if not self._has_permission("input"):
                await self._safe_toast(client, "输入控制已关闭")
                return
            if not client.game_mode:
                await self._safe_toast(client, "请先开启游戏模式再使用手柄")
                return
            self._gamepad.update(message.get("buttons"), message.get("axes"))
            return
        if kind not in ("mouse", "wheel", "key", "combo", "text", "clipboard"):
            return
        if not self._is_controller(client):
            now = time.monotonic()
            if now - client.last_denied_toast > 2.0:
                client.last_denied_toast = now
                await self._safe_toast(client, "当前为仅观看模式，无法操作远端")
            return
        if kind == "clipboard" and not self._has_permission("clipboard"):
            await self._safe_toast(client, "剪贴板同步已关闭")
            return
        if kind in ("mouse", "wheel", "key", "combo", "text") and not self._has_permission("input"):
            await self._safe_toast(client, "输入控制已关闭")
            return
        token = None
        raw_t = message.get("t")
        if isinstance(raw_t, (int, float)):
            token = (client.id, float(raw_t))
        try:
            if kind == "clipboard":
                text = message.get("text")
                if isinstance(text, str):
                    text = text[:MAX_CLIPBOARD_LENGTH]
                    if set_clipboard_text(text):
                        self._last_clipboard = text
                    else:
                        await self._safe_toast(client, "设置电脑剪贴板失败")
            elif kind == "mouse":
                action = str(message.get("action") or "").lower()
                if action == "move":
                    if message.get("relative"):
                        try:
                            dx = float(message.get("dx") or 0)
                            dy = float(message.get("dy") or 0)
                        except (TypeError, ValueError):
                            dx = 0.0
                            dy = 0.0
                        self._input_worker.submit("move", ("rel", dx, dy), token)
                    else:
                        self._input_worker.submit("move", ("abs", clamp01(message.get("x")), clamp01(message.get("y"))), token)
                elif action in ("down", "up", "click", "tap"):
                    button = str(message.get("button") or "left").lower()
                    x = message.get("x")
                    y = message.get("y")
                    nx = clamp01(x) if x is not None else None
                    ny = clamp01(y) if y is not None else None
                    self._input_worker.submit("button", (action, button, nx, ny), token)
            elif kind == "wheel":
                try:
                    delta = int(message.get("delta", 0))
                except (TypeError, ValueError):
                    delta = 0
                self._input_worker.submit("wheel", delta, token)
            elif kind == "key":
                action = str(message.get("action") or "tap").lower()
                if action in ("down", "up", "tap", "click"):
                    self._input_worker.submit("key", (action, message.get("key")), token)
            elif kind == "combo":
                keys = message.get("keys")
                if isinstance(keys, list):
                    self._input_worker.submit("combo", list(keys), token)
            elif kind == "text":
                text = message.get("text")
                if isinstance(text, str):
                    self._input_worker.submit("text", text[:MAX_TEXT_LENGTH], token)
        except Exception:
            pass

    async def _safe_toast(self, client: ClientSession, text: str) -> None:
        try:
            await self._send_json(client, {"type": "toast", "text": text})
        except Exception:
            pass

    # -------------------------------------------------------------- publishing
    def _publish_clients(self) -> None:
        snapshot = [
            {
                "id": client.id,
                "name": client.name,
                "ip": client.ip,
                "mode": client.mode,
                "requested_mode": client.requested_mode,
                "reason": client.reason,
                "fps": client.fps,
                "codec": client.codec,
                "monitor": client.monitor,
                "quality": client.quality,
                "resolution": client.resolution,
                "game_mode": client.game_mode,
                "audio": client.audio,
                "mic": client.mic,
                "connected_at": client.connected_at,
            }
            for client in self._clients.values()
        ]
        self._clients_snapshot = snapshot
        if self.on_clients_changed is not None:
            try:
                self.on_clients_changed([dict(item) for item in snapshot])
            except Exception:
                pass

    def _publish_status(self, status: dict) -> None:
        if self.on_status is not None:
            try:
                self.on_status(status)
            except Exception:
                pass

    # --------------------------------------------------------------- clipboard
    def send_clipboard_to_clients(self, text: Optional[str] = None) -> int:
        if text is None:
            text = get_clipboard_text()
        if not text:
            return 0
        text = text[:MAX_CLIPBOARD_LENGTH]
        self._last_clipboard = text
        count = len(self._clients)
        if count:
            self._schedule(self._broadcast_clipboard(text))
        return count

    async def _broadcast_clipboard(self, text: str) -> None:
        for client in list(self._clients.values()):
            try:
                await self._send_json(client, {"type": "clipboard", "text": text})
            except Exception:
                pass

    async def _broadcast_json(self, payload: dict) -> None:
        for client in list(self._clients.values()):
            try:
                await self._send_json(client, payload)
            except Exception:
                pass

    async def _broadcast_clipboard_image(self, data: bytes) -> None:
        if not data:
            return
        encoded = base64.b64encode(data).decode("ascii")
        await self._broadcast_json({"type": "clipboard_image", "data": encoded})

    async def _clipboard_loop(self) -> None:
        try:
            tick = 0
            while True:
                await asyncio.sleep(0.5)
                tick += 1
                try:
                    text = (await asyncio.to_thread(get_clipboard_text))[:MAX_CLIPBOARD_LENGTH]
                except Exception:
                    continue
                if text != self._last_clipboard:
                    self._last_clipboard = text
                    if text:
                        await self._broadcast_clipboard(text)
                if tick % 4 == 0 and self._clients:
                    try:
                        image = await asyncio.to_thread(get_clipboard_image)
                    except Exception:
                        image = None
                    if image and image != self._last_clipboard_image:
                        self._last_clipboard_image = image
                        await self._broadcast_clipboard_image(image)
        except asyncio.CancelledError:
            raise

    # ------------------------------------------------------------ file transfer
    async def _send_file_error(self, client: ClientSession, transfer_id: object, message: str) -> None:
        try:
            await self._send_json(
                client,
                {"type": "file_error", "transfer_id": transfer_id, "message": message},
            )
        except Exception:
            pass

    async def _handle_file_offer(self, client: ClientSession, message: dict) -> None:
        transfer_id = _coerce_transfer_id(message.get("transfer_id"))
        if transfer_id is None or transfer_id in self._file_transfers:
            await self._send_file_error(client, transfer_id, "无效的文件传输请求")
            return
        parts = _sanitize_rel_path(message.get("name"))
        if not parts:
            await self._send_file_error(client, transfer_id, "文件名无效")
            return
        batch_id = message.get("batch_id")
        if not isinstance(batch_id, str) or not batch_id:
            batch_id = ""
        else:
            batch_id = batch_id[:64]
        try:
            size = int(message.get("size")) if message.get("size") is not None else -1
        except (TypeError, ValueError):
            size = -1
        try:
            offset = max(0, int(message.get("offset") or 0))
        except (TypeError, ValueError):
            offset = 0
        tmp_dir = self._receive_root / ".landesk_tmp"
        resume_key = hashlib.sha1("/".join(parts).encode("utf-8")).hexdigest()[:16]
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
            if offset > 0:
                tmp_path = tmp_dir / f"resume_{client.id}_{resume_key}.part"
                if tmp_path.exists():
                    existing = tmp_path.stat().st_size
                    if size >= 0 and offset > size:
                        offset = 0
                    elif offset > existing:
                        offset = existing
                    handle = open(tmp_path, "r+b")
                    handle.seek(offset)
                    handle.truncate(offset)
                else:
                    offset = 0
                    handle = open(tmp_path, "wb")
            else:
                tmp_path = tmp_dir / f"{client.id}_{transfer_id}.part"
                handle = open(tmp_path, "wb")
        except OSError as exc:
            await self._send_file_error(client, transfer_id, f"无法创建文件：{exc}")
            return
        self._file_transfers[transfer_id] = {
            "client_id": client.id,
            "transfer_id": transfer_id,
            "parts": parts,
            "name": "/".join(parts),
            "tmp_path": tmp_path,
            "handle": handle,
            "size": size,
            "received": offset,
            "offset": offset,
            "resume_key": resume_key,
            "batch_id": batch_id,
            "direction": "upload",
        }
        try:
            await self._send_json(client, {"type": "file_accept", "transfer_id": transfer_id, "offset": offset})
        except Exception:
            self._abort_file_transfer(transfer_id)

    async def _handle_file_probe(self, client: ClientSession, message: dict) -> None:
        parts = _sanitize_rel_path(message.get("name"))
        if not parts:
            await self._send_json(client, {"type": "file_probe_result", "name": "", "offset": 0})
            return
        resume_key = hashlib.sha1("/".join(parts).encode("utf-8")).hexdigest()[:16]
        tmp_path = self._receive_root / ".landesk_tmp" / f"resume_{client.id}_{resume_key}.part"
        offset = tmp_path.stat().st_size if tmp_path.exists() else 0
        await self._send_json(client, {"type": "file_probe_result", "name": "/".join(parts), "offset": offset})

    def _validate_download_path(self, value: object) -> Optional[Path]:
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            path = Path(value).expanduser()
            if not path.is_absolute():
                path = Path.home() / path
            path = path.resolve()
        except Exception:
            return None
        for root in self._file_roots:
            try:
                path.relative_to(root)
                return path
            except ValueError:
                continue
        return None

    async def _handle_file_download_request(self, client: ClientSession, message: dict) -> None:
        path = self._validate_download_path(message.get("path"))
        if path is None or not path.is_file():
            await self._send_file_error(client, message.get("transfer_id"), "文件不存在或不在允许的目录内")
            return
        transfer_id = _coerce_transfer_id(message.get("transfer_id"))
        if transfer_id is None or transfer_id in self._file_transfers:
            await self._send_file_error(client, transfer_id, "无效的文件传输请求")
            return
        try:
            size = path.stat().st_size
        except OSError as exc:
            await self._send_file_error(client, transfer_id, f"无法读取文件：{exc}")
            return
        try:
            offset = max(0, int(message.get("offset") or 0))
        except (TypeError, ValueError):
            offset = 0
        event = asyncio.Event()
        self._file_transfers[transfer_id] = {
            "client_id": client.id,
            "transfer_id": transfer_id,
            "parts": [path.name],
            "name": path.name,
            "path": path,
            "size": size,
            "offset": offset,
            "received": offset,
            "direction": "download",
            "accept_event": event,
        }
        try:
            await self._send_json(client, {
                "type": "file_offer",
                "transfer_id": transfer_id,
                "name": path.name,
                "size": size,
                "offset": offset,
                "direction": "download",
            })
        except Exception:
            self._file_transfers.pop(transfer_id, None)
            return
        asyncio.create_task(self._wait_and_send_download(client, transfer_id, event))

    async def _handle_file_accept(self, client: ClientSession, message: dict) -> None:
        transfer_id = _coerce_transfer_id(message.get("transfer_id"))
        transfer = self._file_transfers.get(transfer_id) if transfer_id is not None else None
        if transfer is None or transfer.get("client_id") != client.id:
            return
        try:
            offset = max(0, int(message.get("offset") or transfer.get("offset") or 0))
        except (TypeError, ValueError):
            offset = int(transfer.get("offset") or 0)
        size = int(transfer.get("size") or 0)
        if offset > size:
            offset = 0
        transfer["offset"] = offset
        transfer["received"] = offset
        event = transfer.get("accept_event")
        if event is not None:
            event.set()

    async def _wait_and_send_download(self, client: ClientSession, transfer_id: int, event: asyncio.Event) -> None:
        try:
            await asyncio.wait_for(event.wait(), timeout=15.0)
        except asyncio.TimeoutError:
            self._file_transfers.pop(transfer_id, None)
            return
        transfer = self._file_transfers.get(transfer_id)
        if transfer is None:
            return
        path = transfer.get("path")
        offset = int(transfer.get("offset") or 0)
        try:
            with open(path, "rb") as handle:
                handle.seek(offset)
                while True:
                    chunk = await asyncio.to_thread(handle.read, 64 * 1024)
                    if not chunk:
                        break
                    await self._send_binary(client, pack_file_chunk(transfer_id, chunk))
            await self._send_json(client, {"type": "file_end", "transfer_id": transfer_id})
            self._audit.write("file_download", client=client.name, path=str(path), size=transfer.get("size"))
        except Exception as exc:
            await self._send_file_error(client, transfer_id, f"发送文件失败：{exc}")
        finally:
            self._file_transfers.pop(transfer_id, None)

    async def _handle_file_list(self, client: ClientSession, message: dict) -> None:
        raw_path = message.get("path") or str(Path.home())
        path = self._validate_download_path(raw_path)
        if path is None or not path.is_dir():
            await self._send_json(client, {"type": "file_list_result", "path": str(raw_path), "entries": [], "error": "目录不存在或未授权"})
            return
        entries = []
        try:
            for item in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:500]:
                try:
                    stat = item.stat()
                    entries.append({"name": item.name, "path": str(item), "is_dir": item.is_dir(), "size": stat.st_size})
                except OSError:
                    continue
        except OSError as exc:
            await self._send_json(client, {"type": "file_list_result", "path": str(path), "entries": [], "error": str(exc)})
            return
        await self._send_json(client, {"type": "file_list_result", "path": str(path), "entries": entries})

    async def _handle_binary(self, client: ClientSession, raw: bytes) -> None:
        try:
            kind, _seq, sample_rate, channels, payload = unpack_audio_frame(raw)
        except ValueError:
            await self._handle_file_chunk(client, raw)
            return
        if kind == "mic":
            if not self._is_controller(client) or not self._has_permission("mic"):
                return
            self._on_mic_packet(payload, sample_rate, channels)

    async def _handle_file_chunk(self, client: ClientSession, raw: bytes) -> None:
        try:
            transfer_id, data = unpack_file_chunk(raw)
        except ValueError:
            return
        transfer = self._file_transfers.get(transfer_id)
        if transfer is None or transfer["client_id"] != client.id:
            return
        if not self._is_controller(client):
            self._abort_file_transfer(transfer_id)
            await self._send_file_error(client, transfer_id, "当前为仅观看模式，无法发送文件")
            return
        try:
            transfer["handle"].write(data)
        except Exception as exc:
            self._abort_file_transfer(transfer_id)
            await self._send_file_error(client, transfer_id, f"写入文件失败：{exc}")
            return
        transfer["received"] += len(data)

    async def _handle_file_end(self, client: ClientSession, message: dict) -> None:
        transfer_id = _coerce_transfer_id(message.get("transfer_id"))
        transfer = self._file_transfers.get(transfer_id) if transfer_id is not None else None
        if transfer is None or transfer["client_id"] != client.id:
            await self._send_file_error(client, transfer_id, "文件传输不存在")
            return
        self._file_transfers.pop(transfer_id, None)
        try:
            transfer["handle"].close()
        except Exception:
            pass
        parts = transfer["parts"]
        try:
            target_dir = self._receive_root.joinpath(*parts[:-1])
            target_dir.mkdir(parents=True, exist_ok=True)
            final_path = _unique_path(target_dir / parts[-1])
            os.replace(transfer["tmp_path"], final_path)
        except Exception as exc:
            try:
                transfer["tmp_path"].unlink(missing_ok=True)
            except Exception:
                pass
            await self._send_file_error(client, transfer_id, f"保存文件失败：{exc}")
            return
        batch_id = transfer.get("batch_id") or ""
        if batch_id:
            batch = self._file_batches.setdefault(batch_id, {"client_id": client.id, "files": []})
            batch["files"].append(
                {"transfer_id": transfer_id, "name": transfer["name"], "size": transfer["received"]}
            )
        info = {
            "name": transfer["name"],
            "path": str(final_path),
            "size": transfer["received"],
            "batch_id": batch_id,
            "client_id": client.id,
            "client_name": client.name,
        }
        if self.on_file_received is not None:
            try:
                self.on_file_received(info)
            except Exception:
                pass
        try:
            await self._send_json(
                client,
                {
                    "type": "file_received",
                    "transfer_id": transfer_id,
                    "name": transfer["name"],
                    "size": transfer["received"],
                    "batch_id": batch_id,
                },
            )
        except Exception:
            pass

    def _handle_file_cancel(self, client: ClientSession, message: dict) -> None:
        transfer_id = _coerce_transfer_id(message.get("transfer_id"))
        if transfer_id is None:
            return
        transfer = self._file_transfers.get(transfer_id)
        if transfer is None or transfer["client_id"] != client.id:
            return
        self._abort_file_transfer(transfer_id)

    async def _handle_file_batch_end(self, client: ClientSession, message: dict) -> None:
        batch_id = message.get("batch_id")
        if not isinstance(batch_id, str) or not batch_id:
            return
        batch = self._file_batches.pop(batch_id, None)
        if batch is None or batch["client_id"] != client.id:
            return
        files = batch["files"]
        total_size = sum(item["size"] for item in files)
        summary = {
            "batch_id": batch_id,
            "count": len(files),
            "total_size": total_size,
            "files": [dict(item) for item in files],
            "client_id": client.id,
            "client_name": client.name,
        }
        if self.on_file_batch is not None:
            try:
                self.on_file_batch(summary)
            except Exception:
                pass
        try:
            await self._send_json(
                client,
                {
                    "type": "file_batch_done",
                    "batch_id": batch_id,
                    "count": len(files),
                    "total_size": total_size,
                },
            )
        except Exception:
            pass

    def _abort_file_transfer(self, transfer_id: int) -> None:
        transfer = self._file_transfers.pop(transfer_id, None)
        if transfer is None:
            return
        try:
            transfer["handle"].close()
        except Exception:
            pass
        try:
            transfer["tmp_path"].unlink(missing_ok=True)
        except Exception:
            pass

    def _abort_client_transfers(self, client_id: int) -> None:
        for transfer_id in [
            tid for tid, transfer in self._file_transfers.items() if transfer["client_id"] == client_id
        ]:
            self._abort_file_transfer(transfer_id)
        for batch_id in [
            bid for bid, batch in self._file_batches.items() if batch["client_id"] == client_id
        ]:
            self._file_batches.pop(batch_id, None)

    def _abort_all_file_transfers(self) -> None:
        for transfer_id in list(self._file_transfers.keys()):
            self._abort_file_transfer(transfer_id)
