"""Security, privacy, audit and remote-operations helpers for LanDesk."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import os
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import cert_dir, logs_dir
from .protocol import APP_NAME, VERSION


def _b32encode(data: bytes) -> str:
    return base64.b32encode(data).decode("ascii").rstrip("=")


def _b32decode(value: str) -> bytes:
    value = value.strip().replace(" ", "").upper()
    padding = "=" * ((8 - len(value) % 8) % 8)
    return base64.b32decode(value + padding)


def generate_totp_secret() -> str:
    return _b32encode(secrets.token_bytes(20))


def totp_code(secret: str, timestamp: Optional[float] = None, digits: int = 6, period: int = 30) -> str:
    if not secret:
        return ""
    counter = int((time.time() if timestamp is None else timestamp) // period)
    digest = hmac.new(_b32decode(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** digits)).zfill(digits)


def verify_totp(secret: str, code: object, window: int = 1) -> bool:
    if not secret:
        return True
    if not isinstance(code, str):
        return False
    code = code.strip().replace(" ", "")
    if not code.isdigit():
        return False
    now = time.time()
    for offset in range(-window, window + 1):
        if hmac.compare_digest(totp_code(secret, now + offset * 30), code):
            return True
    return False


def verify_password(expected: str, nonce: str, message: dict) -> bool:
    if not expected:
        return True
    response = message.get("response")
    if isinstance(response, str) and hmac.compare_digest(response, hashlib.sha256(f"{nonce}:{expected}".encode("utf-8")).hexdigest()):
        return True
    password = message.get("password")
    if isinstance(password, str) and hmac.compare_digest(password, expected):
        return True
    return False


class AuditLog:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or (logs_dir() / "audit.jsonl")
        self._lock = threading.Lock()

    def write(self, event: str, **details) -> None:
        record = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "event": event,
            **details,
        }
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                pass

    def tail(self, limit: int = 200) -> list[dict]:
        try:
            lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
        except OSError:
            return []
        result = []
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                result.append(item)
        return result


def generate_self_signed_cert(common_name: str = "LanDesk"):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    directory = cert_dir()
    cert_path = directory / "server.crt"
    key_path = directory / "server.key"
    if cert_path.exists() and key_path.exists():
        return cert_path, key_path
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, common_name or "LanDesk"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "LanDesk"),
    ])
    now = datetime.utcnow()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now.replace(year=now.year + 10))
        .add_extension(x509.SubjectAlternativeName([
            x509.DNSName("localhost"),
            x509.DNSName(common_name or "LanDesk"),
            x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1")),
        ]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ))
    return cert_path, key_path


def cert_fingerprint(cert_path: Path) -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    cert = x509.load_pem_x509_certificate(Path(cert_path).read_bytes())
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def host_ssl_context(common_name: str = "LanDesk") -> ssl.SSLContext:
    cert_path, key_path = generate_self_signed_cert(common_name)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert_path), str(key_path))
    return context


def client_ssl_context() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def peer_cert_fingerprint(ssl_object) -> str:
    try:
        der = ssl_object.getpeercert(binary_form=True)
        return hashlib.sha256(der).hexdigest() if der else ""
    except Exception:
        return ""


class PrivacyScreen:
    """Black overlay excluded from screen capture when Windows supports WDA_EXCLUDEFROMCAPTURE."""

    WDA_EXCLUDEFROMCAPTURE = 0x00000011

    def __init__(self, root):
        self.root = root
        self.window = None

    def show(self) -> None:
        if self.window is not None:
            return
        import tkinter as tk
        from .winapi import get_virtual_screen_rect
        vx, vy, vw, vh = get_virtual_screen_rect()
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.configure(bg="black", cursor="none")
        win.geometry(f"{vw}x{vh}+{vx}+{vy}")
        win.attributes("-topmost", True)
        win.bind("<Escape>", lambda _event: self.hide())
        win.update_idletasks()
        try:
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
            ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, self.WDA_EXCLUDEFROMCAPTURE)
        except Exception:
            pass
        self.window = win

    def hide(self) -> None:
        win = self.window
        self.window = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    @property
    def active(self) -> bool:
        return self.window is not None


class AudioMute:
    def __init__(self):
        self._saved = None
        self._muted = False

    def set_muted(self, muted: bool) -> bool:
        muted = bool(muted)
        if muted == self._muted:
            return True
        try:
            winmm = ctypes.windll.winmm
            if muted:
                volume = ctypes.c_uint32(0)
                winmm.waveOutGetVolume(0, ctypes.byref(volume))
                self._saved = volume.value
                winmm.waveOutSetVolume(0, 0)
            else:
                winmm.waveOutSetVolume(0, self._saved if self._saved is not None else 0xFFFFFFFF)
            self._muted = muted
            return True
        except Exception:
            return False

    @property
    def muted(self) -> bool:
        return self._muted


def test_mode_active() -> bool:
    """True when tests must avoid real power or system side effects."""
    if os.environ.get("LANDESK_ALLOW_REAL_POWER") == "1":
        return False
    if os.environ.get("LANDESK_TEST_MODE") == "1":
        return True
    return ("unittest" in sys.modules) or ("pytest" in sys.modules)


class PowerController:
    @staticmethod
    def _test_blocked() -> bool:
        """Never execute real power actions from unit tests unless explicitly
        allowed (LANDESK_ALLOW_REAL_POWER=1). Prevents tests from shutting
        down / rebooting / locking / waking the developer machine."""
        return test_mode_active()
    @staticmethod
    def lock() -> bool:
        if PowerController._test_blocked():
            return True
        try:
            return bool(ctypes.windll.user32.LockWorkStation())
        except Exception:
            return False

    @staticmethod
    def shutdown(delay: int = 0) -> bool:
        if PowerController._test_blocked():
            return True
        try:
            subprocess.Popen(["shutdown", "/s", "/t", str(max(0, int(delay)))], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except Exception:
            return False

    @staticmethod
    def reboot(delay: int = 0) -> bool:
        if PowerController._test_blocked():
            return True
        try:
            subprocess.Popen(["shutdown", "/r", "/t", str(max(0, int(delay)))], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except Exception:
            return False

    @staticmethod
    def logoff() -> bool:
        if PowerController._test_blocked():
            return True
        try:
            subprocess.Popen(["shutdown", "/l"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except Exception:
            return False

    @staticmethod
    def sleep() -> bool:
        if PowerController._test_blocked():
            return True
        try:
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except Exception:
            return False


class PhysicalInputLock:
    def __init__(self):
        self._locked = False

    def set_locked(self, locked: bool) -> bool:
        locked = bool(locked)
        try:
            ok = bool(ctypes.windll.user32.BlockInput(locked))
            if ok:
                self._locked = locked
            return ok
        except Exception:
            return False

    @property
    def locked(self) -> bool:
        return self._locked


class PreventSleep:
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    ES_DISPLAY_REQUIRED = 0x00000002

    def __init__(self):
        self._active = False

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if active == self._active:
            return
        try:
            flags = self.ES_CONTINUOUS | (self.ES_SYSTEM_REQUIRED | self.ES_DISPLAY_REQUIRED if active else 0)
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
            self._active = active
        except Exception:
            pass


class WallpaperHider:
    SPI_GETDESKWALLPAPER = 0x0073
    SPI_SETDESKWALLPAPER = 0x0014
    SPIF_SENDCHANGE = 0x0002

    def __init__(self):
        self._saved: Optional[str] = None
        self._hidden = False

    def set_hidden(self, hidden: bool) -> bool:
        hidden = bool(hidden)
        if hidden == self._hidden:
            return True
        try:
            user32 = ctypes.windll.user32
            if hidden:
                buf = ctypes.create_unicode_buffer(520)
                user32.SystemParametersInfoW(self.SPI_GETDESKWALLPAPER, len(buf), buf, 0)
                self._saved = buf.value
                user32.SystemParametersInfoW(self.SPI_SETDESKWALLPAPER, 0, "", self.SPIF_SENDCHANGE)
            else:
                user32.SystemParametersInfoW(self.SPI_SETDESKWALLPAPER, 0, self._saved or "", self.SPIF_SENDCHANGE)
            self._hidden = hidden
            return True
        except Exception:
            return False


class SessionRecorder:
    """Records captured RGB frames to an MP4 file on a background thread."""

    def __init__(self, path: Path, width: int, height: int, fps: int = 30):
        self.path = Path(path)
        self.width = max(2, int(width))
        self.height = max(2, int(height))
        self.fps = max(1, int(fps))
        self._queue: list = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="LanDeskRecorder", daemon=True)
        self._error: Optional[str] = None
        self._frames = 0
        self._thread.start()

    def add_frame(self, frame) -> None:
        with self._lock:
            if len(self._queue) < 120:
                self._queue.append(frame)

    def _run(self) -> None:
        try:
            import av
            from fractions import Fraction
            from PIL import Image
            import numpy as np
            self.path.parent.mkdir(parents=True, exist_ok=True)
            container = av.open(str(self.path), "w")
            stream = container.add_stream("libx264", rate=self.fps)
            stream.width = self.width
            stream.height = self.height
            stream.pix_fmt = "yuv420p"
            stream.options = {"preset": "ultrafast", "crf": "23"}
            pts = 0
            while not self._stop.is_set() or self._queue:
                frame = None
                with self._lock:
                    if self._queue:
                        frame = self._queue.pop(0)
                if frame is None:
                    time.sleep(0.01)
                    continue
                if isinstance(frame, Image.Image):
                    image = frame.convert("RGB")
                else:
                    image = Image.fromarray(np.asarray(frame, dtype=np.uint8)).convert("RGB")
                if image.size != (self.width, self.height):
                    image = image.resize((self.width, self.height))
                video_frame = av.VideoFrame.from_image(image)
                video_frame.pts = pts
                video_frame.time_base = Fraction(1, self.fps)
                pts += 1
                for packet in stream.encode(video_frame):
                    container.mux(packet)
                self._frames += 1
            for packet in stream.encode():
                container.mux(packet)
            container.close()
        except Exception as exc:
            self._error = str(exc)

    def close(self) -> Optional[str]:
        self._stop.set()
        self._thread.join(timeout=10.0)
        return self._error

    @property
    def frames(self) -> int:
        return self._frames


def get_mac_address() -> str:
    try:
        node = uuid.getnode()
        raw = node.to_bytes(6, "big")
        return ":".join(f"{b:02X}" for b in raw)
    except Exception:
        return ""


def build_autostart_command() -> str:
    import sys
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --autostart'
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else python
    script = Path(__file__).resolve().parent.parent / "landesk.py"
    return f'"{exe}" "{script}" --autostart'


def send_magic_packet(mac: str, broadcast: str = "255.255.255.255", port: int = 9) -> bool:
    if test_mode_active():
        return True
    try:
        cleaned = "".join(ch for ch in mac if ch in "0123456789abcdefABCDEF")
        if len(cleaned) != 12:
            return False
        mac_bytes = bytes.fromhex(cleaned)
        packet = b"\xff" * 6 + mac_bytes * 16
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            sock.sendto(packet, (broadcast, port))
        finally:
            sock.close()
        return True
    except Exception:
        return False


def run_terminal_command(command: str, timeout: float = 30.0, cwd: Optional[str] = None) -> dict:
    if not isinstance(command, str) or not command.strip():
        return {"ok": False, "output": "", "error": "命令为空"}
    try:
        completed = subprocess.run(
            command,
            shell=True,
            cwd=cwd or None,
            capture_output=True,
            timeout=max(1.0, min(120.0, float(timeout))),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stdout = completed.stdout.decode("utf-8", errors="replace")
        stderr = completed.stderr.decode("utf-8", errors="replace")
        output = (stdout + ("\n" + stderr if stderr else ""))[:200000]
        return {"ok": completed.returncode == 0, "output": output, "code": completed.returncode}
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "", "error": "命令超时"}
    except Exception as exc:
        return {"ok": False, "output": "", "error": str(exc)}


def make_connection_uri(host: str, port: int, password: str = "", tls: bool = False) -> str:
    from urllib.parse import quote
    scheme = "landesk+tls" if tls else "landesk"
    value = str(host or "").strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    host_part = f"[{value}]" if ":" in value else value
    query = f"?password={quote(password)}" if password else ""
    return f"{scheme}://{host_part}:{port}{query}"


def set_autostart(enabled: bool) -> bool:
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, "LanDesk", 0, winreg.REG_SZ, build_autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, "LanDesk")
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def make_qr_png(text: str, path: Path) -> Optional[Path]:
    try:
        import qrcode
        image = qrcode.make(text)
        image.save(str(path))
        return path
    except Exception:
        return None
