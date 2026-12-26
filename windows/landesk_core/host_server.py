"""Host (controlled side) server: connection handshake, frame streaming, input injection."""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from .capture import CaptureWorker, ScreenCapturer, encode_jpeg_rgb
from .config import host_name as default_host_name, receive_dir
from .discovery import DiscoveryResponder
from .input_win import InputInjector
from .protocol import (
    APP_NAME,
    AUTH_TIMEOUT,
    DEFAULT_FPS,
    DISCOVERY_PORT,
    FPS_OPTIONS,
    MAX_CLIPBOARD_LENGTH,
    MAX_FRAME_SIZE,
    MAX_TEXT_LENGTH,
    VERSION,
    clamp01,
    normalize_fps,
    normalize_mode,
    pack_frame,
    pack_h264_frame,
    unpack_file_chunk,
)
from .video import H264_AVAILABLE, H264Encoder
from .winapi import get_clipboard_text, get_cursor_pos, get_virtual_screen_rect, set_clipboard_text

_INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN_NAMES = {
    "con", "prn", "aux", "nul",
    *{f"com{i}" for i in range(1, 10)},
    *{f"lpt{i}" for i in range(1, 10)},
}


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
    reason: str = ""
    fps: int = DEFAULT_FPS
    codec: str = "jpeg"
    needs_keyframe: bool = False
    frames_dropped: int = 0
    connected_at: float = field(default_factory=time.time)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    frame_event: asyncio.Event = field(default_factory=asyncio.Event)
    latest_frame: Optional[bytes] = None
    frame_queue: Optional[asyncio.Queue] = None
    sender_task: Optional[asyncio.Task] = None
    bytes_sent: int = 0
    last_denied_toast: float = 0.0


