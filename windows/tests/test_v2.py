"""Tests for LanDesk v2 features: security, codecs, permissions, files, audio, recording."""

import asyncio
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="landesk_v2_test_"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PIL import Image
from websockets.asyncio.client import connect

from landesk_core import host_server as host_module
from landesk_core.client import RemoteClient
from landesk_core.config import receive_dir
from landesk_core.host_server import HostServer
from landesk_core.protocol import (
    CODECS,
    DEFAULT_PERMISSIONS,
    MAX_FRAME_SIZE,
    normalize_codec,
    normalize_color_mode,
    normalize_permissions,
    normalize_quality,
    normalize_resolution,
    pack_audio_frame,
    pack_mic_frame,
    pack_video_frame,
    unpack_audio_frame,
    unpack_video_frame,
)
from landesk_core.security import (
    AuditLog,
    SessionRecorder,
    generate_totp_secret,
    make_connection_uri,
    make_qr_png,
    totp_code,
    verify_password,
    verify_totp,
)
from landesk_core.video import VideoDecoder, VideoEncoder


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def make_frame(width: int = 160, height: int = 90) -> np.ndarray:
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    frame[:, :, 0] = 180
    frame[:, :, 1] = 90
    frame[:, :, 2] = 40
    return frame


class FakeRawCapturer:
    max_width = None

    def __init__(self):
        self.frame = make_frame()
        self.monitor = 0
        self.target_width = None
        self.watermark = ""
        self.calls = 0

    def set_monitor(self, index):
        self.monitor = index

    def set_target_width(self, width):
        self.target_width = width

    def set_watermark(self, text):
        self.watermark = text

    def capture_raw(self):
        self.calls += 1
        return self.frame, self.frame.shape[1], self.frame.shape[0]

    def capture(self):
        self.calls += 1
        buf = io.BytesIO()
        Image.fromarray(self.frame).save(buf, format="JPEG", quality=70)
        return buf.getvalue(), self.frame.shape[1], self.frame.shape[0]


class FakeInjector:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def _add(self, *args):
        with self.lock:
            self.calls.append(args)

    def snapshot(self):
        with self.lock:
            return list(self.calls)

    def move(self, nx, ny):
        self._add("move", nx, ny)
        return True

    def move_relative(self, dx, dy):
        self._add("move_relative", dx, dy)
        return True

    def button(self, action, button="left", nx=None, ny=None):
        self._add("button", action, button, nx, ny)
        return True

    def wheel(self, delta):
        self._add("wheel", delta)
        return True

    def key(self, action, name):
        self._add("key", action, name)
        return True

    def combo(self, keys):
        self._add("combo", tuple(keys))
        return True

    def text(self, value):
        self._add("text", value)
        return True

    def release_all(self):
        self._add("release_all")

    def set_monitor_rect(self, rect):
        self._add("monitor_rect", rect)


class ProtocolV2Tests(unittest.TestCase):
    def test_video_frame_roundtrip_all_codecs(self):
        for codec in CODECS:
            payload = b"payload-" + codec.encode()
            packed = pack_video_frame(codec, 12, 640, 360, payload)
            out_codec, seq, width, height, out = unpack_video_frame(packed)
            self.assertEqual((out_codec, seq, width, height, out), (codec, 12, 640, 360, payload))

    def test_audio_frame_roundtrip(self):
        packed = pack_audio_frame(7, 48000, 2, b"opus")
        kind, seq, rate, channels, payload = unpack_audio_frame(packed)
        self.assertEqual((kind, seq, rate, channels, payload), ("audio", 7, 48000, 2, b"opus"))
        mic = pack_mic_frame(8, 48000, 1, b"mic")
        kind, seq, rate, channels, payload = unpack_audio_frame(mic)
        self.assertEqual((kind, seq, rate, channels, payload), ("mic", 8, 48000, 1, b"mic"))

    def test_custom_quality_and_ipv6_uri(self):
        from landesk_core.protocol import quality_bitrate_kbps, quality_crf
        self.assertEqual(normalize_quality("custom"), "custom")
        self.assertEqual(quality_crf("custom", 18), 18)
        self.assertEqual(quality_crf("custom", 99), 40)
        self.assertEqual(quality_bitrate_kbps("custom"), 0)
        uri = make_connection_uri("2408:8207:1234::1", 8765, "pw", tls=True)
        self.assertEqual(uri, "landesk+tls://[2408:8207:1234::1]:8765?password=pw")

    def test_normalizers(self):
        self.assertEqual(normalize_codec("HEVC"), "hevc")
        self.assertEqual(normalize_codec("bad"), "h264")
        self.assertEqual(normalize_quality("ultra"), "ultra")
        self.assertEqual(normalize_resolution("1080p"), "1080p")
        self.assertEqual(normalize_color_mode("444"), "444")
        perms = normalize_permissions({"input": False, "chat": False})
        self.assertFalse(perms["input"])
        self.assertFalse(perms["chat"])
        self.assertTrue(perms["files"])
        self.assertEqual(set(perms), set(DEFAULT_PERMISSIONS))


