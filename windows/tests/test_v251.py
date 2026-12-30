"""Tests for v2.5.1: password policies, connection history, conflict choice, power delay."""

import asyncio
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="landesk_v251_test_"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from websockets.asyncio.client import connect

from landesk_core import password_policy as pp
from landesk_core.config import default_config
from landesk_core.host_server import HostServer
from landesk_core.protocol import DEFAULT_PERMISSIONS, MAX_FRAME_SIZE


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class DummyCapturer:
    max_width = None

    def __init__(self):
        self.monitor = 0
        self.target_width = None
        self.watermark = ""

    def set_monitor(self, index):
        self.monitor = index

    def set_target_width(self, width):
        self.target_width = width

    def set_watermark(self, text):
        self.watermark = text

    def capture(self):
        return b"", 64, 64

    def capture_raw(self):
        return None, 64, 64


class DummyInjector:
    def release_all(self):
        pass


class PasswordPolicyTests(unittest.TestCase):
    def test_generated_passwords_are_readable_and_sized(self):
        for length in (6, 8, 9, 10, 14):
            password = pp.generate_password(length)
            expected = max(8, min(10, length))
            self.assertEqual(len(password), expected)
            self.assertTrue(all(ch in pp.ALPHABET for ch in password))
            self.assertFalse(set(password) & set("0O1lI"))
        self.assertEqual(len({pp.generate_password() for _ in range(40)}), 40)

    def test_ensure_password_random_and_disabled(self):
        cfg = default_config()
        cfg.update({"password_enabled": True, "password_mode": "random", "password": "", "password_policy": "disconnect"})
        self.assertTrue(pp.ensure_password(cfg, now=1000.0))
        first = cfg["password"]
        self.assertEqual(len(first), pp.DEFAULT_LENGTH)
        self.assertEqual(cfg["password_updated"], 1000.0)
        self.assertFalse(pp.ensure_password(cfg, now=1010.0))
        self.assertEqual(cfg["password"], first)
        cfg["password_enabled"] = False
        self.assertTrue(pp.ensure_password(cfg))
        self.assertEqual(cfg["password"], "")

    def test_custom_password_and_periodic_rotation(self):
        cfg = default_config()
        cfg.update({"password_enabled": True, "password_mode": "custom", "password_custom": "My-Pass-88"})
        self.assertTrue(pp.ensure_password(cfg))
        self.assertEqual(cfg["password"], "My-Pass-88")
        self.assertFalse(pp.ensure_password(cfg))

        cfg = default_config()
        cfg.update({"password_enabled": True, "password_mode": "random", "password_policy": "hourly", "password": "old", "password_updated": 1000.0})
        self.assertFalse(pp.ensure_password(cfg, now=1000.0 + 3599))
        self.assertTrue(pp.ensure_password(cfg, now=1000.0 + 3601))
        self.assertNotEqual(cfg["password"], "old")
        self.assertEqual(cfg["password_updated"], 1000.0 + 3601)

        cfg.update({"password_policy": "never", "password": "keep-me", "password_updated": 0.0})
        self.assertFalse(pp.ensure_password(cfg, now=99999999.0))
        self.assertEqual(cfg["password"], "keep-me")

    def test_rotate_on_disconnect_policy(self):
        cfg = default_config()
        cfg.update({"password_enabled": True, "password_mode": "random", "password_policy": "disconnect", "password": "first", "password_updated": 5.0})
        self.assertTrue(pp.rotate_on_disconnect(cfg, now=100.0))
        self.assertNotEqual(cfg["password"], "first")
        self.assertEqual(cfg["password_updated"], 100.0)

        cfg.update({"password_policy": "never"})
        before = cfg["password"]
        self.assertFalse(pp.rotate_on_disconnect(cfg, now=200.0))
        self.assertEqual(cfg["password"], before)

        cfg.update({"password_policy": "disconnect", "password_mode": "custom", "password_custom": "fixed"})
        self.assertFalse(pp.rotate_on_disconnect(cfg, now=300.0))

        cfg.update({"password_mode": "random", "password_enabled": False})
        self.assertFalse(pp.rotate_on_disconnect(cfg, now=400.0))

    def test_share_text_includes_password_only_when_enabled(self):
        with_pw = pp.share_text("192.168.1.20:8765", "Ab3xK9Qp", True)
        self.assertIn("192.168.1.20:8765", with_pw)
        self.assertIn("Ab3xK9Qp", with_pw)
        without = pp.share_text("[240e::1]:8765", "Ab3xK9Qp", False)
        self.assertIn("[240e::1]:8765", without)
        self.assertNotIn("Ab3xK9Qp", without)


class HistoryRecordTests(unittest.TestCase):
    def test_record_history_dedupes_and_limits(self):
        from landesk_core.ui_app import LanDeskApp

        app = object.__new__(LanDeskApp)
        app.cfg = default_config()
        saved = []
        app._refresh_recent_menu = lambda: None
        import landesk_core.ui_app as ui_app
        old_save = ui_app.save_config
        ui_app.save_config = lambda cfg: saved.append(True)
        try:
            app._record_history("192.168.1.20", 8765, "办公室电脑", "已连接")
            app._record_history("192.168.1.21", 8765, "家里电脑", "已连接")
            app._record_history("192.168.1.20", 8765, "办公室电脑", "已连接")
        finally:
            ui_app.save_config = old_save
        entries = app.cfg["history"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["host"], "192.168.1.20")
        self.assertEqual(entries[0]["result"], "已连接")
        self.assertTrue(saved)


class HostConflictTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.port = free_port()
        self.sockets = []
        self.power_events = []
        self.server = HostServer(
            {
                "port": self.port,
                "allow_control": True,
                "host_name": "TEST-PC",
                "file_roots": [self.tmpdir.name],
                "permissions": dict(DEFAULT_PERMISSIONS),
            },
            on_power=lambda payload: self.power_events.append(payload),
            injector=DummyInjector(),
            capturer=DummyCapturer(),
            enable_discovery=False,
            bind_host="127.0.0.1",
            receive_root=Path(self.tmpdir.name),
        )
        self.server.start()

    async def asyncTearDown(self):
        for ws in self.sockets:
            try:
                await ws.close()
            except Exception:
                pass
        self.server.stop()
        self.tmpdir.cleanup()

    async def connect_client(self, name, mode="control", conflict_choice=False):
        ws = await connect(f"ws://127.0.0.1:{self.port}/", max_size=MAX_FRAME_SIZE)
        self.sockets.append(ws)
        challenge = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
        self.assertEqual(challenge["type"], "challenge")
        auth = {"type": "auth", "role": "controller", "mode": mode, "name": name}
        if conflict_choice:
            auth["conflict_choice"] = True
        await ws.send(json.dumps(auth))
        return ws, json.loads(await asyncio.wait_for(ws.recv(), timeout=3))

    async def test_legacy_client_gets_view_without_conflict_prompt(self):
        a, hello_a = await self.connect_client("A")
        self.assertEqual(hello_a["type"], "hello_ok")
        self.assertEqual(hello_a["mode"], "control")
        b, hello_b = await self.connect_client("B")
        self.assertEqual(hello_b["type"], "hello_ok")
        self.assertEqual(hello_b["mode"], "view")
        self.assertIn("已有其他控制端", hello_b.get("mode_reason", ""))

    async def test_conflict_choice_view_keeps_controller(self):
        a, hello_a = await self.connect_client("A")
        self.assertEqual(hello_a["mode"], "control")
        b = await connect(f"ws://127.0.0.1:{self.port}/", max_size=MAX_FRAME_SIZE)
        self.sockets.append(b)
        await asyncio.wait_for(b.recv(), timeout=3)
        await b.send(json.dumps({"type": "auth", "role": "controller", "mode": "control", "name": "B", "conflict_choice": True}))
        conflict = json.loads(await asyncio.wait_for(b.recv(), timeout=3))
        self.assertEqual(conflict["type"], "control_conflict")
        self.assertEqual(conflict["current_controller"], "A")
        self.assertEqual(conflict["options"], ["view", "takeover"])
        await b.send(json.dumps({"type": "conflict_choice", "choice": "view"}))
        hello_b = json.loads(await asyncio.wait_for(b.recv(), timeout=3))
        self.assertEqual(hello_b["type"], "hello_ok")
        self.assertEqual(hello_b["mode"], "view")
        self.assertEqual(self.server._controller_id, 1)

    async def test_conflict_choice_takeover_kicks_old_controller(self):
        a, hello_a = await self.connect_client("A")
        self.assertEqual(hello_a["mode"], "control")
        b = await connect(f"ws://127.0.0.1:{self.port}/", max_size=MAX_FRAME_SIZE)
        self.sockets.append(b)
        await asyncio.wait_for(b.recv(), timeout=3)
        await b.send(json.dumps({"type": "auth", "role": "controller", "mode": "control", "name": "B", "conflict_choice": True}))
        conflict = json.loads(await asyncio.wait_for(b.recv(), timeout=3))
        self.assertEqual(conflict["type"], "control_conflict")
        await b.send(json.dumps({"type": "conflict_choice", "choice": "takeover"}))

        taken = None
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                msg = json.loads(await asyncio.wait_for(a.recv(), timeout=1))
            except asyncio.TimeoutError:
                continue
            except Exception:
                break
            if msg.get("type") == "taken_over":
                taken = msg
                break
        self.assertIsNotNone(taken)
        self.assertEqual(taken["by"], "B")
        self.assertIn("已被控制端 B 接管", taken["message"])

        hello_b = None
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            msg = json.loads(await asyncio.wait_for(b.recv(), timeout=3))
            if msg.get("type") == "hello_ok":
                hello_b = msg
                break
        self.assertIsNotNone(hello_b)
        self.assertEqual(hello_b["mode"], "control")
        self.assertEqual(self.server._controller_id, 2)

    async def test_power_delay_forwarded_and_requires_permission(self):
        from unittest.mock import patch
        from landesk_core.security import PowerController
        with patch.object(PowerController, "shutdown", return_value=True) as mock_shutdown:
            ws, hello = await self.connect_client("A")
            self.assertEqual(hello["mode"], "control")
            await ws.send(json.dumps({"type": "power", "action": "shutdown", "delay": 5}))
            result = None
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
                if msg.get("type") == "power_result":
                    result = msg
                    break
            self.assertIsNotNone(result)
            self.assertEqual(self.power_events[-1]["action"], "shutdown")
            self.assertEqual(self.power_events[-1]["delay"], 5)
            mock_shutdown.assert_called_once_with(5)


