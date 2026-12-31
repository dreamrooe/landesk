"""Tests for virtual-display detection and safe topology restore."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from landesk_core import virtual_display as vd
from landesk_core.virtual_display import DisplayAdapter, VirtualDisplayManager


def physical_display(**overrides):
    data = dict(
        device="\\\\.\\DISPLAY1",
        name="NVIDIA GeForce RTX",
        adapter_id="PCI\\VEN_10DE",
        attached=True,
        primary=True,
        virtual=False,
        width=1920,
        height=1080,
        refresh=60,
        bits=32,
        x=0,
        y=0,
    )
    data.update(overrides)
    return DisplayAdapter(**data)


def virtual_display(**overrides):
    data = dict(
        device="\\\\.\\DISPLAY5",
        name="GameViewer Virtual Display Adapter",
        adapter_id="Root\\GameViewerIddDriver",
        attached=False,
        primary=False,
        virtual=True,
        width=0,
        height=0,
        refresh=0,
        bits=0,
        x=0,
        y=0,
    )
    data.update(overrides)
    return DisplayAdapter(**data)


class VirtualDisplayTests(unittest.TestCase):
    def test_detects_known_virtual_adapters_and_ignores_physical(self):
        self.assertTrue(vd.is_virtual_adapter("GameViewer Virtual Display Adapter", "Root\\GameViewerIddDriver"))
        self.assertTrue(vd.is_virtual_adapter("Todesk Virtual Display Adapter", "Root\\Todesk"))
        self.assertTrue(vd.is_virtual_adapter("Sunlogin Virtual Display"))
        self.assertFalse(vd.is_virtual_adapter("NVIDIA GeForce RTX 5070", "PCI\\VEN_10DE&DEV_2F04"))

    def test_change_display_uses_three_argument_win32_signature(self):
        mode = object()
        with mock.patch.object(vd, "win32api") as api:
            api.ChangeDisplaySettingsEx.return_value = 0
            rc = vd._change_display(r"\\.\DISPLAY5", mode, 1)
        self.assertEqual(rc, 0)
        api.ChangeDisplaySettingsEx.assert_called_once_with(r"\\.\DISPLAY5", mode, 1)

    def test_resolution_aliases(self):
        self.assertEqual(vd.parse_resolution("1080p"), (1920, 1080))
        self.assertEqual(vd.parse_resolution("2.5K"), (2560, 1440))
        self.assertEqual(vd.parse_resolution("2560x1440"), (2560, 1440))
        self.assertEqual(vd.parse_resolution("bogus"), (1920, 1080))

    def test_no_virtual_adapter_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = VirtualDisplayManager(state_file=Path(tmp) / "state.json")
            with mock.patch.object(vd, "list_displays", return_value=[physical_display()]):
                result = manager.enable()
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"], "unavailable")
            self.assertIn("物理屏", result["message"])
            self.assertFalse((Path(tmp) / "state.json").exists())

    def test_already_active_virtual_display_is_used_without_change(self):
        active = virtual_display(attached=True, primary=True, width=1920, height=1080, refresh=60)
        with tempfile.TemporaryDirectory() as tmp:
            manager = VirtualDisplayManager(state_file=Path(tmp) / "state.json")
            with mock.patch.object(vd, "list_displays", return_value=[physical_display(), active]), \
                    mock.patch.object(vd, "_change_display") as change:
                result = manager.enable()
            self.assertTrue(result["ok"])
            self.assertTrue(result["already_active"])
            change.assert_not_called()
            self.assertFalse(manager.status()["enabled_by_us"])

    def test_active_non_primary_virtual_applies_configured_resolution(self):
        active = virtual_display(attached=True, primary=False, width=3840, height=2160, refresh=60, x=1920)
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            manager = VirtualDisplayManager(resolution="1920x1080", refresh=60, state_file=Path(tmp) / "state.json")
            with mock.patch.object(vd, "list_displays", return_value=[physical_display(), active]),                     mock.patch.object(vd, "_build_mode_for", return_value=object()) as build,                     mock.patch.object(vd, "_change_display", side_effect=lambda d, m, f: calls.append((d, m, f)) or 0):
                result = manager.enable()
            self.assertTrue(result["ok"])
            self.assertTrue(result["already_active"])
            self.assertTrue(result["mode_changed"])
            build.assert_called_once()
            self.assertEqual(calls[0][0], active.device)
            self.assertTrue((Path(tmp) / "state.json").exists())

    def test_active_primary_virtual_applies_configured_resolution(self):
        active = virtual_display(attached=True, primary=True, width=2778, height=1284, refresh=144)
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            manager = VirtualDisplayManager(resolution="1920x1080", refresh=60, state_file=Path(tmp) / "state.json")
            with mock.patch.object(vd, "list_displays", return_value=[active]),                     mock.patch.object(vd, "_build_mode_for", return_value=object()) as build,                     mock.patch.object(vd, "_change_display", side_effect=lambda d, m, f: calls.append((d, m, f)) or 0):
                result = manager.enable()
            self.assertTrue(result["ok"])
            self.assertTrue(result["already_active"])
            self.assertTrue(result["mode_changed"])
            build.assert_called_once()
            self.assertEqual(calls[0][0], active.device)
            self.assertTrue((Path(tmp) / "state.json").exists())

    def test_restore_disables_remote_only_virtual_and_keeps_primary(self):
        original = [
            {
                "device": "\\\\.\\DISPLAY1",
                "name": "NVIDIA",
                "virtual": False,
                "primary": True,
                "width": 1920,
                "height": 1080,
                "refresh": 60,
                "bits": 32,
                "x": 0,
                "y": 0,
            }
        ]
        physical = physical_display()
        extra = virtual_display(attached=True, width=1920, height=1080, refresh=60, x=1920)
        calls = []

        def fake_change(device, mode, flags):
            calls.append((device, mode, flags))
            return 0

        with tempfile.TemporaryDirectory() as tmp:
            manager = VirtualDisplayManager(state_file=Path(tmp) / "state.json")
            with mock.patch.object(vd, "list_displays", return_value=[physical, extra]), \
                    mock.patch.object(vd, "_change_display", side_effect=fake_change), \
                    mock.patch.object(vd, "win32api") as api:
                api.ChangeDisplaySettingsEx.return_value = 0
                ok = manager._apply_saved_topology(original)
        self.assertTrue(ok)
        self.assertTrue(any(call[0] == extra.device and call[1] is None for call in calls))
        self.assertFalse(any(call[0] == physical.device for call in calls))

    def test_pnp_enables_inactive_virtual_adapter(self):
        physical = physical_display()
        inactive = virtual_display(attached=False)
        active = virtual_display(attached=True, width=1920, height=1080, refresh=60, x=1920)
        flags = {"enabled": False}

        def fake_list_displays(*args, **kwargs):
            return [physical, active] if flags["enabled"] else [physical, inactive]

        def fake_enable_pnp():
            flags["enabled"] = True
            return {"enabled": ["ROOT\\DISPLAY\\0001"], "errors": []}

        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            manager = VirtualDisplayManager(resolution="1920x1080", refresh=60, state_file=state_file)
            with mock.patch.object(vd, "list_displays", side_effect=fake_list_displays), \
                    mock.patch.object(vd, "enable_inactive_virtual_pnp_devices", side_effect=fake_enable_pnp), \
                    mock.patch.object(vd, "_build_mode_for", return_value=None):
                result = manager.enable()
            self.assertTrue(result["ok"])
            self.assertEqual(result["pnp_enabled"], ["ROOT\\DISPLAY\\0001"])
            state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(state.get("pnp_enabled"), ["ROOT\\DISPLAY\\0001"])

    def test_restore_disables_pnp_device_enabled_by_manager(self):
        original = [
            {
                "device": "\\\\.\\DISPLAY1",
                "name": "NVIDIA",
                "virtual": False,
                "primary": True,
                "width": 1920,
                "height": 1080,
                "refresh": 60,
                "bits": 32,
                "x": 0,
                "y": 0,
            }
        ]
        physical = physical_display()
        with tempfile.TemporaryDirectory() as tmp:
            manager = VirtualDisplayManager(state_file=Path(tmp) / "state.json")
            with mock.patch.object(vd, "list_displays", return_value=[physical]), \
                    mock.patch.object(vd, "disable_pnp_devices") as disable, \
                    mock.patch.object(vd, "win32api") as api:
                api.ChangeDisplaySettingsEx.return_value = 0
                ok = manager._apply_saved_topology(original, ["ROOT\\DISPLAY\\0001"])
        self.assertTrue(ok)
        disable.assert_called_once_with(["ROOT\\DISPLAY\\0001"])

    def test_crash_recovery_reads_state_and_clears_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            state_file.write_text(json.dumps({"original": [{"device": "\\\\.\\DISPLAY1", "width": 1920, "height": 1080, "refresh": 60, "x": 0, "y": 0, "primary": True}]}), encoding="utf-8")
            manager = VirtualDisplayManager(state_file=state_file)
            with mock.patch.object(manager, "_apply_saved_topology", return_value=True) as restore:
                result = manager.recover_pending()
            self.assertTrue(result["recovered"])
            restore.assert_called_once()
            self.assertFalse(state_file.exists())

    def test_crash_recovery_failure_keeps_state_for_manual_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            state_file.write_text(json.dumps({"original": [{"device": "\\\\.\\DISPLAY1"}]}), encoding="utf-8")
            manager = VirtualDisplayManager(state_file=state_file)
            with mock.patch.object(manager, "_apply_saved_topology", return_value=False):
                result = manager.recover_pending()
            self.assertFalse(result["ok"])
            self.assertTrue(state_file.exists())
            self.assertIn("手动恢复", result["error"])


if __name__ == "__main__":
    unittest.main()
