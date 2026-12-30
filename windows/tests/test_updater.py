"""Unit tests for the GitHub Releases updater (no real network, no replacement)."""

import hashlib
import os
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from landesk_core import updater as up
from landesk_core.updater import (
    UpdateCancelled,
    UpdateError,
    UpdateInfo,
    Updater,
    releases_from_api,
    releases_from_atom,
    select_latest,
    version_newer,
    parse_version,
    build_apply_command,
    apply_update,
)


def make_release(tag, body="notes", windows_digest=None, android_digest=None, draft=False):
    assets = []
    for name, digest in (("LanDesk-Windows.exe", windows_digest), ("LanDesk-Android.apk", android_digest)):
        asset = {
            "name": name,
            "browser_download_url": f"https://github.com/dreamrooe/landesk/releases/download/{tag}/{name}",
        }
        if digest:
            asset["digest"] = digest
        assets.append(asset)
    return {
        "tag_name": tag,
        "body": body,
        "html_url": f"https://github.com/dreamrooe/landesk/releases/tag/{tag}",
        "draft": draft,
        "assets": assets,
    }


class FakeResponse:
    def __init__(self, data: bytes, headers=None):
        self._data = data
        self.headers = headers or {"Content-Length": str(len(data))}
        self._offset = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, n=-1):
        if self._offset >= len(self._data):
            return b""
        if n < 0:
            chunk = self._data[self._offset:]
            self._offset = len(self._data)
            return chunk
        chunk = self._data[self._offset:self._offset + n]
        self._offset += len(chunk)
        return chunk


class VersionAndChannelTests(unittest.TestCase):
    def test_numeric_semver_comparison(self):
        self.assertTrue(version_newer("2.10.0", "2.9.9"))
        self.assertTrue(version_newer("v2.5.2", "2.5.1"))
        self.assertTrue(version_newer("2.5.2-lan", "v2.5.1"))
        self.assertFalse(version_newer("2.5.1", "2.5.1"))
        self.assertEqual(parse_version("v2.5.10-lan"), (2, 5, 10))

    def test_public_channel_filters_out_lan_tags(self):
        data = [
            make_release("v2.5.2-lan"),
            make_release("v2.10.0"),
            make_release("v2.9.9"),
            make_release("v2.5.2", draft=True),
            make_release("nightly"),
        ]
        releases = releases_from_api(data, "public")
        self.assertEqual([item.tag for item in releases], ["v2.10.0", "v2.9.9"])
        latest = select_latest(releases, "2.5.1")
        self.assertEqual(latest.version, "2.10.0")
        self.assertEqual(latest.tag, "v2.10.0")

    def test_lan_channel_only_sees_lan_tags(self):
        data = [
            make_release("v2.5.2"),
            make_release("v2.5.2-lan"),
            make_release("v2.10.0"),
            make_release("v2.9.9-lan"),
        ]
        releases = releases_from_api(data, "lan")
        self.assertEqual({item.tag for item in releases}, {"v2.5.2-lan", "v2.9.9-lan"})
        self.assertEqual(select_latest(releases, "2.5.1").tag, "v2.9.9-lan")
        self.assertIsNone(select_latest(releases_from_api([make_release("v2.5.1-lan")], "lan"), "2.5.1"))

    def test_assets_and_digest_parsed_from_api(self):
        sha = "sha256:" + "a" * 64
        release = releases_from_api([make_release("v2.5.2", "修复内容", windows_digest=sha)], "public")[0]
        self.assertEqual(release.assets["LanDesk-Windows.exe"], "https://github.com/dreamrooe/landesk/releases/download/v2.5.2/LanDesk-Windows.exe")
        self.assertEqual(release.asset_url("LanDesk-Windows.exe"), "https://github.com/dreamrooe/landesk/releases/download/v2.5.2/LanDesk-Windows.exe")
        self.assertEqual(release.digest_for("LanDesk-Windows.exe"), sha)
        self.assertEqual(release.notes, "修复内容")
        with self.assertRaises(UpdateError):
            release.asset_url("evil.exe")

    def test_atom_fallback_parses_entries(self):
        atom = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>tag:github.com,2008:Repository/12345/v2.5.2-lan</id>
    <link rel="alternate" href="https://github.com/dreamrooe/landesk/releases/tag/v2.5.2-lan"/>
    <content>LAN 更新说明</content>
  </entry>
  <entry>
    <id>tag:github.com,2008:Repository/12345/v2.6.0</id>
    <link rel="alternate" href="https://github.com/dreamrooe/landesk/releases/tag/v2.6.0"/>
    <content>Public 更新说明</content>
  </entry>
