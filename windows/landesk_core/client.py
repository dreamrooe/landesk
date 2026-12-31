"""Controller-side WebSocket client used by the Windows viewer."""

from __future__ import annotations

import asyncio
import base64
import collections
import concurrent.futures
import json
import os
import secrets
import socket
import ssl
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, InvalidURI

from .audio import AUDIO_AVAILABLE, AudioPlayer, MicCaptureWorker
from .config import receive_dir
from .protocol import (
    APP_NAME,
    DEFAULT_FPS,
    FILE_CHUNK_SIZE,
    FPS_OPTIONS,
    MAX_CLIPBOARD_LENGTH,
    MAX_FRAME_SIZE,
    MAX_TEXT_LENGTH,
    VERSION,
    clamp01,
    normalize_codec,
    normalize_color_mode,
    normalize_fps,
    normalize_mode,
    normalize_quality,
    normalize_resolution,
    pack_file_chunk,
    pack_mic_frame,
    unpack_audio_frame,
    unpack_file_chunk,
    unpack_frame,
    unpack_video_frame,
)
from .security import client_ssl_context, peer_cert_fingerprint
from .net_util import enable_tcp_nodelay
from .video import H264_AVAILABLE, H264Decoder, VideoDecoder
from .udp_video import (
    FrameReassembler,
    UDP_ACK_MAGIC,
    UDP_KEYFRAME_MAGIC,
    UDP_MTU,
    UDP_NACK_MAGIC,
    UDP_PING_MAGIC,
    UDP_PONG_MAGIC,
    UDP_TOKEN_SIZE,
    pack_hello,
    pack_keyframe_request,
    pack_nack,
    pack_ping,
    parse_fragment,
    parse_nack,
    parse_ping,
)


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, ConnectionRefusedError):
        return "连接被拒绝：请确认对方已开启被控，且网络地址和端口正确"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "连接超时：请检查两台设备是否在同一局域网，以及防火墙是否放行"
    if isinstance(exc, socket.gaierror):
        return "无法解析主机地址，请检查网络地址是否正确"
    if isinstance(exc, InvalidURI):
        return "地址格式不正确，请检查网络地址和端口"
    if isinstance(exc, InvalidStatus):
        return "远端服务响应异常，请确认对方是蓝桌被控端"
    if isinstance(exc, ConnectionClosed):
        return "连接已断开"
    if isinstance(exc, ConnectionError):
        return str(exc) or "连接失败"
    if isinstance(exc, OSError):
        code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
        if code == 10061:
            return "连接被拒绝：请确认对方已开启被控，且网络地址和端口正确"
        if code == 10060:
            return "连接超时：请检查两台设备是否在同一局域网，以及防火墙是否放行"
        if code in (10051, 10065, 10064):
            return "网络不可达：请检查局域网连接和网络地址"
        return f"网络错误：{exc}"
    return f"连接失败：{exc}"


def _collect_files(paths: list[str]) -> list[tuple[Path, str]]:
    collected: list[tuple[Path, str]] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            root_name = path.name or "folder"
            for current, dirs, files in os.walk(path):
                dirs.sort()
                files.sort()
                current_path = Path(current)
                for filename in files:
                    file_path = current_path / filename
                    try:
                        rel = file_path.relative_to(path)
                    except ValueError:
                        continue
                    collected.append((file_path, f"{root_name}/{rel.as_posix()}"))
        elif path.is_file():
            collected.append((path, path.name))
    return collected


class ClientUdpProtocol(asyncio.DatagramProtocol):
    """DatagramProtocol adapter for the viewer-side UDP video receiver."""

    def __init__(self, owner: "RemoteClient"):
        self._owner = owner
        self.transport = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        self._owner._on_udp_datagram(data)

    def error_received(self, exc: Exception) -> None:
        return