class HostServer:
    def __init__(
        self,
        config: dict,
        on_clients_changed: Optional[Callable[[list[dict]], None]] = None,
        on_status: Optional[Callable[[dict], None]] = None,
        on_file_received: Optional[Callable[[dict], None]] = None,
        on_file_batch: Optional[Callable[[dict], None]] = None,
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
        self._injector = injector or InputInjector()
        default_capturer = capturer is None
        self._capturer = capturer or ScreenCapturer(quality=90, subsampling=2)
        self._bind_host = bind_host
        self._receive_root = Path(receive_root) if receive_root is not None else receive_dir()
        self._receive_root.mkdir(parents=True, exist_ok=True)
        self._h264_lock = threading.Lock()
        self._h264_encoder = None
        self._h264_available = H264_AVAILABLE
        raw_encoder = self._encode_raw_frame if hasattr(self._capturer, "capture_raw") else None
        self._capture_worker = CaptureWorker(self._capturer, self._on_capture_frame, fps=float(self.fps), raw_encoder=raw_encoder)
        self._quality = 90 if default_capturer else 100
        self._quality_lock = threading.Lock()
        self._last_quality_change = time.monotonic()
        self._discovery = DiscoveryResponder(self._discovery_info, port=discovery_port) if enable_discovery else None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._server = None
        self._clients: dict[int, ClientSession] = {}
        self._clients_snapshot: list[dict] = []
        self._controller_id: Optional[int] = None
        self._next_client_id = 1
        self._stats_task: Optional[asyncio.Task] = None
        self._clipboard_task: Optional[asyncio.Task] = None
        self._last_stats_time = time.monotonic()
        self._last_clipboard = ""
        self._file_transfers: dict[int, dict] = {}
        self._file_batches: dict[str, dict[str, str]] = {}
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

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def target_fps(self) -> int:
        clients = list(self._clients.values())
        if clients:
            return max(client.fps for client in clients)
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
        self._adjust_quality(-10, 0.5)

    def _note_healthy(self) -> None:
        self._adjust_quality(10, 2.0)

    def set_allow_control(self, allow: bool) -> None:
        with self._config_lock:
            self._config["allow_control"] = bool(allow)
        if not allow:
            self._schedule(self._enforce_view_only())

    def get_clients(self) -> list[dict]:
        return [dict(item) for item in self._clients_snapshot]

    # --------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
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
        self._server = await serve(
            self._handle_connection,
            self._bind_host,
            port,
            max_size=MAX_FRAME_SIZE,
            compression=None,
            write_limit=2 * 1024 * 1024,
            ping_interval=20,
            ping_timeout=20,
        )
        self._running = True
        self._last_stats_time = time.monotonic()
        try:
            self._last_clipboard = (await asyncio.to_thread(get_clipboard_text))[:MAX_CLIPBOARD_LENGTH]
        except Exception:
            self._last_clipboard = ""
        self._capture_worker.start()
        if self._discovery is not None:
            self._discovery.start()
        self._stats_task = asyncio.create_task(self._stats_loop())
        self._clipboard_task = asyncio.create_task(self._clipboard_loop())
        self._ready.set()

    async def _stop_async(self) -> None:
        self._running = False
        if self._stats_task is not None:
            self._stats_task.cancel()
            self._stats_task = None
        if self._clipboard_task is not None:
            self._clipboard_task.cancel()
            self._clipboard_task = None
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=2.0)
            except Exception:
                pass
            self._server = None
        for client in list(self._clients.values()):
            await self._close_client(client, 1001, "host stopped")
        self._clients.clear()
        self._controller_id = None
        self._abort_all_file_transfers()
        self._file_batches.clear()
        self._publish_clients()
        self._capture_worker.stop()
        if self._discovery is not None:
            self._discovery.stop()
        self._injector.release_all()

    async def _shutdown_async(self) -> None:
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=1.0)
            except Exception:
                pass
            self._server = None
        for client in list(self._clients.values()):
            if client.sender_task is not None:
                client.sender_task.cancel()
        self._clients.clear()
        self._abort_all_file_transfers()
        self._file_batches.clear()
        self._capture_worker.stop()
        if self._discovery is not None:
            self._discovery.stop()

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
        }

    # ------------------------------------------------------------- connections
    async def _handle_connection(self, websocket) -> None:
        try:
            remote_ip = websocket.remote_address[0]
        except Exception:
            remote_ip = "?"
        try:
            await websocket.send(json.dumps({"type": "challenge", "app": APP_NAME, "version": VERSION}))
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

        requested_mode = normalize_mode(message.get("mode"))
        client_name = _sanitize_name(message.get("name"))
        requested_fps = normalize_fps(message.get("fps"), DEFAULT_FPS)
        requested_codec = "h264" if str(message.get("codec") or "").lower() == "h264" and self._h264_available else "jpeg"
        client_id = self._next_client_id
        self._next_client_id += 1
        reason = ""
        if requested_mode == "control":
            if not self.allow_control:
                mode = "view"
                reason = "被控端已关闭控制权限"
            elif self._controller_id is not None:
                mode = "view"
                reason = "已有其他控制端正在操作"
            else:
                mode = "control"
                self._controller_id = client_id
        else:
            mode = "view"

        client = ClientSession(
            id=client_id,
            websocket=websocket,
            name=client_name,
            ip=remote_ip,
            requested_mode=requested_mode,
            mode=mode,
            reason=reason,
            fps=requested_fps,
            codec=requested_codec,
            needs_keyframe=(requested_codec == "h264"),
        )
        self._clients[client_id] = client
        self._publish_clients()
        self._apply_capture_fps()
        self._capture_worker.set_active(True)
        if requested_codec == "h264":
            with self._h264_lock:
                if self._h264_encoder is not None:
                    self._h264_encoder.force_keyframe()

        vx, vy, vw, vh = get_virtual_screen_rect()
        max_width = getattr(self._capturer, "max_width", None)
        scale = min(1.0, max_width / float(vw or 1)) if max_width else 1.0
        frame_w = max(1, round(vw * scale))
        frame_h = max(1, round(vh * scale))
        cx, cy = get_cursor_pos()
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
            "target_fps": self.target_fps,
            "quality": self.quality,
            "allow_control": self.allow_control,
            "version": VERSION,
            "cursor_x": round(clamp01((cx - vx) / float(vw or 1)), 5),
            "cursor_y": round(clamp01((cy - vy) / float(vh or 1)), 5),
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
                    await self._handle_file_chunk(client, raw)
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
                if client.codec == "h264":
                    queue = client.frame_queue
                    if queue is None:
                        continue
                    while not queue.empty():
                        frame = queue.get_nowait()
                        started = time.monotonic()
                        async with client.send_lock:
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
                async with client.send_lock:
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
        if client.sender_task is not None:
            client.sender_task.cancel()
            client.sender_task = None
        if self._controller_id == client.id:
            self._controller_id = None
            self._injector.release_all()
        self._abort_client_transfers(client.id)
        try:
            await asyncio.wait_for(client.websocket.close(), timeout=0.5)
        except Exception:
            pass
        self._publish_clients()
        self._apply_capture_fps()
        if not self._clients:
            self._capture_worker.set_active(False)
            self._adjust_quality(100, 0.0)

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
        want_h264 = any(client.codec == "h264" for client in clients)
        want_jpeg = any(client.codec != "h264" for client in clients)
        outputs = []
        if want_h264:
            try:
                with self._h264_lock:
                    if self._h264_encoder is None or self._h264_encoder.width != width or self._h264_encoder.height != height:
                        self._h264_encoder = H264Encoder(width, height, fps=self.target_fps)
                    payload, keyframe = self._h264_encoder.encode(frame)
                if payload:
                    outputs.append(("h264", payload, width, height, seq, keyframe))
            except Exception:
                self._h264_available = False
                for client in clients:
                    if client.codec == "h264":
                        client.codec = "jpeg"
                        client.needs_keyframe = False
                want_jpeg = True
        if want_jpeg:
            try:
                jpeg = encode_jpeg_rgb(frame, quality=self.quality, subsampling=2)
                outputs.append(("jpeg", jpeg, width, height, seq, False))
            except Exception:
                pass
        return outputs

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
        if codec == "h264":
            frame = pack_h264_frame(seq, width, height, payload)
        else:
            frame = pack_frame(seq, width, height, payload)
        try:
            loop.call_soon_threadsafe(self._distribute_frame, codec, frame, bool(keyframe))
        except RuntimeError:
            pass

    def _distribute_frame(self, codec: str, frame: bytes, keyframe: bool) -> None:
        for client in list(self._clients.values()):
            if client.codec != codec:
                continue
            if codec == "h264":
                if client.needs_keyframe and not keyframe:
                    continue
                if keyframe:
                    client.needs_keyframe = False
                queue = client.frame_queue
                if queue is None:
                    queue = asyncio.Queue(maxsize=16)
                    client.frame_queue = queue
                if queue.full():
                    while not queue.empty():
                        try:
                            queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                    client.needs_keyframe = True
                    client.frames_dropped += 1
                    with self._h264_lock:
                        if self._h264_encoder is not None:
                            self._h264_encoder.force_keyframe()
                    continue
                queue.put_nowait(frame)
                client.frame_event.set()
                continue
            if client.frame_event.is_set():
                client.frames_dropped += 1
            client.latest_frame = frame
            client.frame_event.set()

    async def _stats_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(1.0)
                now = time.monotonic()
                elapsed = max(0.001, now - self._last_stats_time)
                self._last_stats_time = now
                clients = list(self._clients.values())
                total_bytes = sum(client.bytes_sent for client in clients)
                for client in clients:
                    client.bytes_sent = 0
                kbps = round(total_bytes / elapsed / 1024.0, 1)
                fps = round(self._capture_worker.fps, 1)
                target_fps = self.target_fps
                quality = self.quality
                stats = {
                    "type": "stats",
                    "fps": fps,
                    "target_fps": target_fps,
                    "quality": quality,
                    "kbps": kbps,
                    "clients": len(clients),
                }
                for client in clients:
                    try:
                        await self._send_json(client, stats)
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
                    }
                )
        except asyncio.CancelledError:
            raise

    # ------------------------------------------------------------------- input
    async def _handle_message(self, client: ClientSession, raw: str) -> None:
        try:
            message = json.loads(raw)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "set_fps":
            fps = normalize_fps(message.get("fps"), 0)
            if fps in FPS_OPTIONS:
                client.fps = fps
                self._apply_capture_fps()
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
            requested = "h264" if str(message.get("codec") or "").lower() == "h264" and self._h264_available else "jpeg"
            client.codec = requested
            client.needs_keyframe = requested == "h264"
            if client.frame_queue is not None:
                while not client.frame_queue.empty():
                    try:
                        client.frame_queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
            if requested == "h264":
                with self._h264_lock:
                    if self._h264_encoder is not None:
                        self._h264_encoder.force_keyframe()
            self._publish_clients()
            try:
                await self._send_json(client, {"type": "codec_changed", "codec": requested})
            except Exception:
                pass
            return
        if kind == "keyframe":
            client.needs_keyframe = True
            if client.frame_queue is not None:
                while not client.frame_queue.empty():
                    try:
                        client.frame_queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
            with self._h264_lock:
                if self._h264_encoder is not None:
                    self._h264_encoder.force_keyframe()
            return
        if kind == "ping":
            try:
                await self._send_json(client, {"type": "pong"})
            except Exception:
                pass
            return
        if kind in ("file_offer", "file_end", "file_cancel", "file_batch_end"):
            if client.mode != "control" or self._controller_id != client.id or not self.allow_control:
                now = time.monotonic()
                if now - client.last_denied_toast > 2.0:
                    client.last_denied_toast = now
                    await self._safe_toast(client, "当前为仅观看模式，无法操作远端")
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
            return
        if kind not in ("mouse", "wheel", "key", "combo", "text", "clipboard"):
            return
        if client.mode != "control" or self._controller_id != client.id or not self.allow_control:
            now = time.monotonic()
            if now - client.last_denied_toast > 2.0:
                client.last_denied_toast = now
                await self._safe_toast(client, "当前为仅观看模式，无法操作远端")
            return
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
                    self._injector.move(clamp01(message.get("x")), clamp01(message.get("y")))
                elif action in ("down", "up", "click", "tap"):
                    button = str(message.get("button") or "left").lower()
                    x = message.get("x")
                    y = message.get("y")
                    nx = clamp01(x) if x is not None else None
                    ny = clamp01(y) if y is not None else None
                    self._injector.button(action, button, nx, ny)
            elif kind == "wheel":
                try:
                    delta = int(message.get("delta", 0))
                except (TypeError, ValueError):
                    delta = 0
                self._injector.wheel(delta)
            elif kind == "key":
                action = str(message.get("action") or "tap").lower()
                if action in ("down", "up", "tap", "click"):
                    self._injector.key(action, message.get("key"))
            elif kind == "combo":
                keys = message.get("keys")
                if isinstance(keys, list):
                    self._injector.combo(keys)
            elif kind == "text":
                text = message.get("text")
                if isinstance(text, str):
                    self._injector.text(text[:MAX_TEXT_LENGTH])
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

    async def _clipboard_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(0.5)
                try:
                    text = (await asyncio.to_thread(get_clipboard_text))[:MAX_CLIPBOARD_LENGTH]
                except Exception:
                    continue
                if text == self._last_clipboard:
                    continue
                self._last_clipboard = text
                if not text:
                    continue
                await self._broadcast_clipboard(text)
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
        tmp_dir = self._receive_root / ".landesk_tmp"
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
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
            "received": 0,
            "batch_id": batch_id,
        }
        try:
            await self._send_json(client, {"type": "file_accept", "transfer_id": transfer_id})
        except Exception:
            self._abort_file_transfer(transfer_id)

    async def _handle_file_chunk(self, client: ClientSession, raw: bytes) -> None:
        try:
            transfer_id, data = unpack_file_chunk(raw)
        except ValueError:
            return
        transfer = self._file_transfers.get(transfer_id)
        if transfer is None or transfer["client_id"] != client.id:
            return
        if client.mode != "control" or self._controller_id != client.id or not self.allow_control:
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