</feed>"""
        lan = releases_from_atom(atom, "lan")
        self.assertEqual(len(lan), 1)
        self.assertEqual(lan[0].tag, "v2.5.2-lan")
        self.assertEqual(lan[0].version, "2.5.2")
        self.assertEqual(lan[0].notes, "LAN 更新说明")
        public = releases_from_atom(atom, "public")
        self.assertEqual([item.tag for item in public], ["v2.6.0"])

    def test_fallback_to_atom_when_api_fails(self):
        updater = Updater("public", "2.5.1", cache_file=Path(tempfile.gettempdir()) / "ld_nonexistent_cache.json")
        atom = """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
          <id>tag:github.com,2008:Repository/1/v2.5.2</id>
          <link rel="alternate" href="https://github.com/dreamrooe/landesk/releases/tag/v2.5.2"/>
          <content>notes</content></entry></feed>"""
        with patch.object(up, "_request_json", side_effect=RuntimeError("offline")), \
             patch.object(up, "_request_text", return_value=atom):
            info = updater.check(manual=True)
        self.assertIsNotNone(info)
        self.assertEqual(info.version, "2.5.2")
        self.assertEqual(info.asset_url("LanDesk-Windows.exe"), "https://github.com/dreamrooe/landesk/releases/download/v2.5.2/LanDesk-Windows.exe")

    def test_daily_cache_for_auto_check_but_manual_always_refetches(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache.json"
            updater = Updater("public", "2.5.1", cache_file=cache)
            payload = [make_release("v2.5.2")]
            with patch.object(up, "_request_json", return_value=payload) as request:
                first = updater.check(manual=False)
                self.assertEqual(first.version, "2.5.2")
                self.assertEqual(request.call_count, 1)
                second = updater.check(manual=False)
                self.assertEqual(second.version, "2.5.2")
                self.assertEqual(request.call_count, 1)
                manual = updater.check(manual=True)
                self.assertEqual(manual.version, "2.5.2")
                self.assertEqual(request.call_count, 2)


class DownloadAndApplyTests(unittest.TestCase):
    def test_download_verifies_digest_and_reports_progress(self):
        content = b"new-exe-content" * 2000
        digest = "sha256:" + hashlib.sha256(content).hexdigest()
        info = UpdateInfo(tag="v2.5.2", version="2.5.2", digests={"LanDesk-Windows.exe": digest})
        progress = []
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(up.urllib.request, "urlopen", return_value=FakeResponse(content)):
                path = Updater("public", "2.5.1", cache_file=Path(tmp) / "c.json").download(
                    info,
                    "LanDesk-Windows.exe",
                    dest_dir=Path(tmp),
                    progress=lambda d, t: progress.append((d, t)),
                )
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(progress[-1], (len(content), len(content)))

    def test_download_retries_hash_mismatch_then_errors(self):
        info = UpdateInfo(tag="v2.5.2", version="2.5.2", digests={"LanDesk-Windows.exe": "sha256:" + "0" * 64})
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(up.urllib.request, "urlopen", return_value=FakeResponse(b"bad-data")) as open_call:
                with self.assertRaises(UpdateError):
                    Updater("public", "2.5.1", cache_file=Path(tmp) / "c.json").download(
                        info, "LanDesk-Windows.exe", dest_dir=Path(tmp), retries=1
                    )
                self.assertEqual(open_call.call_count, 2)
            self.assertFalse((Path(tmp) / "LanDesk-Windows.exe").exists())

    def test_download_cancel(self):
        info = UpdateInfo(tag="v2.5.2", version="2.5.2")
        event = __import__("threading").Event()
        event.set()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(up.urllib.request, "urlopen", return_value=FakeResponse(b"data")):
                with self.assertRaises(UpdateCancelled):
                    Updater("public", "2.5.1", cache_file=Path(tmp) / "c.json").download(
                        info, "LanDesk-Windows.exe", dest_dir=Path(tmp), cancel_event=event
                    )
            self.assertFalse((Path(tmp) / "LanDesk-Windows.exe").exists())

    def test_apply_command_contains_required_args(self):
        command = build_apply_command("C:/tmp/new.exe", "C:/app/LanDesk.exe", 4321, autostart=True)
        self.assertIn("--apply-update", command)
        self.assertIn("C:/tmp/new.exe", command)
        self.assertIn("C:/app/LanDesk.exe", command)
        self.assertIn("4321", command)
        self.assertIn("--autostart", command)

    def test_frozen_apply_command_uses_separate_updater_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "LanDesk.exe"
            src.write_bytes(b"current-exe")
            target = Path(tmp) / "installed" / "LanDesk.exe"
            target.parent.mkdir()
            target.write_bytes(b"old")
            updater_dir = Path(tmp) / "updates"
            with patch.object(up.sys, "frozen", True, create=True), \
                 patch.object(up.sys, "executable", str(src)), \
                 patch.object(up, "updates_dir", return_value=updater_dir):
                command = build_apply_command(str(Path(tmp) / "new.exe"), str(target), 4321, autostart=True)
            updater_exe = Path(command[0])
            self.assertNotEqual(updater_exe.resolve(), target.resolve())
            self.assertTrue(updater_exe.exists())
            self.assertTrue(updater_exe.name.startswith("LanDeskUpdater-"))
            self.assertEqual(updater_exe.read_bytes(), b"current-exe")
            self.assertIn("--apply-update", command)

    def test_apply_update_replaces_file_without_launching_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "LanDesk.exe"
            target.write_bytes(b"old")
            new = Path(tmp) / "new.exe"
            new.write_bytes(b"new-binary")
            with patch.object(up, "_wait_for_process_exit", return_value=True), \
                 patch.object(up.subprocess, "Popen", return_value=MagicMock()) as popen:
                ok = apply_update(str(new), str(target), 99999, autostart=False)
            self.assertTrue(ok)
            self.assertEqual(target.read_bytes(), b"new-binary")
            popen.assert_called_once()
            self.assertEqual(popen.call_args.args[0][0], str(target))

    def test_apply_update_retries_after_access_denied(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "LanDesk.exe"
            target.write_bytes(b"old")
            new = Path(tmp) / "new.exe"
            new.write_bytes(b"new-binary")
            denied = PermissionError(13, "denied")
            denied.winerror = 5
            real_replace = os.replace
            calls = {"count": 0}

            def flaky_replace(src, dst):
                calls["count"] += 1
                if calls["count"] == 1:
                    raise denied
                return real_replace(src, dst)

            with patch.object(up, "_wait_for_process_exit", return_value=True), \
                 patch.object(up.os, "replace", side_effect=flaky_replace), \
                 patch.object(up.subprocess, "Popen", return_value=MagicMock()):
                ok = apply_update(str(new), str(target), 99999, replace_timeout=0.05, retry_interval=0.01)
            self.assertTrue(ok)
            self.assertEqual(calls["count"], 2)
            self.assertEqual(target.read_bytes(), b"new-binary")

    def test_apply_update_failure_preserves_new_exe_and_reports_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "LanDesk.exe"
            target.write_bytes(b"old")
            new = Path(tmp) / "updates" / "new.exe"
            new.parent.mkdir()
            new.write_bytes(b"new-binary")
            with patch.object(up, "_wait_for_process_exit", return_value=True), \
                 patch.object(up.os, "replace", side_effect=PermissionError(13, "denied")), \
                 patch.object(up, "_open_folder") as open_folder, \
                 patch.object(up, "_show_error_box") as show_error:
                ok = apply_update(str(new), str(target), 99999, replace_timeout=0.02, retry_interval=0.01)
            self.assertFalse(ok)
            self.assertTrue(new.exists())
            fallback = target.with_name("LanDesk-new.exe")
            self.assertTrue(fallback.exists())
            self.assertEqual(fallback.read_bytes(), b"new-binary")
            message = show_error.call_args.args[0]
            self.assertIn(str(fallback), message)
            open_folder.assert_called_once()

    def test_apply_update_fails_when_old_process_does_not_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "LanDesk.exe"
            target.write_bytes(b"old")
            new = Path(tmp) / "new.exe"
            new.write_bytes(b"new-binary")
            with patch.object(up, "_wait_for_process_exit", return_value=False), \
                 patch.object(up, "_open_folder") as open_folder, \
                 patch.object(up, "_show_error_box") as show_error:
                ok = apply_update(str(new), str(target), 99999, wait_timeout=0.01)
            self.assertFalse(ok)
            self.assertEqual(target.read_bytes(), b"old")
            self.assertTrue(new.exists())
            self.assertIn(str(new), show_error.call_args.args[0])
            open_folder.assert_called_once()

    def test_target_directory_writable(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(up.target_directory_writable(Path(tmp) / "LanDesk.exe"))


if __name__ == "__main__":
    unittest.main()
