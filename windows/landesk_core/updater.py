"""Online update checker for Windows builds using GitHub Releases as the source."""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import edition as E
from .protocol import VERSION

REPO = "dreamrooe/landesk"
API_URL = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
ATOM_URL = f"https://github.com/{REPO}/releases.atom"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
WINDOWS_ASSET = "LanDesk-Windows.exe"
ANDROID_ASSET = "LanDesk-Android.apk"
CACHE_TTL_SECONDS = 24 * 3600
CHANNEL_PATTERNS = {
    "public": re.compile(r"^v(\d+)\.(\d+)\.(\d+)$"),
    "lan": re.compile(r"^v(\d+)\.(\d+)\.(\d+)-lan$"),
}


class UpdateError(RuntimeError):
    pass


class UpdateCancelled(UpdateError):
    pass


@dataclass
class UpdateInfo:
    tag: str
    version: str
    notes: str = ""
    html_url: str = ""
    assets: dict = field(default_factory=dict)
    digests: dict = field(default_factory=dict)

    def asset_url(self, asset_name: str) -> str:
        if asset_name not in (WINDOWS_ASSET, ANDROID_ASSET):
            raise UpdateError("不支持的更新资产")
        return f"{DOWNLOAD_PREFIX}{self.tag}/{asset_name}"

    def digest_for(self, asset_name: str) -> str:
        return str(self.digests.get(asset_name) or "")

    def to_dict(self) -> dict:
        return {
            "tag": self.tag,
            "version": self.version,
            "notes": self.notes,
            "html_url": self.html_url,
            "assets": dict(self.assets),
            "digests": dict(self.digests),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "UpdateInfo":
        return cls(
            tag=str(data.get("tag") or ""),
            version=str(data.get("version") or ""),
            notes=str(data.get("notes") or ""),
            html_url=str(data.get("html_url") or ""),
            assets=dict(data.get("assets") or {}),
            digests=dict(data.get("digests") or {}),
        )


def parse_version(version: str) -> tuple[int, int, int]:
    value = str(version or "").strip()
    if value.startswith("v"):
        value = value[1:]
    if value.endswith("-lan"):
        value = value[:-4]
    parts = value.split(".")
    if len(parts) != 3:
        raise UpdateError(f"无法识别的版本号：{version}")
    try:
        return int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError as exc:
        raise UpdateError(f"无法识别的版本号：{version}") from exc


def version_newer(candidate: str, current: str) -> bool:
    return parse_version(candidate) > parse_version(current)


def channel_for(edition: Optional[str] = None) -> str:
    value = str(edition or E.EDITION or "public")
    return "lan" if value == "lan" else "public"


def match_tag(tag: str, channel: str):
    pattern = CHANNEL_PATTERNS.get(channel)
    if pattern is None:
        return None
    return pattern.match(str(tag or "").strip())


def releases_from_api(data, channel: str) -> list[UpdateInfo]:
    if not isinstance(data, list):
        return []
    result: list[UpdateInfo] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if bool(item.get("draft")):
            continue
        tag = str(item.get("tag_name") or "").strip()
        match = match_tag(tag, channel)
        if not match:
            continue
        assets = {}
        digests = {}
        for asset in item.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "")
            if not name:
                continue
            assets[name] = str(asset.get("browser_download_url") or "")
            digest = str(asset.get("digest") or "")
            if digest:
                digests[name] = digest
        result.append(UpdateInfo(
            tag=tag,
            version=f"{match.group(1)}.{match.group(2)}.{match.group(3)}",
            notes=str(item.get("body") or ""),
            html_url=str(item.get("html_url") or f"{RELEASES_PAGE}/tag/{tag}"),
            assets=assets,
            digests=digests,
        ))
    return result


def releases_from_atom(text: str, channel: str) -> list[UpdateInfo]:
    try:
        root = ET.fromstring(text or "")
    except Exception:
        return []
    ns = "{http://www.w3.org/2005/Atom}"
    result: list[UpdateInfo] = []
    for entry in root.findall(f"{ns}entry"):
        entry_id = (entry.findtext(f"{ns}id") or "").strip()
        link = entry.find(f"{ns}link")
        href = str(link.attrib.get("href") or "") if link is not None else ""
        tag = ""
        for candidate in (entry_id.rsplit("/", 1)[-1], href.rstrip("/").rsplit("/", 1)[-1]):
            if match_tag(candidate, channel):
                tag = candidate
                break
        if not tag:
            continue
        match = match_tag(tag, channel)
        notes = (entry.findtext(f"{ns}content") or entry.findtext(f"{ns}summary") or "").strip()
        result.append(UpdateInfo(
            tag=tag,
            version=f"{match.group(1)}.{match.group(2)}.{match.group(3)}",
            notes=notes,
            html_url=f"{RELEASES_PAGE}/tag/{tag}",
            assets={},
            digests={},
        ))
    return result


def select_latest(releases: list[UpdateInfo], current_version: str) -> Optional[UpdateInfo]:
    newer = [item for item in releases if version_newer(item.version, current_version)]
    if not newer:
        return None
    return max(newer, key=lambda item: parse_version(item.version))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def digest_matches(path: Path, expected: str) -> bool:
    expected = str(expected or "").strip().lower()
    if not expected:
        return True
    if expected.startswith("sha256:"):
        expected = expected[len("sha256:"):]
    return sha256_file(path) == expected