class SecurityTests(unittest.TestCase):
    def test_totp_and_password(self):
        secret = generate_totp_secret()
        code = totp_code(secret)
        self.assertEqual(len(code), 6)
        self.assertTrue(verify_totp(secret, code))
        self.assertFalse(verify_totp(secret, "000000" if code != "000000" else "111111"))
        self.assertTrue(verify_password("", "nonce", {}))
        self.assertTrue(verify_password("pw", "nonce", {"password": "pw"}))
        self.assertFalse(verify_password("pw", "nonce", {"password": "bad"}))
        import hashlib
        response = hashlib.sha256(b"nonce:pw").hexdigest()
        self.assertTrue(verify_password("pw", "nonce", {"response": response}))

    def test_uri_qr_audit_recorder(self):
        uri = make_connection_uri("192.168.1.5", 8765, "pw", tls=True)
        self.assertEqual(uri, "landesk+tls://192.168.1.5:8765?password=pw")
        with tempfile.TemporaryDirectory() as tmp:
            qr = make_qr_png(uri, Path(tmp) / "qr.png")
            self.assertIsNotNone(qr)
            self.assertTrue(Path(qr).exists())
            audit = AuditLog(Path(tmp) / "audit.jsonl")
            audit.write("test", value=1)
            self.assertEqual(audit.tail(1)[0]["event"], "test")
            path = Path(tmp) / "rec.mp4"
            recorder = SessionRecorder(path, 160, 90, fps=15)
            for _ in range(5):
                recorder.add_frame(make_frame())
                time.sleep(0.01)
            error = recorder.close()
            self.assertIsNone(error)
            self.assertGreater(recorder.frames, 0)
            self.assertTrue(path.exists())


class VideoCodecTests(unittest.TestCase):
    def test_all_codecs_and_color_modes(self):
        frame = make_frame(160, 90)
        for codec in ("h264", "hevc", "av1"):
            for color in ("420", "444"):
                encoder = VideoEncoder(160, 90, fps=30, codec=codec, hardware=False, color_mode=color)
                payload, keyframe = encoder.encode(frame)
                self.assertTrue(payload)
                self.assertTrue(keyframe)
                decoder = VideoDecoder(codec)
                images = decoder.decode(payload)
                self.assertEqual(len(images), 1, f"{codec}/{color}")
                self.assertEqual(images[0].size, (160, 90))

    def test_gop_is_about_one_second(self):
        frame = make_frame(160, 90)
        encoder = VideoEncoder(160, 90, fps=30, codec="h264", hardware=False)
        second_key = None
        for index in range(40):
            payload, keyframe = encoder.encode(frame)
            self.assertTrue(payload)
            if index == 0:
                self.assertTrue(keyframe)
            elif keyframe and second_key is None:
                second_key = index
                break
        self.assertIsNotNone(second_key)
        self.assertLessEqual(second_key, 31)

    def test_force_keyframe_reopens_encoder(self):
        frame = make_frame(160, 90)
        encoder = VideoEncoder(160, 90, fps=30, codec="h264", hardware=False)
        first, key1 = encoder.encode(frame)
        second, key2 = encoder.encode(frame)
        self.assertTrue(first)
        self.assertTrue(key1)
        encoder.force_keyframe()
        third, key3 = encoder.encode(frame)
        self.assertTrue(third)
        self.assertTrue(key3)