class RemoteClient:
    def __init__(
        self,
        on_frame: Optional[Callable[[bytes, int, int, int], None]] = None,
        on_image: Optional[Callable[[object, int, int, int], None]] = None,
        on_state: Optional[Callable[[str, str], None]] = None,
        on_stats: Optional[Callable[[float, float], None]] = None,
        on_clipboard: Optional[Callable[[str], None]] = None,
        on_toast: Optional[Callable[[str], None]] = None,
        on_mode_changed: Optional[Callable[[str, str], None]] = None,
        on_file_event: Optional[Callable[[str, dict], None]] = None,
        on_clipboard_image: Optional[Callable[[bytes], None]] = None,
        on_chat: Optional[Callable[[dict], None]] = None,
        on_annotation: Optional[Callable[[dict], None]] = None,
        on_terminal: Optional[Callable[[dict], None]] = None,
        on_power: Optional[Callable[[dict], None]] = None,
        on_wol: Optional[Callable[[dict], None]] = None,
        on_video_changed: Optional[Callable[[dict], None]] = None,
        on_monitor_changed: Optional[Callable[[int], None]] = None,
        on_audio_changed: Optional[Callable[[bool], None]] = None,
        on_mic_changed: Optional[Callable[[bool], None]] = None,
        on_file_list: Optional[Callable[[dict], None]] = None,
        on_latency: Optional[Callable[[float], None]] = None,
        on_approval_pending: Optional[Callable[[str], None]] = None,
        on_cursor_state: Optional[Callable[[bool, bool], None]] = None,
        on_game_mode_changed: Optional[Callable[[dict], None]] = None,
        on_host_stats: Optional[Callable[[dict], None]] = None,
        on_control_conflict: Optional[Callable[[str], str]] = None,
    ):
        self.on_frame = on_frame
        self.on_image = on_image
        self.on_state = on_state
        self.on_stats = on_stats
        self.on_clipboard = on_clipboard
        self.on_toast = on_toast
        self.on_mode_changed = on_mode_changed
        self.on_file_event = on_file_event
        self.on_clipboard_image = on_clipboard_image
        self.on_chat = on_chat
        self.on_annotation = on_annotation
        self.on_terminal = on_terminal
        self.on_power = on_power
        self.on_wol = on_wol
        self.on_video_changed = on_video_changed
        self.on_monitor_changed = on_monitor_changed
        self.on_audio_changed = on_audio_changed
        self.on_mic_changed = on_mic_changed
        self.on_file_list = on_file_list
        self.on_latency = on_latency
        self.on_approval_pending = on_approval_pending
        self.on_cursor_state = on_cursor_state
        self.on_game_mode_changed = on_game_mode_changed
        self.on_host_stats = on_host_stats
        self.on_control_conflict = on_control_conflict
        self.info: dict = {}
        self.host_monitors: list = []
        self.host_virtual_display: dict = {}
        self.host_virtual_message = ""
        self.host_virtual_ok = True
        self.cursor_visible = True
        self.cursor_relative = False
        self.game_mode = False
        self.gamepad_available = False
        self.gamepad_backend = ""
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ws = None
        self._send_lock: Optional[asyncio.Lock] = None
        self._result_future: Optional[concurrent.futures.Future] = None
        self._closing = False
        self._closed_notified = False
        self._stats_frames = 0
        self._stats_bytes = 0
        self._stats_started = time.monotonic()
        self._file_task: Optional[asyncio.Task] = None
        self._file_waiters: dict[int, asyncio.Future] = {}
        self._next_transfer_id = 1
        self._file_sending = False
        self._decoders: dict[str, VideoDecoder] = {}
        self._h264_decoder = None
        self._decode_cond = threading.Condition()
        self._decode_queue: collections.deque = collections.deque()
        self._await_keyframe = False
        self._need_keyframe_report = False
        self._last_keyframe_request = 0.0
        self._keyframe_requests = 0
        self._decode_overflows = 0
        self._decode_stop = threading.Event()
        self._decode_thread: Optional[threading.Thread] = None
        self._rx_dropped = 0
        self._rx_frames = 0
        self._decode_ms_total = 0.0
        self._decode_samples = 0
        self._decode_backend = ""
        self._last_seq = 0
        self._last_video_at = 0.0
        self._connected_at = 0.0
        self._last_no_frame_request = 0.0
        self._diag_frame_times = collections.deque(maxlen=600)
        self._diag_decode_samples = collections.deque(maxlen=300)
        self._diag_await_count = 0
        self._diag_await_started = 0.0
        self._diag_await_total = 0.0
        self._diag_dropped_frames = 0
        self.host_stats: dict = {}
        self._rx_started = time.monotonic()
        self._report_task: Optional[asyncio.Task] = None
        self._pending_mouse: Optional[dict] = None
        self._mouse_flush_scheduled = False
        self._display_size = (1280, 720, False)
        self._display_size_pending: Optional[tuple[int, int, bool]] = None
        self._display_size_timer = None
        self._input_rtt_samples: collections.deque = collections.deque(maxlen=240)
        self._input_sent = 0
        self._input_acks = 0
        self._decode_hw = False
        self._decode_hw_fallback = False
        self._codec = "jpeg"
        self.fps = DEFAULT_FPS
        self._audio_player: Optional[AudioPlayer] = None
        self._mic_worker: Optional[MicCaptureWorker] = None
        self._downloads: dict[int, dict] = {}
        self._probe_waiters: dict[str, asyncio.Future] = {}
        self._ping_task: Optional[asyncio.Task] = None
        self._latency_ms: Optional[float] = None
        self._audio_enabled = False
        self._mic_enabled = False
        self._tls = False
        self._fingerprint = ""
        self._password = ""
        self._totp = ""
        self._codec_requested = "h264"
        self._quality = "high"
        self._resolution = "native"
        self._color_mode = "444"
        self._hardware = True
        self._bitrate_kbps = 0
        self._custom_crf = 20
        self._monitor = 0
        self._transport_requested = "auto"
        self._remote_host = ""
        self._remote_port = 0
        self._udp_offer: Optional[dict] = None
        self._udp_offer_event: Optional[asyncio.Event] = None
        self._udp_ack_event: Optional[asyncio.Event] = None
        self._udp_token: Optional[bytes] = None
        self._udp_transport = None
        self._udp_protocol: Optional[ClientUdpProtocol] = None
        self._udp_active = False
        self._udp_reassembler = FrameReassembler()
        self._udp_task: Optional[asyncio.Task] = None
        self._udp_negotiate_task: Optional[asyncio.Task] = None
        self._udp_last_rx = 0.0
        self._udp_last_data_at = 0.0
        self._udp_rtt_ms = 0.0
        self._udp_last_ping = 0.0
        self._udp_ping_pending: dict = {}
        self._udp_rx_frames = 0
        self._udp_lost_frames = 0
        self._udp_reorder = 0
        self._udp_jitter_ms = 0.0
        self._udp_last_frame_at = 0.0
        self._udp_nacks_sent = 0
        self._udp_retransmit_requests = 0
        self._udp_fallback_reason = ""
        self._udp_last_error = ""
        self._udp_reorder_reported = 0

    @property
    def is_connected(self) -> bool:
        return self._ws is not None

    def connect(
        self,
        host: str,
        port: int,
        mode: str,
        name: str,
        timeout: float = 10.0,
        fps: int = DEFAULT_FPS,
        password: str = "",
        totp: str = "",
        tls: bool = False,
        fingerprint: str = "",
        codec: str = "h264",
        quality: str = "high",
        resolution: str = "native",
        color_mode: str = "444",
        hardware: bool = True,
        bitrate_kbps: int = 0,
        custom_crf: int = 20,
        monitor: int = 0,
        audio: bool = False,
        mic: bool = False,
        transport: str = "auto",
    ) -> dict:
        if self._thread and self._thread.is_alive():
            raise ConnectionError("已有连接正在进行")
        host = str(host or "").strip()
        if host.startswith("[") and host.endswith("]"):
            host = host[1:-1]
        if not host:
            raise ConnectionError("请输入电脑的网络地址")
        try:
            port = int(port)
        except (TypeError, ValueError):
            raise ConnectionError("端口必须是数字")
        if not (1 <= port <= 65535):
            raise ConnectionError("端口范围应为 1-65535")
        mode = normalize_mode(mode)
        fps = normalize_fps(fps, DEFAULT_FPS)
        self.fps = fps
        self._password = str(password or "")
        self._totp = str(totp or "")
        self._tls = bool(tls)
        self._fingerprint = str(fingerprint or "")
        self._codec_requested = normalize_codec(codec, "h264")
        self._quality = normalize_quality(quality, "high")
        self._resolution = normalize_resolution(resolution, "native")
        self._color_mode = normalize_color_mode(color_mode, "444")
        self._hardware = bool(hardware)
        self._bitrate_kbps = max(0, int(bitrate_kbps or 0))
        try:
            self._custom_crf = max(12, min(40, int(custom_crf or 20)))
        except (TypeError, ValueError):
            self._custom_crf = 20
        self._monitor = max(0, int(monitor or 0))
        self._transport_requested = str(transport or "auto").strip().lower()
        if self._transport_requested not in ("auto", "udp", "tcp"):
            self._transport_requested = "auto"
        self._remote_host = host
        self._remote_port = port
        self._udp_offer = None
        self._udp_offer_event = None
        self._udp_ack_event = None
        self._udp_token = None
        self._udp_active = False
        self._udp_reassembler = FrameReassembler()
        self._udp_last_rx = 0.0
        self._udp_last_data_at = 0.0
        self._udp_rtt_ms = 0.0
        self._udp_last_ping = 0.0
        self._udp_ping_pending.clear()
        self._udp_rx_frames = 0
        self._udp_lost_frames = 0
        self._udp_reorder = 0
        self._udp_jitter_ms = 0.0
        self._udp_last_frame_at = 0.0
        self._udp_nacks_sent = 0
        self._udp_retransmit_requests = 0
        self._udp_fallback_reason = ""
        self._udp_last_error = ""
        self._udp_reorder_reported = 0
        self._audio_enabled = bool(audio)
        self._mic_enabled = bool(mic)
        self._display_size_pending = None
        self._display_size_timer = None
        self._input_rtt_samples.clear()
        self._input_sent = 0
        self._input_acks = 0
        self._closing = False
        self._closed_notified = False
        self._await_keyframe = False
        self._need_keyframe_report = False
        self._last_video_at = 0.0
        self._connected_at = time.monotonic()
        self._last_no_frame_request = 0.0
        self._result_future = concurrent.futures.Future()
        self._thread = threading.Thread(
            target=self._thread_main,
            args=(host, port, mode, name or socket.gethostname(), fps),
            name="LanDeskClient",
            daemon=True,
        )
        self._thread.start()
        try:
            return self._result_future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            self.disconnect()
            raise ConnectionError("连接超时：请检查 IP、端口以及两台设备是否在同一局域网")
        except ConnectionError:
            self.disconnect()
            raise
        except Exception as exc:
            self.disconnect()
            raise ConnectionError(friendly_error(exc))

    def disconnect(self) -> None:
        self._closing = True
        loop = self._loop
        if loop and loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self._close_ws(), loop)
            except RuntimeError:
                pass
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None

    async def _close_ws(self) -> None:
        ws = self._ws
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass

    def _thread_main(self, host: str, port: int, mode: str, name: str, fps: int) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._run_session(host, port, mode, name, fps))
        except Exception as exc:
            if self._result_future is not None and not self._result_future.done():
                self._result_future.set_exception(ConnectionError(friendly_error(exc)))
        finally:
            self._loop = None
            try:
                loop.close()
            except Exception:
                pass

    async def _run_session(self, host: str, port: int, mode: str, name: str, fps: int) -> None:
        scheme = "wss" if self._tls else "ws"
        host_part = f"[{host}]" if ":" in host else host
        uri = f"{scheme}://{host_part}:{port}/"
        ssl_context = client_ssl_context() if self._tls else None
        try:
            async with connect(
                uri,
                ssl=ssl_context,
                open_timeout=5.0,
                close_timeout=2.0,
                ping_interval=20.0,
                ping_timeout=20.0,
                max_size=MAX_FRAME_SIZE,
                compression=None,
                write_limit=2 * 1024 * 1024,
            ) as ws:
                self._ws = ws
                self._send_lock = asyncio.Lock()
                enable_tcp_nodelay(ws)
                if self._tls and self._fingerprint:
                    try:
                        ssl_object = ws.transport.get_extra_info("ssl_object")
                        actual = peer_cert_fingerprint(ssl_object)
                        if actual and actual.lower() != self._fingerprint.lower():
                            raise ConnectionError("TLS 证书指纹不匹配，可能连接到错误的主机")
                    except ConnectionError:
                        raise
                    except Exception:
                        pass
                challenge_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                if not isinstance(challenge_raw, str):
                    raise ConnectionError("远端响应异常")
                challenge = json.loads(challenge_raw)
                if not isinstance(challenge, dict) or challenge.get("type") != "challenge":
                    raise ConnectionError("远端响应异常")
                nonce = str(challenge.get("nonce") or "")
                auth = {
                    "type": "auth",
                    "role": "controller",
                    "mode": mode,
                    "name": name,
                    "fps": fps,
                    "codec": self._codec_requested if H264_AVAILABLE else "jpeg",
                    "quality": self._quality,
                    "resolution": self._resolution,
                    "color_mode": self._color_mode,
                    "hardware": self._hardware,
                    "bitrate_kbps": self._bitrate_kbps,
                    "custom_crf": self._custom_crf,
                    "monitor": self._monitor,
                    "audio": self._audio_enabled,
                    "mic": self._mic_enabled,
                    "transport": self._transport_requested,
                    "app": APP_NAME,
                    "version": VERSION,
                    "conflict_choice": True,
                }
                if self._password:
                    auth["response"] = __import__("hashlib").sha256(f"{nonce}:{self._password}".encode("utf-8")).hexdigest()
                if self._totp:
                    auth["totp"] = self._totp
                await ws.send(json.dumps(auth, ensure_ascii=False))
                response = None
                deadline = time.monotonic() + 65.0
                while time.monotonic() < deadline:
                    response_raw = await asyncio.wait_for(ws.recv(), timeout=max(1.0, deadline - time.monotonic()))
                    if not isinstance(response_raw, str):
                        continue
                    candidate = json.loads(response_raw)
                    if not isinstance(candidate, dict):
                        raise ConnectionError("远端响应异常")
                    if candidate.get("type") == "approval_pending":
                        message = str(candidate.get("message") or "等待被控端批准连接")
                        if self.on_approval_pending is not None:
                            try:
                                self.on_approval_pending(message)
                            except Exception:
                                pass
                        continue
                    if candidate.get("type") == "control_conflict":
                        current_name = str(candidate.get("current_controller") or "其他控制端")
                        choice = "view"
                        if self.on_control_conflict is not None:
                            try:
                                choice = str(self.on_control_conflict(current_name) or "view")
                            except Exception:
                                choice = "view"
                        if choice not in ("view", "takeover"):
                            choice = "view"
                        await ws.send(json.dumps({"type": "conflict_choice", "choice": choice}, ensure_ascii=False))
                        continue
                    if candidate.get("type") == "error":
                        raise ConnectionError(str(candidate.get("message") or "连接被拒绝"))
                    if candidate.get("type") == "hello_ok":
                        response = candidate
                        break
                if response is None:
                    raise ConnectionError("等待被控端批准超时")
                response["ipv6"] = ":" in host
                response["encrypted"] = bool(self._tls)
                self.info = response
                self.cursor_visible = bool(response.get("cursor_visible", True))
                self.cursor_relative = bool(response.get("cursor_relative", False))
                self.game_mode = bool(response.get("game_mode", False))
                self.gamepad_available = bool(response.get("gamepad_available", False))
                self.gamepad_backend = str(response.get("gamepad_backend") or "")
                self._codec = str(response.get("codec") or "jpeg")
                self._stats_frames = 0
                self._stats_bytes = 0
                self._stats_started = time.monotonic()
                self._connected_at = time.monotonic()
                self._last_video_at = self._connected_at
                self._last_no_frame_request = 0.0
                if self._result_future is not None and not self._result_future.done():
                    self._result_future.set_result(response)
                self._notify_state("connected", str(response.get("host_name") or host))
                if self._audio_enabled and AUDIO_AVAILABLE:
                    self._audio_player = AudioPlayer()
                if self._mic_enabled and AUDIO_AVAILABLE:
                    self._mic_worker = MicCaptureWorker(self._on_mic_packet)
                    self._mic_worker.start()
                self._start_decode_worker()
                self._udp_offer_event = asyncio.Event()
                self._udp_ack_event = asyncio.Event()
                if self._transport_requested != "tcp":
                    self._udp_negotiate_task = asyncio.create_task(self._negotiate_udp())
                self._ping_task = asyncio.create_task(self._ping_loop())
                self._report_task = asyncio.create_task(self._rx_report_loop())
                async for raw in ws:
                    if isinstance(raw, str):
                        self._handle_text(raw)
                    else:
                        self._handle_binary(raw)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if self._result_future is not None and not self._result_future.done():
                self._result_future.set_exception(ConnectionError(friendly_error(exc)))
                return
            self._notify_closed(friendly_error(exc))
        finally:
            self._ws = None
            if self._ping_task is not None:
                self._ping_task.cancel()
                self._ping_task = None
            if self._report_task is not None:
                self._report_task.cancel()
                self._report_task = None
            if self._udp_task is not None:
                self._udp_task.cancel()
                self._udp_task = None
            if self._udp_negotiate_task is not None:
                self._udp_negotiate_task.cancel()
                self._udp_negotiate_task = None
            if self._udp_transport is not None:
                try:
                    self._udp_transport.close()
                except Exception:
                    pass
                self._udp_transport = None
            self._udp_protocol = None
            self._udp_active = False
            self._udp_reassembler.clear()
            try:
                await asyncio.sleep(0)
            except Exception:
                pass
            self._stop_decode_worker()
            if self._mic_worker is not None:
                self._mic_worker.stop()
                self._mic_worker = None
            if self._audio_player is not None:
                self._audio_player.close()
                self._audio_player = None
            for download in list(self._downloads.values()):
                try:
                    download["handle"].close()
                except Exception:
                    pass
            self._downloads.clear()
            if self._file_task is not None:
                self._file_task.cancel()
                self._file_task = None
            for waiter in list(self._file_waiters.values()):
                if not waiter.done():
                    waiter.set_exception(ConnectionError("连接已断开"))
            self._file_waiters.clear()
            for waiter in list(self._probe_waiters.values()):
                if not waiter.done():
                    waiter.set_exception(ConnectionError("连接已断开"))
            self._probe_waiters.clear()
            self._file_sending = False
            if self._result_future is not None and self._result_future.done() and self._result_future.exception() is None:
                self._notify_closed("已断开连接" if self._closing else "与远端的连接已断开")

    async def _ping_loop(self) -> None:
        try:
            while True:
                await self._send_json({"type": "ping", "t": time.time()})
                await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    def _on_mic_packet(self, payload: bytes, sample_rate: int, channels: int) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        try:
            asyncio.run_coroutine_threadsafe(self._send_bytes(pack_mic_frame(0, sample_rate, channels, payload)), loop)
        except RuntimeError:
            pass

    def _notify_state(self, state: str, message: str) -> None:
        if self.on_state is not None:
            try:
                self.on_state(state, message)
            except Exception:
                pass

    def _notify_closed(self, message: str) -> None:
        if self._closed_notified:
            return
        self._closed_notified = True
        self._notify_state("closed", message)

    async def _negotiate_udp(self) -> None:
        try:
            if not await self._send_json({"type": "udp_open"}):
                return
            event = self._udp_offer_event
            if event is None:
                return
            try:
                await asyncio.wait_for(event.wait(), timeout=1.2)
            except asyncio.TimeoutError:
                self.info["transport"] = "tcp"
                return
            offer = self._udp_offer
            if not isinstance(offer, dict):
                self.info["transport"] = "tcp"
                return
            try:
                port = int(offer.get("port") or 0)
                token = bytes.fromhex(str(offer.get("token") or ""))
            except (TypeError, ValueError):
                self.info["transport"] = "tcp"
                return
            if port <= 0 or len(token) != UDP_TOKEN_SIZE or self._udp_ack_event is None:
                self.info["transport"] = "tcp"
                return
            self._udp_token = token
            self._udp_ack_event.clear()
            self._udp_reassembler.clear()
            loop = asyncio.get_running_loop()
            transport, protocol = await loop.create_datagram_endpoint(
                lambda: ClientUdpProtocol(self),
                remote_addr=(self._remote_host, port),
            )
            self._udp_transport = transport
            self._udp_protocol = protocol
            self._send_udp(pack_hello(token))
            try:
                await asyncio.wait_for(self._udp_ack_event.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                self._close_udp_transport()
                self._udp_fallback_reason = "udp_ack_timeout"
                self.info["transport"] = "tcp"
                return
            now = time.monotonic()
            self._udp_active = True
            self._udp_last_rx = now
            self._udp_last_data_at = now
            self._udp_last_ping = 0.0
            self.info["transport"] = "udp"
            self.info["udp_port"] = port
            self._udp_task = asyncio.create_task(self._udp_control_loop())
        except asyncio.CancelledError:
            raise
        except Exception:
            self._close_udp_transport()
            self._udp_fallback_reason = "udp_open_failed"
            self.info["transport"] = "tcp"

    def _send_udp(self, packet: bytes) -> bool:
        transport = self._udp_transport
        if transport is None:
            return False
        try:
            transport.sendto(packet)
            return True
        except Exception:
            return False

    def _close_udp_transport(self) -> None:
        self._udp_active = False
        transport = self._udp_transport
        self._udp_transport = None
        self._udp_protocol = None
        self._udp_token = None
        self._udp_reassembler.clear()
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass

    async def _fallback_to_tcp(self, reason: str) -> None:
        if not self._udp_active and self._udp_transport is None:
            return
        self._udp_fallback_reason = str(reason)
        self._close_udp_transport()
        self.info["transport"] = "tcp"
        self._udp_last_data_at = 0.0
        await self._send_json({"type": "udp_fallback", "reason": str(reason)})
        self._need_keyframe_report = True
        self._request_keyframe_now()

    def _on_udp_datagram(self, data: bytes) -> None:
        if not data or len(data) < 8:
            return
        magic = data[:4]
        token = self._udp_token
        if token is None:
            return
        if magic == UDP_ACK_MAGIC:
            if len(data) >= 12 and data[4:12] == token:
                self._udp_last_rx = time.monotonic()
                if self._udp_ack_event is not None:
                    self._udp_ack_event.set()
            return
        if magic == UDP_PONG_MAGIC:
            parsed = parse_ping(data, UDP_PONG_MAGIC)
            if parsed is None or parsed[0] != token:
                return
            now = time.monotonic()
            self._udp_last_rx = now
            rtt = max(0.0, (now - parsed[1]) * 1000.0)
            if self._udp_rtt_ms > 0:
                self._udp_jitter_ms = self._udp_jitter_ms * 0.9 + abs(rtt - self._udp_rtt_ms) * 0.1
            self._udp_rtt_ms = rtt
            return
        if magic != b"LDU1":
            return
        fragment = parse_fragment(data)
        if fragment is None or fragment.token != token:
            return
        now = time.monotonic()
        self._udp_last_rx = now
        self._udp_last_data_at = now
        completed = self._udp_reassembler.add(fragment, now)
        if completed is None:
            return
        seq, frame, _keyframe = completed
        try:
            codec, frame_seq, width, height, payload = unpack_video_frame(frame)
        except ValueError:
            return
        self._udp_rx_frames += 1
        self._udp_last_frame_at = now
        self._process_video_frame(codec, frame_seq, width, height, payload, len(frame))

    async def _udp_control_loop(self) -> None:
        try:
            while self._udp_active and self._ws is not None:
                await asyncio.sleep(0.02)
                now = time.monotonic()
                token = self._udp_token
                if token is None:
                    return
                if self._udp_last_data_at and now - self._udp_last_data_at > 1.2:
                    await self._fallback_to_tcp("udp_timeout")
                    return
                expired = self._udp_reassembler.expire(now, timeout=0.1, grace=0.1)
                if expired:
                    final_count = 0
                    for seq, _keyframe, missing, count, final in expired:
                        if missing:
                            if self._send_udp(pack_nack(token, seq, missing, count)):
                                self._udp_nacks_sent += 1
                                self._udp_retransmit_requests += 1
                        if final:
                            final_count += 1
                    if final_count:
                        self._udp_lost_frames += final_count
                        self._need_keyframe_report = True
                        self._request_keyframe_now()
                if now - self._udp_last_ping >= 0.5:
                    self._udp_last_ping = now
                    self._send_udp(pack_ping(token, now))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._udp_last_error = repr(exc)
            if self._udp_active:
                await self._fallback_to_tcp("udp_error")

    def _handle_binary(self, raw: bytes) -> None:
        try:
            kind, _seq, sample_rate, channels, payload = unpack_audio_frame(raw)
        except ValueError:
            kind = ""
        if kind == "audio":
            player = self._audio_player
            if player is not None:
                player.play(payload)
            return
        if kind == "mic":
            return
        try:
            transfer_id, chunk = unpack_file_chunk(raw)
        except ValueError:
            transfer_id = None
            chunk = b""
        if transfer_id is not None:
            download = self._downloads.get(transfer_id)
            if download is not None:
                try:
                    download["handle"].write(chunk)
                    download["received"] += len(chunk)
                except Exception as exc:
                    self._notify_file_event("error", {"name": download.get("name", ""), "message": str(exc)})
            return
        try:
            codec, seq, width, height, payload = unpack_video_frame(raw)
        except ValueError:
            return
        self._process_video_frame(codec, seq, width, height, payload, len(raw))

    def _process_video_frame(
        self,
        codec: str,
        seq: int,
        width: int,
        height: int,
        payload: bytes,
        wire_bytes: Optional[int] = None,
    ) -> None:
        self._stats_frames += 1
        self._rx_frames += 1
        self._stats_bytes += len(payload) if wire_bytes is None else int(wire_bytes)
        now = time.monotonic()
        self._last_video_at = now
        self._diag_frame_times.append(now)
        elapsed = now - self._stats_started
        if elapsed >= 1.0:
            fps = self._stats_frames / elapsed
            kbps = self._stats_bytes / elapsed / 1024.0
            self._stats_frames = 0
            self._stats_bytes = 0
            self._stats_started = now
            if self.on_stats is not None:
                try:
                    self.on_stats(round(fps, 1), round(kbps, 1))
                except Exception:
                    pass
        self._last_seq = int(seq)
        if codec != "jpeg":
            if not H264_AVAILABLE:
                return
            self._enqueue_video(codec, seq, width, height, payload)
            return
        # JPEG decode/resize runs on the viewer render worker; the network
        # task only hands the latest payload over.
        if self.on_frame is not None:
            try:
                self.on_frame(payload, width, height, seq)
            except Exception:
                pass

    def _mark_await_keyframe(self) -> None:
        if not self._await_keyframe:
            self._await_keyframe = True
            self._diag_await_count += 1
            self._diag_await_started = time.monotonic()

    def _clear_await_keyframe(self) -> None:
        if self._await_keyframe:
            self._await_keyframe = False
            if self._diag_await_started:
                self._diag_await_total += max(0.0, time.monotonic() - self._diag_await_started)
                self._diag_await_started = 0.0

    def diag_snapshot(self) -> dict:
        now = time.monotonic()
        cutoff = now - 1.0
        times = [item for item in self._diag_frame_times if item >= cutoff]
        gaps = [(times[i] - times[i - 1]) * 1000.0 for i in range(1, len(times))]
        decode = [ms for ts, ms in self._diag_decode_samples if ts >= cutoff]

        def pct(values, ratio):
            if not values:
                return 0.0
            ordered = sorted(values)
            return ordered[min(len(ordered) - 1, int(round((len(ordered) - 1) * ratio)))]

        await_total = self._diag_await_total
        if self._await_keyframe and self._diag_await_started:
            await_total += max(0.0, now - self._diag_await_started)
        input_rtt = list(self._input_rtt_samples)
        return {
            "recv_fps": float(len(times)),
            "recv_gap_p50_ms": round(pct(gaps, 0.50), 2),
            "recv_gap_p95_ms": round(pct(gaps, 0.95), 2),
            "recv_gap_max_ms": round(max(gaps) if gaps else 0.0, 2),
            "decode_p50_ms": round(pct(decode, 0.50), 2),
            "decode_p95_ms": round(pct(decode, 0.95), 2),
            "overflow_count": int(self._decode_overflows),
            "await_keyframe_count": int(self._diag_await_count),
            "await_keyframe_ms": round(await_total * 1000.0, 1),
            "awaiting_keyframe": bool(self._await_keyframe),
            "rx_dropped": int(self._rx_dropped),
            "host_stats": dict(self.host_stats),
            "codec": str(self._codec or ""),
            "requested_fps": int(self.fps),
            "frame_queue": len(self._decode_queue),
            "transport": "udp" if self._udp_active else "tcp",
            "decode_backend": str(self._decode_backend or ""),
            "decode_hw": bool(self._decode_hw),
            "decode_hw_fallback": bool(self._decode_hw_fallback),
            "input_rtt_p50_ms": round(pct(input_rtt, 0.50), 2),
            "input_rtt_p95_ms": round(pct(input_rtt, 0.95), 2),
            "input_sent": int(self._input_sent),
            "input_acks": int(self._input_acks),
            "udp_rtt_ms": round(float(self._udp_rtt_ms), 2),
            "udp_jitter_ms": round(float(self._udp_jitter_ms), 2),
            "udp_loss_rate": round(
                self._udp_lost_frames / float(max(1, self._udp_lost_frames + self._udp_rx_frames)), 4
            ) if self._udp_active else 0.0,
            "udp_nacks_sent": int(self._udp_nacks_sent),
        }

    def _start_decode_worker(self) -> None:
        if self._decode_thread is not None and self._decode_thread.is_alive():
            return
        self._decode_stop.clear()
        self._decode_thread = threading.Thread(target=self._decode_loop, name="LanDeskDecode", daemon=True)
        self._decode_thread.start()

    @staticmethod
    def _is_keyframe_payload(payload: bytes) -> bool:
        if not payload:
            return False
        n = len(payload)
        pos = 0
        found_start_code = False
        while pos + 3 < n:
            if payload[pos:pos + 4] == b"\x00\x00\x00\x01":
                pos += 4
            elif payload[pos:pos + 3] == b"\x00\x00\x01":
                pos += 3
            else:
                pos += 1
                continue
            found_start_code = True
            if pos >= n:
                break
            header = payload[pos]
            if header & 0x80:
                continue
            nal_type = header & 0x1F
            hevc_type = (header >> 1) & 0x3F
            if nal_type == 5 or hevc_type in (16, 17, 18, 19, 20, 21):
                return True
            # Skip to the next start code boundary.
            nxt = payload.find(b"\x00\x00\x01", pos + 1)
            if nxt < 0:
                break
            pos = nxt
        if found_start_code:
            return False
        # AVCC / length-prefixed NAL units.
        pos = 0
        while pos + 4 <= n:
            length = int.from_bytes(payload[pos:pos + 4], "big")
            if length <= 0 or pos + 4 + length > n:
                break
            header = payload[pos + 4]
            nal_type = header & 0x1F
            hevc_type = (header >> 1) & 0x3F
            if nal_type == 5 or hevc_type in (16, 17, 18, 19, 20, 21):
                return True
            pos += 4 + length
        return False

    def _stop_decode_worker(self) -> None:
        self._decode_stop.set()
        with self._decode_cond:
            self._decode_queue.clear()
            self._decode_cond.notify_all()
        thread = self._decode_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        self._decode_thread = None
        try:
            for decoder in self._decoders.values():
                decoder.close()
        except Exception:
            pass
        self._decoders.clear()

    def _request_keyframe_now(self) -> None:
        now = time.monotonic()
        self._need_keyframe_report = True
        if now - self._last_keyframe_request < 0.1:
            return
        self._last_keyframe_request = now
        self._keyframe_requests += 1
        self._send({"type": "keyframe"})
        if self._udp_active and self._udp_token is not None:
            self._send_udp(pack_keyframe_request(self._udp_token))

    def _enqueue_video(self, codec: str, seq: int, width: int, height: int, payload: bytes) -> None:
        is_keyframe = self._is_keyframe_payload(payload)
        with self._decode_cond:
            if self._decode_queue:
                # The decoder is still busy: keep only the newest frame and
                # discard the stale pending one.  A dropped inter frame breaks
                # the reference chain, so wait for the next IDR.
                self._decode_queue.clear()
                self._rx_dropped += 1
                self._diag_dropped_frames += 1
                self._decode_overflows += 1
                self._mark_await_keyframe()
                self._need_keyframe_report = True
                self._request_keyframe_now()
            if self._await_keyframe:
                if not is_keyframe:
                    self._rx_dropped += 1
                    self._diag_dropped_frames += 1
                    return
                self._clear_await_keyframe()
                self._decode_queue.clear()
            self._decode_queue.append((codec, seq, width, height, payload))
            self._decode_cond.notify()

    def _decode_loop(self) -> None:
        while not self._decode_stop.is_set():
            with self._decode_cond:
                while not self._decode_queue and not self._decode_stop.is_set():
                    self._decode_cond.wait(0.2)
                if self._decode_stop.is_set():
                    return
                codec, seq, width, height, payload = self._decode_queue.popleft()
            started = time.perf_counter()
            try:
                decoder = self._decoders.get(codec)
                if decoder is None:
                    decoder = VideoDecoder(codec, hardware=bool(getattr(self, "_hardware", True)))
                    self._decoders[codec] = decoder
                images = decoder.decode_arrays(payload)
                self._decode_backend = str(getattr(decoder, "backend_label", "") or getattr(decoder, "decoder_name", "") or "")
                self._decode_hw = bool(getattr(decoder, "_using_hw", False))
                self._decode_hw_fallback = bool(getattr(decoder, "hw_fallback", False))
                if hasattr(decoder, "consume_resync") and decoder.consume_resync():
                    self._need_keyframe_report = True
                    self._request_keyframe_now()
            except Exception:
                images = []
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self._decode_ms_total += elapsed_ms
            self._decode_samples += 1
            self._diag_decode_samples.append((time.monotonic(), elapsed_ms))
            if codec != "jpeg" and elapsed_ms > max(250.0, 4000.0 / max(1, self.fps)):
                with self._decode_cond:
                    self._decode_queue.clear()
                    self._mark_await_keyframe()
                    self._need_keyframe_report = True
                    self._rx_dropped += 1
                    self._diag_dropped_frames += 1
                    self._decode_overflows += 1
                self._request_keyframe_now()
            for image in images:
                if self._decode_stop.is_set():
                    return
                try:
                    if self.on_image is not None:
                        self.on_image(image, width, height, seq)
                    elif self.on_frame is not None:
                        from PIL import Image
                        import io
                        fmt = getattr(image, "format", "")
                        array = image.array if hasattr(image, "array") else image
                        if getattr(array, "ndim", 0) == 3 and array.shape[2] == 4:
                            array = array[:, :, [2, 1, 0]] if fmt == "bgra" else array[:, :, :3]
                        frame = Image.fromarray(array)
                        buf = io.BytesIO()
                        frame.save(buf, format="JPEG", quality=85)
                        self.on_frame(buf.getvalue(), width, height, seq)
                except Exception:
                    pass

    async def _rx_report_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(0.35)
                now = time.monotonic()
                with self._decode_cond:
                    dropped = self._rx_dropped
                    self._rx_dropped = 0
                samples = max(1, self._decode_samples)
                avg_decode = self._decode_ms_total / samples
                self._decode_ms_total = 0.0
                self._decode_samples = 0
                elapsed = max(0.001, now - self._rx_started)
                need_keyframe = bool(self._need_keyframe_report or self._await_keyframe)
                if (
                    self._codec != "jpeg"
                    and now - max(self._connected_at, self._last_video_at) > 1.0
                    and now - self._last_no_frame_request > 1.0
                ):
                    self._last_no_frame_request = now
                    self._need_keyframe_report = True
                    need_keyframe = True
                    self._request_keyframe_now()
                self._need_keyframe_report = False
                udp_frames = int(self._udp_rx_frames)
                udp_lost = int(self._udp_lost_frames)
                loss_rate = 0.0
                if self._udp_active:
                    total = udp_frames + udp_lost
                    loss_rate = (udp_lost / total) if total > 0 else 0.0
                reorder_total = int(self._udp_reassembler.reorder_events)
                reorder_delta = max(0, reorder_total - self._udp_reorder_reported)
                self._udp_reorder_reported = reorder_total
                report = {
                    "type": "rx_report",
                    "seq": int(self._last_seq),
                    "rx_fps": round(self._rx_frames / elapsed, 1),
                    "decode_ms": round(avg_decode, 2),
                    "dropped": int(dropped),
                    "need_keyframe": need_keyframe,
                    "transport": "udp" if self._udp_active else "tcp",
                    "rtt_ms": round(self._udp_rtt_ms, 2),
                    "loss_rate": round(loss_rate, 4),
                    "jitter_ms": round(self._udp_jitter_ms, 2),
                    "reorder": reorder_delta,
                }
                self._udp_rx_frames = 0
                self._udp_lost_frames = 0
                self._rx_frames = 0
                self._rx_started = now
                await self._send_json(report)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    def _handle_text(self, raw: str) -> None:
        try:
            message = json.loads(raw)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "udp_ready":
            self._udp_offer = dict(message)
            if self._udp_offer_event is not None:
                self._udp_offer_event.set()
            return
        if kind == "udp_unavailable":
            self._udp_offer = None
            if self._udp_offer_event is not None:
                self._udp_offer_event.set()
            self.info["transport"] = "tcp"
            return
        if kind == "clipboard":
            text = message.get("text")
            if isinstance(text, str) and self.on_clipboard is not None:
                try:
                    self.on_clipboard(text[:MAX_CLIPBOARD_LENGTH])
                except Exception:
                    pass
        elif kind == "input_ack":
            sent = message.get("t")
            if isinstance(sent, (int, float)):
                rtt = max(0.0, (time.perf_counter() - float(sent)) * 1000.0)
                if rtt < 5000.0:
                    self._input_rtt_samples.append(rtt)
                    self._input_acks += 1
        elif kind == "toast":
            text = str(message.get("text") or "")
            if text and self.on_toast is not None:
                try:
                    self.on_toast(text)
                except Exception:
                    pass
        elif kind == "fps_changed":
            fps = normalize_fps(message.get("fps"), 0)
            if fps in FPS_OPTIONS:
                self.fps = fps
                self.info["fps"] = fps
        elif kind == "mode_changed":
            mode = normalize_mode(message.get("mode"))
            reason = str(message.get("reason") or "")
            self.info["mode"] = mode
            self.info["mode_reason"] = reason
            if self.on_mode_changed is not None:
                try:
                    self.on_mode_changed(mode, reason)
                except Exception:
                    pass
        elif kind == "error":
            text = str(message.get("message") or "远端返回错误")
            if self.on_toast is not None:
                try:
                    self.on_toast(text)
                except Exception:
                    pass
        elif kind in ("file_accept", "file_received", "file_error"):
            transfer_id = message.get("transfer_id")
            try:
                transfer_id = int(transfer_id)
            except (TypeError, ValueError):
                return
            waiter = self._file_waiters.get(transfer_id)
            if waiter is not None and not waiter.done():
                if kind == "file_error":
                    waiter.set_exception(ConnectionError(str(message.get("message") or "文件传输失败")))
                else:
                    waiter.set_result((kind, message))
        elif kind == "file_batch_done":
            self._notify_file_event(
                "batch_done",
                {
                    "batch_id": str(message.get("batch_id") or ""),
                    "count": int(message.get("count") or 0),
                    "total_size": int(message.get("total_size") or 0),
                },
            )
        elif kind == "file_offer":
            if str(message.get("direction") or "") == "download":
                self._accept_download(message)
        elif kind == "file_end":
            transfer_id = message.get("transfer_id")
            try:
                transfer_id = int(transfer_id)
            except (TypeError, ValueError):
                return
            download = self._downloads.pop(transfer_id, None)
            if download is not None:
                try:
                    download["handle"].close()
                except Exception:
                    pass
                self._notify_file_event("download_done", {"name": download.get("name", ""), "size": download.get("received", 0), "path": str(download.get("path", ""))})
                self._send({"type": "file_received", "transfer_id": transfer_id})
        elif kind == "file_probe_result":
            name = str(message.get("name") or "")
            waiter = self._probe_waiters.pop(name, None)
            if waiter is not None and not waiter.done():
                waiter.set_result(int(message.get("offset") or 0))
        elif kind == "file_list_result":
            if self.on_file_list is not None:
                try:
                    self.on_file_list(message)
                except Exception:
                    pass
        elif kind == "clipboard_image":
            data = message.get("data")
            if isinstance(data, str) and self.on_clipboard_image is not None:
                try:
                    raw = base64.b64decode(data, validate=True)
                    self.on_clipboard_image(raw)
                except Exception:
                    pass
        elif kind == "chat":
            if self.on_chat is not None:
                try:
                    self.on_chat(message)
                except Exception:
                    pass
        elif kind == "annotation":
            if self.on_annotation is not None:
                try:
                    self.on_annotation(message)
                except Exception:
                    pass
        elif kind == "terminal_result":
            if self.on_terminal is not None:
                try:
                    self.on_terminal(message)
                except Exception:
                    pass
        elif kind == "power_result":
            if self.on_power is not None:
                try:
                    self.on_power(message)
                except Exception:
                    pass
        elif kind == "wol_result":
            if self.on_wol is not None:
                try:
                    self.on_wol(message)
                except Exception:
                    pass
        elif kind == "video_changed":
            self.info.update({key: message.get(key) for key in ("codec", "quality", "resolution", "color_mode", "hardware", "bitrate_kbps", "custom_crf") if key in message})
            if self.on_video_changed is not None:
                try:
                    self.on_video_changed(message)
                except Exception:
                    pass
        elif kind == "stats":
            self.host_stats = dict(message)
            encoder_name = str(message.get("encoder_name") or "")
            if encoder_name:
                self.info["encoder_name"] = encoder_name
            if message.get("target_fps"):
                self.info["target_fps"] = message.get("target_fps")
            if message.get("kbps") is not None:
                self.info["host_kbps"] = message.get("kbps")
            if self.on_host_stats is not None:
                try:
                    self.on_host_stats(message)
                except Exception:
                    pass
        elif kind == "cursor_state":
            self.cursor_visible = bool(message.get("visible", True))
            self.cursor_relative = bool(message.get("relative", not self.cursor_visible))
            self.info["cursor_visible"] = self.cursor_visible
            self.info["cursor_relative"] = self.cursor_relative
            if self.on_cursor_state is not None:
                try:
                    self.on_cursor_state(self.cursor_visible, self.cursor_relative)
                except Exception:
                    pass
        elif kind == "game_mode_changed":
            self.game_mode = bool(message.get("enabled"))
            self.gamepad_available = bool(message.get("gamepad_available", self.gamepad_available))
            self.gamepad_backend = str(message.get("gamepad_backend") or self.gamepad_backend)
            self.info.update({key: message.get(key) for key in ("quality", "resolution", "color_mode", "hardware", "bitrate_kbps") if key in message})
            self.info["game_mode"] = self.game_mode
            if self.on_game_mode_changed is not None:
                try:
                    self.on_game_mode_changed(message)
                except Exception:
                    pass
        elif kind == "monitor_changed":
            monitor = int(message.get("monitor") or 0)
            self.info["monitor"] = monitor
            if self.on_monitor_changed is not None:
                try:
                    self.on_monitor_changed(monitor)
                except Exception:
                    pass
        elif kind == "virtual_display_changed":
            if isinstance(message.get("monitors"), list):
                self.host_monitors = list(message["monitors"])
            if isinstance(message.get("status"), dict):
                self.host_virtual_display = dict(message["status"])
            self.host_virtual_message = str(message.get("message") or "")
            self.host_virtual_ok = bool(message.get("ok", True))
            monitor = int(message.get("monitor") or 0)
            self.info["monitor"] = monitor
            if self.on_monitor_changed is not None:
                try:
                    self.on_monitor_changed(monitor)
                except Exception:
                    pass
        elif kind == "audio_changed":
            enabled = bool(message.get("enabled"))
            self._audio_enabled = enabled
            if enabled and self._audio_player is None and AUDIO_AVAILABLE:
                self._audio_player = AudioPlayer()
            elif not enabled and self._audio_player is not None:
                self._audio_player.close()
                self._audio_player = None
            if self.on_audio_changed is not None:
                try:
                    self.on_audio_changed(enabled)
                except Exception:
                    pass
        elif kind == "mic_changed":
            enabled = bool(message.get("enabled"))
            self._mic_enabled = enabled
            if enabled and self._mic_worker is None and AUDIO_AVAILABLE:
                self._mic_worker = MicCaptureWorker(self._on_mic_packet)
                self._mic_worker.start()
            elif not enabled and self._mic_worker is not None:
                self._mic_worker.stop()
                self._mic_worker = None
            if self.on_mic_changed is not None:
                try:
                    self.on_mic_changed(enabled)
                except Exception:
                    pass
        elif kind == "pong":
            sent = message.get("t")
            if isinstance(sent, (int, float)):
                self._latency_ms = max(0.0, (time.time() - float(sent)) * 1000.0)
                if self.on_latency is not None:
                    try:
                        self.on_latency(self._latency_ms)
                    except Exception:
                        pass
        elif kind == "approval_pending":
            text = str(message.get("message") or "等待被控端批准连接")
            if self.on_approval_pending is not None:
                try:
                    self.on_approval_pending(text)
                except Exception:
                    pass

    def _accept_download(self, message: dict) -> None:
        try:
            transfer_id = int(message.get("transfer_id"))
        except (TypeError, ValueError):
            return
        name = str(message.get("name") or "download.bin")
        safe_name = Path(name).name or "download.bin"
        size = int(message.get("size") or 0)
        root = receive_dir()
        target = root / safe_name
        offset = 0
        if target.exists():
            try:
                existing = target.stat().st_size
            except OSError:
                existing = 0
            if 0 < existing < size:
                offset = existing
            else:
                stem, dot, suffix = safe_name.rpartition(".")
                if not dot or len(suffix) > 16:
                    stem, suffix = safe_name, ""
                index = 1
                while True:
                    candidate = root / f"{stem} ({index}){('.' + suffix) if suffix else ''}"
                    if not candidate.exists():
                        target = candidate
                        break
                    index += 1
        try:
            handle = open(target, "ab" if offset else "wb")
        except OSError as exc:
            self._notify_file_event("error", {"name": safe_name, "message": f"无法保存下载文件：{exc}"})
            return
        self._downloads[transfer_id] = {"handle": handle, "name": safe_name, "path": target, "received": offset, "size": size}
        self._notify_file_event("download_started", {"name": safe_name, "size": size, "path": str(target), "offset": offset})
        self._send({"type": "file_accept", "transfer_id": transfer_id, "offset": offset})

    def _notify_file_event(self, event: str, payload: dict) -> None:
        if self.on_file_event is not None:
            try:
                self.on_file_event(event, payload)
            except Exception:
                pass

    async def _send_json(self, payload: dict) -> bool:
        ws = self._ws
        lock = self._send_lock
        if ws is None or lock is None:
            return False
        try:
            async with lock:
                await ws.send(json.dumps(payload, ensure_ascii=False))
            return True
        except Exception:
            return False

    def _send(self, payload: dict) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        try:
            asyncio.run_coroutine_threadsafe(self._send_json(payload), loop)
        except RuntimeError:
            pass

    def set_display_size(self, width: int, height: int, fullscreen: bool = False) -> None:
        try:
            size = (max(1, int(width)), max(1, int(height)), bool(fullscreen))
        except (TypeError, ValueError):
            return
        if size == self._display_size:
            return
        self._display_size = size
        self._display_size_pending = size
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        try:
            loop.call_soon_threadsafe(self._schedule_display_size_flush)
        except RuntimeError:
            pass

    def _schedule_display_size_flush(self) -> None:
        if self._display_size_timer is not None:
            return
        loop = self._loop
        if loop is None:
            return
        try:
            self._display_size_timer = loop.call_later(0.08, self._flush_display_size)
        except RuntimeError:
            self._display_size_timer = None

    def _flush_display_size(self) -> None:
        self._display_size_timer = None
        size = self._display_size_pending
        self._display_size_pending = None
        if size is None:
            return
        width, height, fullscreen = size
        payload = {
            "type": "display_size",
            "width": int(width),
            "height": int(height),
            "fullscreen": bool(fullscreen),
        }
        try:
            asyncio.ensure_future(self._send_json(payload), loop=self._loop)
        except Exception:
            pass

    def set_fps(self, fps: int) -> bool:
        value = normalize_fps(fps, 0)
        if value not in FPS_OPTIONS:
            return False
        self.fps = value
        if isinstance(self.info, dict):
            self.info["fps"] = value
        self._send({"type": "set_fps", "fps": value})
        return True

    def _queue_mouse_move(self, payload: dict) -> None:
        payload = dict(payload)
        payload["t"] = time.perf_counter()
        self._input_sent += 1
        self._pending_mouse = payload
        if self._mouse_flush_scheduled:
            return
        loop = self._loop
        if loop is None or not loop.is_running():
            self._mouse_flush_scheduled = False
            return
        self._mouse_flush_scheduled = True
        try:
            # Flush on the next event-loop tick: bursts coalesce to the latest
            # position without any artificial delay.
            loop.call_soon_threadsafe(self._flush_pending_mouse)
        except RuntimeError:
            self._mouse_flush_scheduled = False

    def _flush_pending_mouse(self) -> None:
        self._mouse_flush_scheduled = False
        payload = self._pending_mouse
        self._pending_mouse = None
        if payload is not None and self._loop is not None:
            try:
                asyncio.ensure_future(self._send_json(payload), loop=self._loop)
            except Exception:
                pass

    def _input_message(self, payload: dict) -> dict:
        payload = dict(payload)
        payload["t"] = time.perf_counter()
        self._input_sent += 1
        return payload

    def send_mouse_move(self, nx: float, ny: float) -> None:
        self._queue_mouse_move({"type": "mouse", "action": "move", "x": round(clamp01(nx), 5), "y": round(clamp01(ny), 5)})

    def send_mouse_move_relative(self, dx: float, dy: float) -> None:
        self._queue_mouse_move({"type": "mouse", "action": "move", "relative": True, "dx": round(float(dx), 3), "dy": round(float(dy), 3)})

    def send_mouse_button(self, action: str, button: str, nx: float, ny: float) -> None:
        self._send(
            self._input_message(
                {
                    "type": "mouse",
                    "action": action,
                    "button": button,
                    "x": round(clamp01(nx), 5),
                    "y": round(clamp01(ny), 5),
                }
            )
        )

    def send_mouse_button_relative(self, action: str, button: str) -> None:
        self._send(self._input_message({"type": "mouse", "action": action, "button": button, "relative": True}))

    def set_game_mode(self, enabled: bool) -> None:
        self.game_mode = bool(enabled)
        self._send({"type": "set_game_mode", "enabled": self.game_mode})

    def send_gamepad(self, buttons: dict, axes: dict) -> None:
        self._send({"type": "gamepad", "buttons": dict(buttons), "axes": dict(axes)})

    def send_wheel(self, delta: int) -> None:
        self._send(self._input_message({"type": "wheel", "delta": int(delta)}))

    def send_key(self, action: str, key: str) -> None:
        self._send(self._input_message({"type": "key", "action": action, "key": key}))

    def send_combo(self, keys: list[str]) -> None:
        self._send(self._input_message({"type": "combo", "keys": list(keys)}))

    def send_text(self, text: str) -> None:
        if text:
            self._send(self._input_message({"type": "text", "text": text[:MAX_TEXT_LENGTH]}))

    def send_clipboard(self, text: str) -> None:
        if text:
            self._send({"type": "clipboard", "text": text[:MAX_CLIPBOARD_LENGTH]})

    def send_clipboard_image(self, data: bytes) -> None:
        if data:
            self._send({"type": "clipboard_image", "data": base64.b64encode(data).decode("ascii")})

    def set_video(self, **kwargs) -> None:
        payload = {"type": "set_video"}
        for key in ("codec", "quality", "resolution", "color_mode", "hardware", "bitrate_kbps", "custom_crf"):
            if key in kwargs:
                payload[key] = kwargs[key]
        self._send(payload)

    def set_monitor(self, monitor: int) -> None:
        self._monitor = max(0, int(monitor))
        self._send({"type": "set_monitor", "monitor": self._monitor})

    def set_virtual_display(self, enabled: bool, resolution: Optional[str] = None,
                            refresh: Optional[int] = None) -> None:
        payload = {"type": "set_virtual_display", "enabled": bool(enabled)}
        if resolution:
            payload["resolution"] = str(resolution)
        if refresh:
            payload["refresh"] = int(refresh)
        self._send(payload)

    def set_audio(self, enabled: bool) -> None:
        self._audio_enabled = bool(enabled)
        self._send({"type": "set_audio", "enabled": self._audio_enabled})

    def set_mic(self, enabled: bool) -> None:
        self._mic_enabled = bool(enabled)
        self._send({"type": "set_mic", "enabled": self._mic_enabled})

    def send_chat(self, text: str) -> None:
        if text:
            self._send({"type": "chat", "text": text[:4000]})

    def send_annotation(self, data) -> None:
        if isinstance(data, list):
            data = {"points": data, "color": "#ff3b30"}
        self._send({"type": "annotation", "data": data})

    def send_terminal(self, command: str, request_id: object = None, timeout: float = 30.0) -> None:
        if command:
            self._send({"type": "terminal", "command": command, "request_id": request_id, "timeout": timeout})

    def send_power(self, action: str, delay: int = 0) -> None:
        self._send({"type": "power", "action": action, "delay": delay})

    def send_wol(self, mac: str = "", broadcast: str = "255.255.255.255") -> None:
        self._send({"type": "wol", "mac": mac, "broadcast": broadcast})

    def download_file(self, path: str, offset: int = 0) -> bool:
        if not self.is_connected:
            return False
        transfer_id = self._alloc_transfer_id()
        self._send({"type": "file_download_request", "transfer_id": transfer_id, "path": path, "offset": offset})
        return True

    def list_files(self, path: str = "") -> None:
        self._send({"type": "file_list", "path": path})

    async def _probe_file(self, name: str) -> int:
        waiter = asyncio.get_running_loop().create_future()
        self._probe_waiters[name] = waiter
        ok = await self._send_json({"type": "file_probe", "name": name})
        if not ok:
            self._probe_waiters.pop(name, None)
            return 0
        try:
            return int(await asyncio.wait_for(waiter, timeout=5.0))
        except Exception:
            return 0
        finally:
            self._probe_waiters.pop(name, None)

    async def _send_bytes(self, data: bytes) -> bool:
        ws = self._ws
        lock = self._send_lock
        if ws is None or lock is None:
            return False
        try:
            async with lock:
                await ws.send(data)
            return True
        except Exception:
            return False

    def _alloc_transfer_id(self) -> int:
        while True:
            transfer_id = self._next_transfer_id
            self._next_transfer_id = (self._next_transfer_id + 1) & 0xFFFFFFFF
            if self._next_transfer_id == 0:
                self._next_transfer_id = 1
            if transfer_id not in self._file_waiters:
                return transfer_id

    def send_files(self, paths: list[str]) -> bool:
        if not self.is_connected:
            self._notify_file_event("error", {"name": "", "message": "尚未连接远端"})
            return False
        if self._file_sending:
            self._notify_file_event("error", {"name": "", "message": "正在发送文件，请稍候"})
            return False
        loop = self._loop
        if loop is None or not loop.is_running():
            self._notify_file_event("error", {"name": "", "message": "连接尚未就绪"})
            return False
        self._file_sending = True
        try:
            self._file_task = asyncio.run_coroutine_threadsafe(self._send_files_async(list(paths)), loop)
        except RuntimeError:
            self._file_sending = False
            self._notify_file_event("error", {"name": "", "message": "连接已断开"})
            return False
        return True

    async def _send_files_async(self, paths: list[str]) -> None:
        try:
            files = await asyncio.to_thread(_collect_files, paths)
            if not files:
                self._notify_file_event("error", {"name": "", "message": "没有可发送的文件"})
                return
            batch_id = secrets.token_hex(8)
            total = len(files)
            sent_count = 0
            for index, (file_path, rel_name) in enumerate(files, start=1):
                try:
                    size = file_path.stat().st_size
                except OSError as exc:
                    self._notify_file_event("error", {"name": rel_name, "message": f"无法读取文件：{exc}"})
                    continue
                self._notify_file_event(
                    "started", {"name": rel_name, "size": size, "index": index, "total": total}
                )
                transfer_id = self._alloc_transfer_id()
                waiter = asyncio.get_running_loop().create_future()
                self._file_waiters[transfer_id] = waiter
                try:
                    offset = await self._probe_file(rel_name)
                    if offset > size:
                        offset = 0
                    ok = await self._send_json(
                        {
                            "type": "file_offer",
                            "transfer_id": transfer_id,
                            "name": rel_name,
                            "size": size,
                            "offset": offset,
                            "batch_id": batch_id,
                        }
                    )
                    if not ok:
                        raise ConnectionError("连接已断开")
                    kind, _ = await asyncio.wait_for(waiter, timeout=15.0)
                    if kind != "file_accept":
                        raise ConnectionError("远端未接受文件")
                    sent = offset
                    last_emit = time.monotonic()
                    with open(file_path, "rb") as handle:
                        if offset:
                            handle.seek(offset)
                        while True:
                            chunk = await asyncio.to_thread(handle.read, FILE_CHUNK_SIZE)
                            if not chunk:
                                break
                            ok = await self._send_bytes(pack_file_chunk(transfer_id, chunk))
                            if not ok:
                                raise ConnectionError("连接已断开")
                            sent += len(chunk)
                            now = time.monotonic()
                            if now - last_emit >= 0.15:
                                last_emit = now
                                self._notify_file_event(
                                    "progress",
                                    {
                                        "name": rel_name,
                                        "sent": sent,
                                        "size": size,
                                        "index": index,
                                        "total": total,
                                    },
                                )
                    waiter = asyncio.get_running_loop().create_future()
                    self._file_waiters[transfer_id] = waiter
                    ok = await self._send_json({"type": "file_end", "transfer_id": transfer_id})
                    if not ok:
                        raise ConnectionError("连接已断开")
                    kind, _ = await asyncio.wait_for(waiter, timeout=60.0)
                    if kind != "file_received":
                        raise ConnectionError("远端未确认接收")
                    sent_count += 1
                    self._notify_file_event(
                        "done", {"name": rel_name, "size": sent, "index": index, "total": total}
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._notify_file_event(
                        "error", {"name": rel_name, "message": str(exc) or "发送失败"}
                    )
                    try:
                        await self._send_json({"type": "file_cancel", "transfer_id": transfer_id})
                    except Exception:
                        pass
                    if not self.is_connected:
                        break
                finally:
                    self._file_waiters.pop(transfer_id, None)
            if sent_count:
                ok = await self._send_json({"type": "file_batch_end", "batch_id": batch_id})
                if not ok:
                    self._notify_file_event("error", {"name": "", "message": "连接已断开"})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._notify_file_event("error", {"name": "", "message": str(exc) or "发送失败"})
        finally:
            self._file_sending = False
            self._file_task = None