def cache_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or tempfile_root()
    return Path(base) / "LanDesk" / "updates" / "update_cache.json"


def tempfile_root() -> str:
    import tempfile
    return tempfile.gettempdir()


def updates_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or tempfile_root()
    return Path(base) / "LanDesk" / "updates"


def _request_json(url: str, timeout: float = 15.0):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "LanDesk-Updater/2.5.10",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def _request_text(url: str, timeout: float = 15.0) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "LanDesk-Updater/2.5.10"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


class Updater:
    def __init__(
        self,
        edition: Optional[str] = None,
        current_version: Optional[str] = None,
        cache_file: Optional[Path] = None,
        timeout: float = 15.0,
    ):
        self.edition = channel_for(edition)
        self.current_version = str(current_version or VERSION)
        self.cache_file = Path(cache_file) if cache_file else cache_path()
        self.timeout = float(timeout)

    def _load_cache(self) -> dict:
        try:
            data = json.loads(self.cache_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_cache(self, payload: dict) -> None:
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def fetch_releases(self) -> list[UpdateInfo]:
        api_error = UpdateError("无法获取更新信息")
        try:
            payload = _request_json(API_URL, timeout=self.timeout)
            releases = releases_from_api(payload, self.edition)
            if releases:
                return releases
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                api_error = UpdateError("GitHub API 访问受限或达到每小时限额，正在尝试订阅源…")
            else:
                api_error = UpdateError(f"GitHub API 返回错误（{exc.code}）")
        except Exception as exc:
            api_error = UpdateError(f"无法连接 GitHub API：{exc}")
        try:
            text = _request_text(ATOM_URL, timeout=self.timeout)
            releases = releases_from_atom(text, self.edition)
            if releases:
                return releases
        except Exception:
            pass
        raise api_error

    def check(self, manual: bool = False) -> Optional[UpdateInfo]:
        now = time.time()
        cache = self._load_cache()
        if not manual:
            last = float(cache.get("last_automatic_check") or 0.0)
            if last > 0 and now - last < CACHE_TTL_SECONDS:
                cached = cache.get("latest")
                if isinstance(cached, dict):
                    info = UpdateInfo.from_dict(cached)
                    return info if version_newer(info.version, self.current_version) else None
                return None
        try:
            releases = self.fetch_releases()
            latest = select_latest(releases, self.current_version)
            update_payload = latest.to_dict() if latest else None
            self._save_cache({
                "last_automatic_check": now if not manual else float(cache.get("last_automatic_check") or 0.0),
                "last_manual_check": now if manual else float(cache.get("last_manual_check") or 0.0),
                "channel": self.edition,
                "latest": update_payload,
                "current_version": self.current_version,
            })
            return latest
        except Exception as exc:
            if manual:
                if isinstance(exc, UpdateError):
                    raise
                raise UpdateError(f"检查更新失败：{exc}") from exc
            return None

    def download(
        self,
        update: UpdateInfo,
        asset_name: str = WINDOWS_ASSET,
        dest_dir: Optional[Path] = None,
        progress: Optional[Callable[[int, int], None]] = None,
        cancel_event=None,
        retries: int = 1,
    ) -> Path:
        url = update.asset_url(asset_name)
        if not url.startswith("https://"):
            raise UpdateError("更新下载地址必须使用 HTTPS")
        folder = Path(dest_dir) if dest_dir else updates_dir() / update.version
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / asset_name
        expected = update.digest_for(asset_name)
        last_error: Optional[Exception] = None
        for attempt in range(max(0, retries) + 1):
            part = target.with_name(target.name + ".part")
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "LanDesk-Updater/2.5.10"})
                with urllib.request.urlopen(request, timeout=60.0) as response:
                    total = int(response.headers.get("Content-Length") or 0)
                    downloaded = 0
                    with open(part, "wb") as fh:
                        while True:
                            if cancel_event is not None and cancel_event.is_set():
                                raise UpdateCancelled("已取消下载")
                            chunk = response.read(64 * 1024)
                            if not chunk:
                                break
                            fh.write(chunk)
                            downloaded += len(chunk)
                            if progress is not None:
                                progress(downloaded, total)
                if expected and not digest_matches(part, expected):
                    raise UpdateError("下载文件哈希校验失败，可能文件不完整或被篡改")
                os.replace(part, target)
                return target
            except UpdateCancelled:
                try:
                    if part.exists():
                        part.unlink()
                except OSError:
                    pass
                raise
            except Exception as exc:
                last_error = exc
                try:
                    if part.exists():
                        part.unlink()
                except OSError:
                    pass
                if attempt < max(0, retries):
                    continue
        if isinstance(last_error, UpdateError):
            raise last_error
        raise UpdateError(f"下载更新失败：{last_error}")


def target_directory_writable(target_exe: Path) -> bool:
    try:
        target_exe.parent.mkdir(parents=True, exist_ok=True)
        probe = target_exe.parent / f".landesk_update_probe_{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except Exception:
        return False


