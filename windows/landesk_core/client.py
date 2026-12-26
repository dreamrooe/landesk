"""Controller-side WebSocket client used by the Windows viewer."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, InvalidURI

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
    normalize_fps,
    normalize_mode,
    pack_file_chunk,
    unpack_frame,
    unpack_video_frame,
)
from .video import H264_AVAILABLE, H264Decoder


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, ConnectionRefusedError):
        return "连接被拒绝：请确认对方已开启被控，且 IP 和端口正确"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "连接超时：请检查两台设备是否在同一局域网，以及防火墙是否放行"
    if isinstance(exc, socket.gaierror):
        return "无法解析主机地址，请检查 IP 地址是否正确"
    if isinstance(exc, InvalidURI):
        return "地址格式不正确，请检查 IP 和端口"
    if isinstance(exc, InvalidStatus):
        return "远端服务响应异常，请确认对方是 LanDesk 被控端"
    if isinstance(exc, ConnectionClosed):
        return "连接已断开"
    if isinstance(exc, ConnectionError):
        return str(exc) or "连接失败"
    if isinstance(exc, OSError):
        code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
        if code == 10061:
            return "连接被拒绝：请确认对方已开启被控，且 IP 和端口正确"
        if code == 10060:
            return "连接超时：请检查两台设备是否在同一局域网，以及防火墙是否放行"
        if code in (10051, 10065, 10064):
            return "网络不可达：请检查局域网连接和 IP 地址"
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
    ):
        self.on_frame = on_frame
        self.on_image = on_image
        self.on_state = on_state
        self.on_stats = on_stats
        self.on_clipboard = on_clipboard
        self.on_toast = on_toast
        self.on_mode_changed = on_mode_changed
        self.on_file_event = on_file_event
        self.info: dict = {}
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
        self._h264_decoder = None
        self._codec = "jpeg"
        self.fps = DEFAULT_FPS

    @property
    def is_connected(self) -> bool:
        return self._ws is not None

    def connect(self, host: str, port: int, mode: str, name: str, timeout: float = 10.0, fps: int = DEFAULT_FPS) -> dict:
        if self._thread and self._thread.is_alive():
            raise ConnectionError("已有连接正在进行")
        host = host.strip()
        if not host:
            raise ConnectionError("请输入电脑的 IP 地址")
        try:
            port = int(port)
        except (TypeError, ValueError):
            raise ConnectionError("端口必须是数字")
        if not (1 <= port <= 65535):
            raise ConnectionError("端口范围应为 1-65535")
        mode = normalize_mode(mode)
        fps = normalize_fps(fps, DEFAULT_FPS)
        self.fps = fps
        self._closing = False
        self._closed_notified = False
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
        uri = f"ws://{host}:{port}/"
        try:
            async with connect(
                uri,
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
                challenge_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                if not isinstance(challenge_raw, str):
                    raise ConnectionError("远端响应异常")
                challenge = json.loads(challenge_raw)
                if not isinstance(challenge, dict) or challenge.get("type") != "challenge":
                    raise ConnectionError("远端响应异常")
                auth = {
                    "type": "auth",
                    "role": "controller",
                    "mode": mode,
                    "name": name,
                    "fps": fps,
                    "codec": "h264" if H264_AVAILABLE else "jpeg",
                    "app": APP_NAME,
                    "version": VERSION,
                }
                await ws.send(json.dumps(auth, ensure_ascii=False))
                response_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                if not isinstance(response_raw, str):
                    raise ConnectionError("远端响应异常")
                response = json.loads(response_raw)
                if not isinstance(response, dict):
                    raise ConnectionError("远端响应异常")
                if response.get("type") == "error":
                    raise ConnectionError(str(response.get("message") or "连接被拒绝"))
                if response.get("type") != "hello_ok":
                    raise ConnectionError("远端响应异常")
                self.info = response
                self._codec = str(response.get("codec") or "jpeg")
                self._stats_frames = 0
                self._stats_bytes = 0
                self._stats_started = time.monotonic()
                if self._result_future is not None and not self._result_future.done():
                    self._result_future.set_result(response)
                self._notify_state("connected", str(response.get("host_name") or host))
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
            if self._file_task is not None:
                self._file_task.cancel()
                self._file_task = None
            for waiter in list(self._file_waiters.values()):
                if not waiter.done():
                    waiter.set_exception(ConnectionError("连接已断开"))
            self._file_waiters.clear()
            self._file_sending = False
            if self._result_future is not None and self._result_future.done() and self._result_future.exception() is None:
                self._notify_closed("已断开连接" if self._closing else "与远端的连接已断开")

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

    def _handle_binary(self, raw: bytes) -> None:
        try:
            codec, seq, width, height, payload = unpack_video_frame(raw)
        except ValueError:
            return
        self._stats_frames += 1
        self._stats_bytes += len(raw)
        now = time.monotonic()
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
        if codec == "h264":
            if not H264_AVAILABLE:
                return
            try:
                if self._h264_decoder is None:
                    self._h264_decoder = H264Decoder()
                images = self._h264_decoder.decode(payload)
            except Exception:
                images = []
            for image in images:
                if self.on_image is not None:
                    try:
                        self.on_image(image, width, height, seq)
                    except Exception:
                        pass
                elif self.on_frame is not None:
                    try:
                        import io
                        buf = io.BytesIO()
                        image.save(buf, format="JPEG", quality=85)
                        self.on_frame(buf.getvalue(), width, height, seq)
                    except Exception:
                        pass
            return
        if self.on_frame is not None:
            try:
                self.on_frame(payload, width, height, seq)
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
        if kind == "clipboard":
            text = message.get("text")
            if isinstance(text, str) and self.on_clipboard is not None:
                try:
                    self.on_clipboard(text[:MAX_CLIPBOARD_LENGTH])
                except Exception:
                    pass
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

    def set_fps(self, fps: int) -> bool:
        value = normalize_fps(fps, 0)
        if value not in FPS_OPTIONS:
            return False
        self.fps = value
        if isinstance(self.info, dict):
            self.info["fps"] = value
        self._send({"type": "set_fps", "fps": value})
        return True

    def send_mouse_move(self, nx: float, ny: float) -> None:
        self._send({"type": "mouse", "action": "move", "x": round(clamp01(nx), 5), "y": round(clamp01(ny), 5)})

    def send_mouse_button(self, action: str, button: str, nx: float, ny: float) -> None:
        self._send(
            {
                "type": "mouse",
                "action": action,
                "button": button,
                "x": round(clamp01(nx), 5),
                "y": round(clamp01(ny), 5),
            }
        )

    def send_wheel(self, delta: int) -> None:
        self._send({"type": "wheel", "delta": int(delta)})

    def send_key(self, action: str, key: str) -> None:
        self._send({"type": "key", "action": action, "key": key})

    def send_combo(self, keys: list[str]) -> None:
        self._send({"type": "combo", "keys": list(keys)})

    def send_text(self, text: str) -> None:
        if text:
            self._send({"type": "text", "text": text[:MAX_TEXT_LENGTH]})

    def send_clipboard(self, text: str) -> None:
        if text:
            self._send({"type": "clipboard", "text": text[:MAX_CLIPBOARD_LENGTH]})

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
                    ok = await self._send_json(
                        {
                            "type": "file_offer",
                            "transfer_id": transfer_id,
                            "name": rel_name,
                            "size": size,
                            "batch_id": batch_id,
                        }
                    )
                    if not ok:
                        raise ConnectionError("连接已断开")
                    kind, _ = await asyncio.wait_for(waiter, timeout=15.0)
                    if kind != "file_accept":
                        raise ConnectionError("远端未接受文件")
                    sent = 0
                    last_emit = time.monotonic()
                    with open(file_path, "rb") as handle:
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