class FakeRoot:
    def __init__(self):
        self.withdrawn = False
        self.destroyed = False
        self.iconified = False
        self.deiconified = False
        self.after_calls = []

    def withdraw(self):
        self.withdrawn = True

    def deiconify(self):
        self.deiconified = True

    def state(self, value=None):
        return "normal"

    def lift(self):
        pass

    def focus_force(self):
        pass

    def bell(self):
        pass

    def iconify(self):
        self.iconified = True

    def after(self, ms, callback):
        self.after_calls.append((ms, callback))
        return 1

    def destroy(self):
        self.destroyed = True


class FakePrivacy:
    def hide(self):
        pass


class TrayAndCloseTests(unittest.TestCase):
    def make_app(self, close_action="ask", autostart_open_host=False):
        from landesk_core.ui_app import LanDeskApp
        app = object.__new__(LanDeskApp)
        app.cfg = default_config()
        app.cfg["close_action"] = close_action
        app.cfg["autostart_open_host"] = autostart_open_host
        app.root = FakeRoot()
        app._closing = False
        app._tray = object()
        app._in_tray = False
        app._discovery_stop = threading.Event()
        app._discovery_wake = threading.Event()
        app._close_host_chat = None
        app._close_host_terminal = None
        app._privacy = FakePrivacy()
        app.viewer = None
        app._pending_clients = {}
        app.client = None
        app.server = None
        app.host_running = False
        return app

    def test_close_action_tray_hides_window(self):
        app = self.make_app("tray")
        exited = []
        app._exit_app = lambda: exited.append(True)
        app._tray = object()
        app._on_close()
        self.assertTrue(app.root.withdrawn)
        self.assertFalse(app.root.destroyed)
        self.assertEqual(exited, [])
        self.assertFalse(app._closing)

    def test_close_action_exit_destroys_window(self):
        app = self.make_app("exit")
        app._on_close()
        self.assertTrue(app.root.destroyed)
        self.assertTrue(app._closing)

    def test_close_action_ask_can_remember_tray(self):
        import landesk_core.ui_app as ui_app
        app = self.make_app("ask")
        app._ask_close_action = lambda: ("tray", True)
        saved = []
        old_save = ui_app.save_config
        ui_app.save_config = lambda cfg: saved.append(dict(cfg))
        try:
            app._on_close()
        finally:
            ui_app.save_config = old_save
        self.assertEqual(app.cfg["close_action"], "tray")
        self.assertEqual(len(saved), 1)
        self.assertTrue(app.root.withdrawn)

    def test_close_action_ask_cancel_does_nothing(self):
        app = self.make_app("ask")
        app._ask_close_action = lambda: ("cancel", False)
        app._on_close()
        self.assertFalse(app.root.withdrawn)
        self.assertFalse(app.root.destroyed)

    def test_autostart_startup_opens_host_and_hides(self):
        from landesk_core.ui_app import LanDeskApp
        app = object.__new__(LanDeskApp)
        app.cfg = default_config()
        app.cfg["autostart_open_host"] = True
        app.host_running = False
        calls = []
        app._start_host = lambda: calls.append("start_host")
        app._hide_to_tray = lambda silent=False: calls.append(("hide", silent))
        app._run_autostart_startup()
        self.assertEqual(calls, ["start_host", ("hide", True)])

    def test_autostart_startup_hides_without_host_when_disabled(self):
        from landesk_core.ui_app import LanDeskApp
        app = object.__new__(LanDeskApp)
        app.cfg = default_config()
        app.cfg["autostart_open_host"] = False
        app.host_running = False
        calls = []
        app._start_host = lambda: calls.append("start_host")
        app._hide_to_tray = lambda silent=False: calls.append(("hide", silent))
        app._run_autostart_startup()
        self.assertEqual(calls, [("hide", True)])

    def test_autostart_command_contains_flag(self):
        from landesk_core.security import build_autostart_command
        command = build_autostart_command()
        self.assertIn("--autostart", command)

    def test_tray_menu_commands_enqueue_actions(self):
        from landesk_core.tray import TrayIcon, CMD_SHOW, CMD_TOGGLE_HOST, CMD_DISCONNECT_ALL, CMD_EXIT
        tray = TrayIcon(host_running=False)
        for cmd in (CMD_SHOW, CMD_TOGGLE_HOST, CMD_DISCONNECT_ALL, CMD_EXIT):
            tray._handle_command(cmd)
        self.assertEqual(
            [tray.queue.get_nowait() for _ in range(4)],
            ["show", "toggle_host", "disconnect_all", "exit"],
        )
        tray.update_state(True)
        self.assertTrue(tray.host_running)


if __name__ == "__main__":
    unittest.main()