def prepare_updater_copy(pid: int) -> Path:
    source = Path(sys.executable)
    candidates = [
        updates_dir() / f"LanDeskUpdater-{int(pid)}.exe",
        Path(tempfile_root()) / f"LanDeskUpdater-{int(pid)}-{os.getpid()}.exe",
    ]
    last_error = None
    for dest in candidates:
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
            return dest
        except Exception as exc:
            last_error = exc
    raise UpdateError(f"无法准备独立更新程序，请手动覆盖新版本文件：{last_error}")


def build_apply_command(new_exe: str, target_exe: str, pid: int, autostart: bool = False) -> list[str]:
    args = ["--apply-update", str(new_exe), str(target_exe), str(pid)]
    if autostart:
        args.append("--autostart")
    if getattr(sys, "frozen", False):
        updater_exe = prepare_updater_copy(pid)
        return [str(updater_exe)] + args
    script = Path(__file__).resolve().parent.parent / "landesk.py"
    return [sys.executable, str(script)] + args


def spawn_apply_update(new_exe: Path, target_exe: Path, pid: int, autostart: bool = False) -> bool:
    try:
        command = build_apply_command(str(new_exe), str(target_exe), int(pid), autostart=autostart)
        subprocess.Popen(
            command,
            cwd=str(target_exe.parent),
            close_fds=True,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        return True
    except Exception:
        return False


def _wait_for_process_exit(pid: int, timeout: float = 120.0) -> bool:
    if not pid or os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.OpenProcess(0x00100000, 0, int(pid))
        if not handle:
            return True
        try:
            result = kernel32.WaitForSingleObject(handle, int(max(0.0, timeout) * 1000))
            return result == 0
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return True


def _show_error_box(message: str) -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.user32.MessageBoxW(None, str(message), "蓝桌 LanDesk 更新", 0x10)
    except Exception:
        pass


def _is_file_lock_error(exc: BaseException) -> bool:
    return getattr(exc, "winerror", None) in (5, 32) or getattr(exc, "errno", None) in (5, 13, 16, 32)


def _cleanup_updater_copy() -> None:
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return
    try:
        current = Path(sys.executable).resolve()
        target_dir = updates_dir().resolve()
        if current.parent not in (target_dir, Path(tempfile_root()).resolve()):
            return
        if not current.name.lower().startswith("landeskupdater-"):
            return
        subprocess.Popen(
            ["cmd", "/c", f'ping -n 3 127.0.0.1 >nul & del /f /q "{current}"'],
            close_fds=True,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    except Exception:
        pass


def _manual_fallback(new_path: Path, target: Path) -> Path:
    try:
        fallback = target.with_name(f"{target.stem}-new{target.suffix}")
        fallback.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(new_path, fallback)
        return fallback
    except Exception:
        return new_path


def _open_folder(path: Path) -> None:
    try:
        os.startfile(str(path))
    except Exception:
        pass


def apply_update(
    new_exe: str,
    target_exe: str,
    pid: int,
    autostart: bool = False,
    wait_timeout: float = 120.0,
    replace_timeout: float = 60.0,
    retry_interval: float = 0.5,
) -> bool:
    new_path = Path(new_exe)
    target = Path(target_exe)
    log_path = updates_dir() / "apply_update.log"
    try:
        if not new_path.exists():
            raise UpdateError("下载的新版本文件不存在")
        if not _wait_for_process_exit(pid, timeout=wait_timeout):
            _open_folder(new_path.parent)
            raise UpdateError(
                f"等待旧进程退出超时（{int(wait_timeout)} 秒），未替换程序文件。"
                f"新版本已保留在：{new_path}。请手动退出蓝桌后重试，或手动覆盖目标程序。"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".update_tmp")
        last_error = None
        attempts = max(1, math.ceil(max(0.0, replace_timeout) / max(0.01, retry_interval)))
        for attempt in range(attempts):
            try:
                shutil.copy2(new_path, tmp)
                os.replace(tmp, target)
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                if attempt + 1 < attempts:
                    time.sleep(max(0.0, retry_interval))
        if last_error is not None:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            fallback = _manual_fallback(new_path, target)
            hint = "请以管理员身份运行或手动覆盖"
            if _is_file_lock_error(last_error):
                hint = "目标程序文件仍被占用或拒绝访问，请彻底退出蓝桌后重试，或手动覆盖"
            _open_folder(fallback.parent)
            raise UpdateError(f"无法替换程序文件，{hint}：{last_error}\n新版本已保留在：{fallback}")
        args = [str(target)]
        if autostart:
            args.append("--autostart")
        subprocess.Popen(
            args,
            cwd=str(target.parent),
            close_fds=True,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(f"ok {time.strftime('%Y-%m-%d %H:%M:%S')} -> {target}\n", encoding="utf-8")
        except Exception:
            pass
        _cleanup_updater_copy()
        return True
    except Exception as exc:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(f"error {time.strftime('%Y-%m-%d %H:%M:%S')}: {exc}\n", encoding="utf-8")
        except Exception:
            pass
        _show_error_box(str(exc))
        return False