class FakeGamepad:
    available = True
    backend = "fake"

    def __init__(self):
        self.updates = []
        self.released = 0

    def update(self, buttons, axes):
        self.updates.append((buttons, axes))

    def release_all(self):
        self.released += 1


class HostV2Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.receive_root = self.root / "receive"
        self.receive_root.mkdir()
        self.file_root = self.root / "files"
        self.file_root.mkdir()
        self.port = free_port()
        self.capturer = FakeRawCapturer()
        self.injector = FakeInjector()
        self.server = None
        self.sockets = []
        self.chat_events = []
        self.annotation_events = []
        self.terminal_events = []
        self.power_events = []
        self.approval_requests = []
        self.approval_mode = "approve"

    async def asyncTearDown(self):
        for ws in self.sockets:
            try:
                await ws.close()
            except Exception:
                pass
        if self.server is not None:
            self.server.stop()
        self.tmpdir.cleanup()

    def start_server(self, **overrides):
        config = {
            "port": self.port,
            "allow_control": True,
            "host_name": "V2-PC",
            "file_roots": [str(self.file_root)],
            "permissions": dict(DEFAULT_PERMISSIONS),
        }
        bind_host = overrides.pop("bind_host", "127.0.0.1")
        config.update(overrides)
        self.server = HostServer(
            config,
            on_chat=lambda payload: self.chat_events.append(payload),
            on_annotation=lambda payload: self.annotation_events.append(payload),
            on_terminal=lambda payload: self.terminal_events.append(payload),
            on_power=lambda payload: self.power_events.append(payload),
            on_approval_request=self._on_approval,
            injector=self.injector,
            capturer=self.capturer,
            enable_discovery=False,
            bind_host=bind_host,
            receive_root=self.receive_root,
        )
        self.server.start()
        return self.server

    def _on_approval(self, req):
        self.approval_requests.append(req)
        approved = self.approval_mode == "approve"
        threading.Timer(0.1, lambda: self.server.resolve_approval(req["client_id"], approved)).start()

    async def connect_raw(self, mode="control", name="Raw", extra=None, password=None, totp=None):
        ws = await connect(f"ws://127.0.0.1:{self.port}/", max_size=MAX_FRAME_SIZE)
        self.sockets.append(ws)
        challenge = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
        self.assertEqual(challenge["type"], "challenge")
        auth = {"type": "auth", "role": "controller", "mode": mode, "name": name}
        if password is not None:
            auth["password"] = password
        if totp is not None:
            auth["totp"] = totp
        if extra:
            auth.update(extra)
        await ws.send(json.dumps(auth))
        while True:
            response = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
            if response.get("type") != "approval_pending":
                break
        return ws, response

    async def recv_type(self, ws, kind, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw = await asyncio.wait_for(ws.recv(), timeout=max(0.1, deadline - time.monotonic()))
            if isinstance(raw, str):
                msg = json.loads(raw)
                if msg.get("type") == kind:
                    return msg
        raise AssertionError(f"did not receive {kind}")

    async def test_game_mode_cursor_state_and_gamepad(self):
        self.start_server()
        fake_gamepad = FakeGamepad()
        self.server._gamepad = fake_gamepad
        ws, response = await self.connect_raw(mode="control")
        self.assertEqual(response["type"], "hello_ok")
        self.assertIn("cursor_visible", response)
        self.assertIn("cursor_relative", response)
        self.assertTrue(response["gamepad_available"])
        await ws.send(json.dumps({"type": "set_game_mode", "enabled": True}))
        changed = await self.recv_type(ws, "game_mode_changed")
        self.assertTrue(changed["enabled"])
        self.assertEqual(changed["quality"], "ultra")
        self.assertEqual(changed["resolution"], "native")
        self.assertEqual(changed["color_mode"], "444")
        self.assertTrue(changed["low_latency"])
        await ws.send(json.dumps({"type": "mouse", "action": "move", "relative": True, "dx": 12, "dy": -7}))
        await ws.send(json.dumps({"type": "gamepad", "buttons": {"a": True}, "axes": {"lx": 0.5, "ly": -0.25}}))
        await asyncio.sleep(0.15)
        self.assertIn(("move_relative", 12.0, -7.0), self.injector.snapshot())
        self.assertTrue(fake_gamepad.updates)
        self.assertEqual(fake_gamepad.updates[-1][0].get("a"), True)
        cursor = await self.recv_type(ws, "cursor_state", timeout=2.0)
        self.assertIn("visible", cursor)
        self.assertIn("relative", cursor)
        await ws.send(json.dumps({"type": "set_game_mode", "enabled": False}))
        changed = await self.recv_type(ws, "game_mode_changed")
        self.assertFalse(changed["enabled"])
        self.assertEqual(changed["quality"], "high")
        self.assertGreaterEqual(fake_gamepad.released, 1)

    async def test_password_and_totp_auth(self):
        secret = generate_totp_secret()
        self.start_server(password="secret", totp_secret=secret)
        ws, response = await self.connect_raw(password="wrong")
        self.assertEqual(response["type"], "error")
        self.assertEqual(response["code"], "bad_password")
        ws, response = await self.connect_raw(password="secret", totp="000000")
        self.assertEqual(response["type"], "error")
        self.assertEqual(response["code"], "bad_totp")
        ws, response = await self.connect_raw(password="secret", totp=totp_code(secret))
        self.assertEqual(response["type"], "hello_ok")

    async def test_approval_approve_and_deny(self):
        self.start_server(require_approval=True)
        ws, response = await self.connect_raw(mode="view")
        self.assertEqual(response["type"], "hello_ok")
        self.assertEqual(len(self.approval_requests), 1)
        self.approval_mode = "deny"
        ws2, response2 = await self.connect_raw(mode="view")
        self.assertEqual(response2["type"], "error")
        self.assertEqual(response2["code"], "approval_denied")

    async def test_permissions_deny_and_restore(self):
        perms = dict(DEFAULT_PERMISSIONS)
        perms.update({"input": False, "chat": False, "terminal": False, "power": False, "files": False})
        self.start_server(permissions=perms)
        ws, response = await self.connect_raw(mode="control")
        self.assertEqual(response["type"], "hello_ok")
        await ws.send(json.dumps({"type": "mouse", "action": "move", "x": 0.5, "y": 0.5}))
        await ws.send(json.dumps({"type": "chat", "text": "hello"}))
        await ws.send(json.dumps({"type": "terminal", "command": "echo hi", "request_id": 1}))
        await ws.send(json.dumps({"type": "power", "action": "invalid"}))
        await ws.send(json.dumps({"type": "file_offer", "transfer_id": 1, "name": "a.txt", "size": 3}))
        await asyncio.sleep(0.3)
        self.assertFalse([call for call in self.injector.snapshot() if call[0] != "monitor_rect"])
        self.assertEqual(self.chat_events, [])
        self.assertEqual(self.terminal_events, [])
        self.assertEqual(self.power_events, [])
        self.server.set_permissions(DEFAULT_PERMISSIONS)
        await ws.send(json.dumps({"type": "mouse", "action": "move", "x": 0.25, "y": 0.75}))
        await asyncio.sleep(0.2)
        self.assertIn(("move", 0.25, 0.75), self.injector.snapshot())

    async def test_multi_control(self):
        self.start_server()
        ws1, r1 = await self.connect_raw(mode="control", name="One")
        self.assertEqual(r1["mode"], "control")
        ws2, r2 = await self.connect_raw(mode="control", name="Two")
        self.assertEqual(r2["mode"], "view")
        self.server.set_allow_multi_control(True)
        ws3, r3 = await self.connect_raw(mode="control", name="Three")
        self.assertEqual(r3["mode"], "control")
        await ws3.send(json.dumps({"type": "mouse", "action": "move", "x": 0.1, "y": 0.2}))
        await asyncio.sleep(0.2)
        self.assertIn(("move", 0.1, 0.2), self.injector.snapshot())

    async def test_chat_annotation_terminal_power_wol(self):
        self.start_server()
        ws, response = await self.connect_raw(mode="control")
        self.assertEqual(response["type"], "hello_ok")
        await ws.send(json.dumps({"type": "chat", "text": "hi host"}))
        await ws.send(json.dumps({"type": "annotation", "data": {"points": [[0.1, 0.1], [0.2, 0.2]]}}))
        await ws.send(json.dumps({"type": "terminal", "command": "echo v2-ok", "request_id": 9}))
        await ws.send(json.dumps({"type": "power", "action": "invalid"}))
        await ws.send(json.dumps({"type": "wol", "mac": "AA:BB:CC:DD:EE:FF"}))
        terminal = await self.recv_type(ws, "terminal_result")
        power = await self.recv_type(ws, "power_result")
        wol = await self.recv_type(ws, "wol_result")
        self.assertIn("v2-ok", terminal.get("output", ""))
        self.assertFalse(power.get("ok"))
        self.assertTrue(wol.get("ok"))
        self.assertEqual(self.chat_events[0]["text"], "hi host")
        self.assertEqual(self.annotation_events[0]["data"]["points"][0], [0.1, 0.1])
        self.assertEqual(self.terminal_events[0]["command"], "echo v2-ok")
        self.assertEqual(self.power_events[0]["action"], "invalid")

    async def test_file_list_download_and_resume(self):
        source = self.file_root / "sample.bin"
        data = bytes(range(256)) * 400
        source.write_bytes(data)
        self.start_server()
        import landesk_core.client as client_module
        original_receive_dir = client_module.receive_dir
        client_module.receive_dir = lambda: self.receive_root
        self.addCleanup(lambda: setattr(client_module, "receive_dir", original_receive_dir))
        received = []
        download_done = threading.Event()
        file_list = []
        client = RemoteClient(
            on_file_event=lambda event, payload: (received.append((event, payload)), download_done.set() if event == "download_done" else None),
            on_file_list=lambda payload: file_list.append(payload),
        )
        info = client.connect("127.0.0.1", self.port, "control", "DL", timeout=10)
        self.assertEqual(info["type"] if "type" in info else "hello_ok", "hello_ok")
        client.list_files(str(self.file_root))
        deadline = time.monotonic() + 3
        while not file_list and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(file_list)
        self.assertIn("sample.bin", [entry["name"] for entry in file_list[0]["entries"]])
        target = self.receive_root / "sample.bin"
        if target.exists():
            target.unlink()
        self.assertTrue(client.download_file(str(source)))
        self.assertTrue(download_done.wait(8))
        self.assertEqual(target.read_bytes(), data)
        # Resume: leave a partial file and download again.
        partial = data[:1000]
        target.write_bytes(partial)
        download_done.clear()
        self.assertTrue(client.download_file(str(source)))
        self.assertTrue(download_done.wait(8))
        self.assertEqual(target.read_bytes(), data)
        client.disconnect()

    async def test_clipboard_image_and_audio_mic_messages(self):
        self.start_server()
        recorded = []
        original_set = host_module.set_clipboard_image
        host_module.set_clipboard_image = lambda raw: recorded.append(raw) or True
        try:
            ws, response = await self.connect_raw(mode="control")
            self.assertEqual(response["type"], "hello_ok")
            await ws.send(json.dumps({"type": "clipboard_image", "data": "aGVsbG8="}))
            await asyncio.sleep(0.2)
            self.assertEqual(recorded, [b"hello"])
            await ws.send(json.dumps({"type": "set_audio", "enabled": True}))
            audio = await self.recv_type(ws, "audio_changed")
            self.assertIn("enabled", audio)
            await ws.send(json.dumps({"type": "set_mic", "enabled": True}))
            mic = await self.recv_type(ws, "mic_changed")
            self.assertIn("enabled", mic)
        finally:
            host_module.set_clipboard_image = original_set

    async def test_recording_and_video_settings(self):
        self.start_server()
        ws, response = await self.connect_raw(mode="control", extra={"codec": "h264", "quality": "high", "resolution": "720p", "color_mode": "444", "hardware": False})
        self.assertEqual(response["type"], "hello_ok")
        self.assertEqual(response["codec"], "h264")
        self.assertEqual(response["resolution"], "720p")
        self.assertEqual(response["color_mode"], "444")
        path = self.server.start_recording(self.root / "session.mp4")
        self.assertIsNotNone(path)
        await asyncio.sleep(0.8)
        error = self.server.stop_recording()
        self.assertIsNone(error)
        self.assertTrue(Path(path).exists())
        self.assertGreater(Path(path).stat().st_size, 0)
        await ws.send(json.dumps({"type": "set_video", "codec": "hevc", "quality": "medium", "color_mode": "420"}))
        changed = await self.recv_type(ws, "video_changed")
        self.assertEqual(changed["codec"], "hevc")
        self.assertEqual(changed["quality"], "medium")
        await ws.send(json.dumps({"type": "set_monitor", "monitor": 0}))
        monitor = await self.recv_type(ws, "monitor_changed")
        self.assertEqual(monitor["monitor"], 0)

    async def test_custom_quality_video_settings(self):
        self.start_server()
        ws, response = await self.connect_raw(mode="control", extra={"codec": "h264", "quality": "custom", "custom_crf": 18, "bitrate_kbps": 0, "resolution": "720p", "color_mode": "444", "hardware": False})
        self.assertEqual(response["type"], "hello_ok")
        self.assertEqual(response["quality_preset"], "custom")
        self.assertEqual(response["custom_crf"], 18)
        await ws.send(json.dumps({"type": "set_video", "quality": "custom", "custom_crf": 22, "bitrate_kbps": 2500}))
        changed = await self.recv_type(ws, "video_changed")
        self.assertEqual(changed["quality"], "custom")
        self.assertEqual(changed["custom_crf"], 22)
        self.assertEqual(changed["bitrate_kbps"], 2500)

    async def test_ipv6_dual_stack_connection(self):
        probe = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        try:
            probe.bind(("::1", 0))
        except OSError:
            probe.close()
            self.skipTest("IPv6 loopback unavailable")
        probe.close()
        from landesk_core import edition as E
        self.start_server(bind_host="0.0.0.0")
        if not E.SUPPORTS_PUBLIC_IPV6:
            self.assertEqual(len(self.server._servers), 1)
            client = RemoteClient()
            with self.assertRaises(Exception):
                client.connect("::1", self.port, "view", "IPv6Test", timeout=5)
            client.disconnect()
            return
        self.assertEqual(len(self.server._servers), 2)
        frames = []
        client = RemoteClient(on_frame=lambda *args: frames.append(args))
        info = client.connect("::1", self.port, "view", "IPv6Test", timeout=15)
        self.assertTrue(info.get("ipv6"))
        self.assertFalse(info.get("encrypted"))
        deadline = time.monotonic() + 3
        while not frames and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(frames)
        client.disconnect()

    async def test_upload_resume(self):
        import hashlib
        self.start_server()
        ws, response = await self.connect_raw(mode="control")
        self.assertEqual(response["type"], "hello_ok")
        client_id = response["client_id"]
        data = bytes(range(256)) * 50
        name = "resume.bin"
        key = hashlib.sha1(name.encode("utf-8")).hexdigest()[:16]
        tmp_dir = self.receive_root / ".landesk_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        part = tmp_dir / f"resume_{client_id}_{key}.part"
        part.write_bytes(data[:400])
        await ws.send(json.dumps({"type": "file_offer", "transfer_id": 77, "name": name, "size": len(data), "offset": 400}))
        accepted = await self.recv_type(ws, "file_accept")
        self.assertEqual(accepted["offset"], 400)
        from landesk_core.protocol import pack_file_chunk
        await ws.send(pack_file_chunk(77, data[400:]))
        await ws.send(json.dumps({"type": "file_end", "transfer_id": 77}))
        received = await self.recv_type(ws, "file_received")
        self.assertEqual(received["size"], len(data))
        self.assertEqual((self.receive_root / name).read_bytes(), data)

    async def test_audio_and_mic_binary_flow(self):
        import landesk_core.client as client_module

        class FakeHostAudioWorker:
            def __init__(self, on_packet, loopback=True, bitrate=64000):
                self.on_packet = on_packet
                self.started = False
                self.stopped = False
                self.loopback = loopback

            def start(self):
                self.started = True

            def stop(self):
                self.stopped = True

        class FakeHostPlayer:
            def __init__(self):
                self.played = []

            def play(self, payload):
                self.played.append(payload)

            def close(self):
                pass

        class FakeClientAudioPlayer:
            def __init__(self):
                self.played = []

            def play(self, payload):
                self.played.append(payload)

            def close(self):
                pass

        class FakeMicWorker:
            def __init__(self, on_packet, bitrate=48000):
                self.on_packet = on_packet
                self.started = False
                self.stopped = False

            def start(self):
                self.started = True

            def stop(self):
                self.stopped = True

        originals = (
            host_module.AUDIO_AVAILABLE,
            host_module.AudioCaptureWorker,
            host_module.AudioPlayer,
            client_module.AUDIO_AVAILABLE,
            client_module.AudioPlayer,
            client_module.MicCaptureWorker,
        )
        host_module.AUDIO_AVAILABLE = True
        host_module.AudioCaptureWorker = FakeHostAudioWorker
        host_module.AudioPlayer = FakeHostPlayer
        client_module.AUDIO_AVAILABLE = True
        client_module.AudioPlayer = FakeClientAudioPlayer
        client_module.MicCaptureWorker = FakeMicWorker
        try:
            self.start_server()
            client = RemoteClient()
            info = client.connect("127.0.0.1", self.port, "control", "Audio", timeout=10, audio=True, mic=True)
            self.assertTrue(info.get("audio"))
            self.assertTrue(info.get("mic"))
            deadline = time.monotonic() + 3
            while self.server._audio_worker is None and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertIsNotNone(self.server._audio_worker)
            self.assertTrue(self.server._audio_worker.started)
            self.assertIsNotNone(self.server._mic_player)
            self.assertIsNotNone(client._audio_player)
            self.assertIsNotNone(client._mic_worker)
            self.assertTrue(client._mic_worker.started)
            # Host -> client audio
            self.server._audio_worker.on_packet(b"host-audio", 48000, 2)
            deadline = time.monotonic() + 3
            while not client._audio_player.played and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual(client._audio_player.played, [b"host-audio"])
            # Client -> host mic
            client._mic_worker.on_packet(b"client-mic", 48000, 2)
            deadline = time.monotonic() + 3
            while not self.server._mic_player.played and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual(self.server._mic_player.played, [b"client-mic"])
            client.disconnect()
            deadline = time.monotonic() + 3
            while self.server._audio_worker is not None and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertIsNone(self.server._audio_worker)
        finally:
            (
                host_module.AUDIO_AVAILABLE,
                host_module.AudioCaptureWorker,
                host_module.AudioPlayer,
                client_module.AUDIO_AVAILABLE,
                client_module.AudioPlayer,
                client_module.MicCaptureWorker,
            ) = originals

    async def test_web_client_http(self):
        import urllib.request
        web_port = free_port()
        self.start_server(web_client=True, web_port=web_port)
        self.assertTrue(self.server.web_client_running)
        with urllib.request.urlopen(f"http://127.0.0.1:{web_port}/", timeout=3) as response:
            body = response.read().decode("utf-8")
            self.assertIn("蓝桌网页控制端", body)
            self.assertIn("WebSocket", body)
            self.assertIn("cursor:none", body)
            self.assertIn("粘贴地址", body)
        with urllib.request.urlopen(f"http://127.0.0.1:{web_port}/health", timeout=3) as response:
            health = json.loads(response.read().decode("utf-8"))
            self.assertTrue(health["web"])
        self.server.set_web_client(False)
        self.assertFalse(self.server.web_client_running)

    async def test_tls_fingerprint(self):
        self.port = free_port()
        self.start_server(tls=True)
        fingerprint = self.server.cert_fingerprint
        self.assertTrue(fingerprint)
        frames = []
        client = RemoteClient(on_frame=lambda *args: frames.append(args))
        info = client.connect("127.0.0.1", self.port, "view", "TLS", timeout=15, tls=True, fingerprint=fingerprint)
        self.assertTrue(info.get("tls"))
        time.sleep(0.4)
        self.assertTrue(frames)
        client.disconnect()
        bad = RemoteClient()
        with self.assertRaises(ConnectionError):
            bad.connect("127.0.0.1", self.port, "view", "BadTLS", timeout=10, tls=True, fingerprint="00" * 32)


if __name__ == "__main__":
    unittest.main(verbosity=2)
