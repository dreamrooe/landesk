import asyncio
import io
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from websockets.asyncio.client import connect

from landesk_core.capture import ScreenCapturer
from landesk_core.client import RemoteClient
from landesk_core.host_server import HostServer
from landesk_core.protocol import (
    DEFAULT_FPS,
    FILE_CHUNK_SIZE,
    FPS_OPTIONS,
    FRAME_HEADER,
    MAX_FRAME_SIZE,
    clamp01,
    make_auth_response,
    normalize_fps,
    normalize_key,
    normalize_mode,
    pack_file_chunk,
    pack_frame,
    tk_keysym_to_key,
    unpack_file_chunk,
    unpack_frame,
)
from landesk_core.winapi import get_cursor_pos, get_virtual_screen_rect, set_dpi_awareness


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def make_jpeg(width: int = 320, height: int = 180) -> bytes:
    image = Image.new("RGB", (width, height), (20, 40, 80))
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=70)
    return buf.getvalue()


class FakeCapturer:
    max_width = None

    def __init__(self):
        self.jpeg = make_jpeg()
        self.calls = 0

    def capture(self):
        self.calls += 1
        return self.jpeg, 320, 180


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


class ProtocolTests(unittest.TestCase):
    def test_frame_roundtrip(self):
        jpeg = b"\xff\xd8hello\xff\xd9"
        packed = pack_frame(7, 1600, 900, jpeg)
        self.assertEqual(len(packed), FRAME_HEADER.size + len(jpeg))
        seq, width, height, out = unpack_frame(packed)
        self.assertEqual((seq, width, height, out), (7, 1600, 900, jpeg))

    def test_frame_rejects_bad_data(self):
        with self.assertRaises(ValueError):
            unpack_frame(b"short")
        with self.assertRaises(ValueError):
            unpack_frame(pack_frame(1, 2, 3, b"x")[:8] + b"bad!" + b"x")

    def test_file_chunk_roundtrip(self):
        data = b"hello file" * 100
        packed = pack_file_chunk(42, data)
        transfer_id, out = unpack_file_chunk(packed)
        self.assertEqual((transfer_id, out), (42, data))
        with self.assertRaises(ValueError):
            unpack_file_chunk(b"short")
        with self.assertRaises(ValueError):
            unpack_file_chunk(b"BAD!" + packed[4:])

    def test_auth_response_is_stable(self):
        self.assertEqual(make_auth_response("abc", "123456"), make_auth_response("abc", "123456"))
        self.assertNotEqual(make_auth_response("abc", "123456"), make_auth_response("abd", "123456"))
        self.assertEqual(len(make_auth_response("abc", "123456")), 64)

    def test_key_mapping(self):
        self.assertEqual(normalize_key("Return"), "enter")
        self.assertEqual(normalize_key("ctrl"), "ctrl")
        self.assertEqual(normalize_key("Win"), "win")
        self.assertIsNone(normalize_key("not-a-key"))
        self.assertEqual(tk_keysym_to_key("Return"), "enter")
        self.assertEqual(tk_keysym_to_key("A"), "a")
        self.assertEqual(tk_keysym_to_key("question"), "slash")
        self.assertEqual(tk_keysym_to_key("Control_L"), "lctrl")
        self.assertIsNone(tk_keysym_to_key("U4E2D"))

    def test_fps_options(self):
        self.assertEqual(FPS_OPTIONS, (60, 90, 120, 144, 165, 180, 240))
        self.assertEqual(DEFAULT_FPS, 120)
        self.assertEqual(normalize_fps(144), 144)
        self.assertEqual(normalize_fps(59), 120)
        self.assertEqual(normalize_fps("240"), 240)
        self.assertEqual(normalize_fps(True), 120)

    def test_clamp_and_mode(self):
        self.assertEqual(clamp01(-1), 0.0)
        self.assertEqual(clamp01(2), 1.0)
        self.assertEqual(clamp01("bad"), 0.5)
        self.assertEqual(normalize_mode("CONTROL"), "control")
        self.assertEqual(normalize_mode("view"), "view")
        self.assertEqual(normalize_mode("other"), "view")


class HostServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.port = free_port()
        self.injector = FakeInjector()
        self.capturer = FakeCapturer()
        self.clients_events = []
        self.status_events = []
        self.file_events = []
        self.file_batches = []
        self.tmpdir = tempfile.TemporaryDirectory()
        self.receive_root = Path(self.tmpdir.name)
        self.config = {
            "port": self.port,
            "allow_control": True,
            "host_name": "TEST-PC",
        }
        self.server = HostServer(
            self.config,
            on_clients_changed=lambda snapshot: self.clients_events.append(snapshot),
            on_status=lambda status: self.status_events.append(status),
            on_file_received=lambda info: self.file_events.append(info),
            on_file_batch=lambda summary: self.file_batches.append(summary),
            injector=self.injector,
            capturer=self.capturer,
            enable_discovery=False,
            bind_host="127.0.0.1",
            receive_root=self.receive_root,
        )
        self.server.start()
        self.sockets = []

    async def asyncTearDown(self):
        for ws in self.sockets:
            try:
                await ws.close()
            except Exception:
                pass
        self.server.stop()
        self.tmpdir.cleanup()

    async def connect_raw(self, mode="control", name="TestClient", fps=None):
        ws = await connect(f"ws://127.0.0.1:{self.port}/", max_size=MAX_FRAME_SIZE)
        self.sockets.append(ws)
        challenge = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
        self.assertEqual(challenge["type"], "challenge")
        auth = {
            "type": "auth",
            "role": "controller",
            "mode": mode,
            "name": name,
        }
        if fps is not None:
            auth["fps"] = fps
        await ws.send(json.dumps(auth))
        response = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
        return ws, response

    async def recv_frame(self, ws):
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=4)
            if isinstance(raw, str):
                continue
            seq, width, height, jpeg = unpack_frame(raw)
            self.assertEqual((width, height), (320, 180))
            self.assertTrue(jpeg.startswith(b"\xff\xd8"))
            return seq

    async def recv_json(self, ws, kind=None, timeout=4.0):
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.fail(f"timed out waiting for {kind or 'json message'}")
            raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
            if not isinstance(raw, str):
                continue
            message = json.loads(raw)
            if kind is None or message.get("type") == kind:
                return message

    async def wait_for(self, predicate, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            await asyncio.sleep(0.02)
        return predicate()

    async def test_no_password_required(self):
        ws, response = await self.connect_raw(mode="control", name="NoPassword")
        self.assertEqual(response["type"], "hello_ok")
        self.assertEqual(response["mode"], "control")
        self.assertEqual(response["fps"], 120)
        self.assertEqual(response["target_fps"], 120)
        self.assertAlmostEqual(self.server._capture_worker.interval, 1.0 / 120.0, places=6)

    async def test_client_fps_controls_capture_worker(self):
        self.assertEqual(self.server.target_fps, 120)
        self.assertAlmostEqual(self.server._capture_worker.interval, 1.0 / 120.0, places=6)
        ws, hello = await self.connect_raw(mode="control", name="FastClient", fps=144)
        self.assertEqual(hello["fps"], 144)
        self.assertEqual(hello["target_fps"], 144)
        self.assertAlmostEqual(self.server._capture_worker.interval, 1.0 / 144.0, places=6)
        await ws.send(json.dumps({"type": "set_fps", "fps": 240}))
        changed = await self.recv_json(ws, "fps_changed")
        self.assertEqual(changed["fps"], 240)
        self.assertEqual(changed["target_fps"], 240)
        self.assertAlmostEqual(self.server._capture_worker.interval, 1.0 / 240.0, places=6)
        await ws.send(json.dumps({"type": "set_fps", "fps": 59}))
        await asyncio.sleep(0.1)
        self.assertEqual(self.server.target_fps, 240)
        ws2, hello2 = await self.connect_raw(mode="view", name="SlowViewer", fps=90)
        self.assertEqual(hello2["fps"], 90)
        self.assertEqual(self.server.target_fps, 240)
        self.assertAlmostEqual(self.server._capture_worker.interval, 1.0 / 240.0, places=6)
        await ws.close()
        self.assertTrue(await self.wait_for(lambda: self.server.target_fps == 90))
        self.assertAlmostEqual(self.server._capture_worker.interval, 1.0 / 90.0, places=6)
        await ws2.close()
        self.assertTrue(await self.wait_for(lambda: self.server.target_fps == 120))
        self.assertAlmostEqual(self.server._capture_worker.interval, 1.0 / 120.0, places=6)

    async def test_adaptive_quality_lowers_and_recovers(self):
        self.assertEqual(self.server.quality, 100)
        self.server._note_congestion()
        self.assertEqual(self.server.quality, 100)
        self.server._last_quality_change = time.monotonic() - 1.0
        self.server._note_congestion()
        self.assertEqual(self.server.quality, 90)
        self.assertEqual(self.capturer.quality, 90)
        self.server._last_quality_change = time.monotonic() - 3.0
        self.server._note_healthy()
        self.assertEqual(self.server.quality, 100)
        self.assertEqual(self.capturer.quality, 100)

    async def test_bad_role_rejected(self):
        ws = await connect(f"ws://127.0.0.1:{self.port}/", max_size=MAX_FRAME_SIZE)
        self.sockets.append(ws)
        challenge = json.loads(await ws.recv())
        await ws.send(json.dumps({"type": "auth", "role": "host", "mode": "control", "response": "x"}))
        response = json.loads(await ws.recv())
        self.assertEqual(response["code"], "bad_role")

    async def test_view_only_client_receives_frames_but_cannot_control(self):
        ws, hello = await self.connect_raw(mode="view", name="Phone")
        self.assertEqual(hello["type"], "hello_ok")
        self.assertEqual(hello["mode"], "view")
        self.assertEqual(hello["host_name"], "TEST-PC")
        await self.recv_frame(ws)
        await ws.send(json.dumps({"type": "mouse", "action": "move", "x": 0.5, "y": 0.5}))
        await ws.send(json.dumps({"type": "key", "action": "tap", "key": "a"}))
        await ws.send(json.dumps({"type": "text", "text": "hello"}))
        toast = await self.recv_json(ws, "toast")
        self.assertIn("仅观看", toast["text"])
        await asyncio.sleep(0.2)
        self.assertEqual(self.injector.snapshot(), [])

    async def test_control_client_input_and_single_controller_lock(self):
        ws, hello = await self.connect_raw(mode="control", name="Windows-Client")
        self.assertEqual(hello["mode"], "control")
        await self.recv_frame(ws)
        messages = [
            {"type": "mouse", "action": "move", "x": 0.25, "y": 0.75},
            {"type": "mouse", "action": "down", "button": "left", "x": 0.5, "y": 0.5},
            {"type": "mouse", "action": "up", "button": "left", "x": 0.5, "y": 0.5},
            {"type": "wheel", "delta": -120},
            {"type": "key", "action": "tap", "key": "enter"},
            {"type": "combo", "keys": ["ctrl", "shift", "esc"]},
            {"type": "text", "text": "你好 LanDesk"},
        ]
        for message in messages:
            await ws.send(json.dumps(message, ensure_ascii=False))
        self.assertTrue(await self.wait_for(lambda: len(self.injector.snapshot()) >= 7))
        calls = self.injector.snapshot()
        self.assertIn(("move", 0.25, 0.75), calls)
        self.assertIn(("button", "down", "left", 0.5, 0.5), calls)
        self.assertIn(("button", "up", "left", 0.5, 0.5), calls)
        self.assertIn(("wheel", -120), calls)
        self.assertIn(("key", "tap", "enter"), calls)
        self.assertIn(("combo", ("ctrl", "shift", "esc")), calls)
        self.assertIn(("text", "你好 LanDesk"), calls)

        ws2, hello2 = await self.connect_raw(mode="control", name="Phone")
        self.assertEqual(hello2["mode"], "view")
        self.assertIn("已有其他控制端", hello2["mode_reason"])
        await ws2.send(json.dumps({"type": "mouse", "action": "move", "x": 0.1, "y": 0.1}))
        await asyncio.sleep(0.25)
        self.assertNotIn(("move", 0.1, 0.1), self.injector.snapshot())

        self.server.set_allow_control(False)
        changed = await self.recv_json(ws, "mode_changed")
        self.assertEqual(changed["mode"], "view")
        before = len(self.injector.snapshot())
        await ws.send(json.dumps({"type": "mouse", "action": "move", "x": 0.9, "y": 0.9}))
        await asyncio.sleep(0.25)
        self.assertEqual(len(self.injector.snapshot()), before)

    async def test_clipboard_is_control_only_and_broadcast(self):
        import landesk_core.host_server as host_module

        calls = []
        original = host_module.set_clipboard_text
        host_module.set_clipboard_text = lambda text: calls.append(text) or True
        try:
            ws_view, hello = await self.connect_raw(mode="view", name="Viewer")
            self.assertEqual(hello["mode"], "view")
            await self.recv_frame(ws_view)
            await ws_view.send(json.dumps({"type": "clipboard", "text": "from view"}))
            toast = await self.recv_json(ws_view, "toast")
            self.assertIn("仅观看", toast["text"])
            await asyncio.sleep(0.2)
            self.assertEqual(calls, [])

            ws_ctl, hello_ctl = await self.connect_raw(mode="control", name="Controller")
            self.assertEqual(hello_ctl["mode"], "control")
            await self.recv_frame(ws_ctl)
            await ws_ctl.send(json.dumps({"type": "clipboard", "text": "from control"}))
            self.assertTrue(await self.wait_for(lambda: calls == ["from control"]))

            self.server.send_clipboard_to_clients("host clip")
            found = False
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                message = await self.recv_json(ws_view, "clipboard", timeout=3)
                if message.get("text") == "host clip":
                    found = True
                    break
            self.assertTrue(found)
        finally:
            host_module.set_clipboard_text = original

    async def test_disconnect_client_and_snapshot(self):
        ws, hello = await self.connect_raw(mode="control", name="ToKick")
        await self.recv_frame(ws)
        self.assertTrue(await self.wait_for(lambda: len(self.server.get_clients()) == 1))
        client_id = self.server.get_clients()[0]["id"]
        self.server.disconnect_client(client_id)
        self.assertTrue(await self.wait_for(lambda: len(self.server.get_clients()) == 0))
        self.assertIn(("release_all",), self.injector.snapshot())

    async def send_file(self, ws, transfer_id, name, data, batch_id=""):
        await ws.send(
            json.dumps(
                {
                    "type": "file_offer",
                    "transfer_id": transfer_id,
                    "name": name,
                    "size": len(data),
                    "batch_id": batch_id,
                },
                ensure_ascii=False,
            )
        )
        accept = await self.recv_json(ws, "file_accept")
        self.assertEqual(accept["transfer_id"], transfer_id)
        for offset in range(0, len(data), FILE_CHUNK_SIZE):
            await ws.send(pack_file_chunk(transfer_id, data[offset:offset + FILE_CHUNK_SIZE]))
        await ws.send(json.dumps({"type": "file_end", "transfer_id": transfer_id}))
        received = await self.recv_json(ws, "file_received")
        self.assertEqual(received["transfer_id"], transfer_id)
        return received

    async def test_file_transfer_saves_and_sanitizes(self):
        ws, hello = await self.connect_raw(mode="control", name="Windows-Client")
        self.assertEqual(hello["mode"], "control")
        self.assertEqual(hello["frame_w"], hello["screen_w"])
        self.assertEqual(hello["frame_h"], hello["screen_h"])
        await self.recv_frame(ws)

        data = ("hello 文件 " * 20000).encode("utf-8")
        received = await self.send_file(ws, 1, "../folder/测试 文件.txt", data, batch_id="batch1")
        self.assertEqual(received["name"], "folder/测试 文件.txt")
        self.assertEqual(received["size"], len(data))
        target = self.receive_root / "folder" / "测试 文件.txt"
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), data)

        received2 = await self.send_file(ws, 2, "../folder/测试 文件.txt", b"second", batch_id="batch1")
        self.assertEqual(received2["name"], "folder/测试 文件.txt")
        self.assertEqual((self.receive_root / "folder" / "测试 文件 (1).txt").read_bytes(), b"second")

        received3 = await self.send_file(ws, 3, "C:\\Windows\\evil.txt", b"safe", batch_id="batch1")
        self.assertEqual(received3["name"], "C_/Windows/evil.txt")
        self.assertEqual((self.receive_root / "C_" / "Windows" / "evil.txt").read_bytes(), b"safe")

        await ws.send(json.dumps({"type": "file_batch_end", "batch_id": "batch1"}))
        done = await self.recv_json(ws, "file_batch_done")
        self.assertEqual(done["count"], 3)
        self.assertEqual(done["total_size"], len(data) + len(b"second") + len(b"safe"))
        self.assertTrue(await self.wait_for(lambda: len(self.file_batches) == 1))
        self.assertEqual(self.file_batches[0]["count"], 3)
        self.assertEqual(len(self.file_events), 3)
        self.assertFalse((self.receive_root.parent / "folder").exists())

    async def test_file_transfer_view_only_rejected(self):
        ws, hello = await self.connect_raw(mode="view", name="Viewer")
        self.assertEqual(hello["mode"], "view")
        await self.recv_frame(ws)
        await ws.send(
            json.dumps(
                {"type": "file_offer", "transfer_id": 9, "name": "blocked.txt", "size": 3, "batch_id": "b"},
                ensure_ascii=False,
            )
        )
        error = await self.recv_json(ws, "file_error")
        self.assertIn("仅观看", error["message"])
        await ws.send(pack_file_chunk(9, b"abc"))
        await ws.send(json.dumps({"type": "file_end", "transfer_id": 9}))
        await asyncio.sleep(0.2)
        self.assertFalse((self.receive_root / "blocked.txt").exists())
        self.assertEqual(self.file_events, [])

    async def test_clipboard_auto_sync(self):
        import landesk_core.host_server as host_module

        current = ["auto clip one"]
        original = host_module.get_clipboard_text
        host_module.get_clipboard_text = lambda: current[0]
        try:
            ws, hello = await self.connect_raw(mode="view", name="Viewer")
            self.assertEqual(hello["mode"], "view")
            message = await self.recv_json(ws, "clipboard", timeout=4)
            self.assertEqual(message["text"], "auto clip one")
            current[0] = "auto clip two"
            message = await self.recv_json(ws, "clipboard", timeout=4)
            self.assertEqual(message["text"], "auto clip two")
        finally:
            host_module.get_clipboard_text = original

    async def test_remote_client_sends_files(self):
        source = self.receive_root / "source"
        (source / "sub").mkdir(parents=True)
        (source / "a.txt").write_bytes(b"alpha")
        (source / "sub" / "b.bin").write_bytes(b"beta" * 50000)
        events = []
        client = RemoteClient(
            on_file_event=lambda event, payload: events.append((event, payload)),
        )
        try:
            info = client.connect("127.0.0.1", self.port, "control", "WinClient")
            self.assertEqual(info["mode"], "control")
            self.assertTrue(client.send_files([str(source)]))
            self.assertTrue(await self.wait_for(lambda: len(self.file_batches) == 1, timeout=8.0))
            self.assertEqual(self.file_batches[0]["count"], 2)
            self.assertEqual((self.receive_root / "source" / "a.txt").read_bytes(), b"alpha")
            self.assertEqual((self.receive_root / "source" / "sub" / "b.bin").read_bytes(), b"beta" * 50000)
            self.assertTrue(await self.wait_for(lambda: any(e[0] == "batch_done" for e in events), timeout=3.0))
            self.assertTrue(any(e[0] == "done" for e in events))
        finally:
            client.disconnect()

    async def test_port_conflict_reports_error(self):
        second = HostServer(
            dict(self.config),
            injector=FakeInjector(),
            capturer=FakeCapturer(),
            enable_discovery=False,
            bind_host="127.0.0.1",
        )
        with self.assertRaises(RuntimeError) as ctx:
            second.start()
        self.assertIn("已被占用", str(ctx.exception))


class RealCaptureTests(unittest.TestCase):
    def test_real_capture(self):
        set_dpi_awareness()
        capturer = ScreenCapturer()
        self.assertIsNone(capturer.max_width)
        self.assertEqual(capturer.quality, 100)
        self.assertEqual(capturer.subsampling, 0)
        result = capturer.capture()
        self.assertIsNotNone(result)
        jpeg, width, height = result
        vx, vy, vw, vh = get_virtual_screen_rect()
        self.assertEqual((width, height), (vw, vh))
        self.assertGreater(width, 100)
        image = Image.open(io.BytesIO(jpeg))
        self.assertEqual(image.size, (width, height))
        self.assertEqual(image.format, "JPEG")
        self.assertAlmostEqual(width / height, vw / vh, places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
