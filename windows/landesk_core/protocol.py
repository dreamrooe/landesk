"""Shared wire protocol helpers for LanDesk (Windows host/client and mobile clients)."""

from __future__ import annotations

import hashlib
import secrets
import struct
from typing import Optional

APP_NAME = "LanDesk"
VERSION = "2.5.10"

DEFAULT_PORT = 8765
DISCOVERY_PORT = 8766
WEB_PORT = 8767
DISCOVERY_MAGIC = "LANDESK_DISCOVER_V1"
FPS_OPTIONS = (60, 90, 120, 144, 165, 180, 240)
DEFAULT_FPS = 120

FRAME_MAGIC = b"LDF1"
H264_FRAME_MAGIC = b"LDH1"
HEVC_FRAME_MAGIC = b"LDH2"
AV1_FRAME_MAGIC = b"LDH3"
FRAME_HEADER = struct.Struct("!4sIIII")
MAX_FRAME_SIZE = 8 * 1024 * 1024
MAX_TEXT_LENGTH = 20000
MAX_CLIPBOARD_LENGTH = 200000
MAX_CHAT_LENGTH = 4000
MAX_TERMINAL_OUTPUT = 200000

CODECS = ("jpeg", "h264", "hevc", "av1")
QUALITY_PRESETS = ("low", "medium", "high", "ultra", "original", "custom")
RESOLUTION_PRESETS = ("native", "4k", "1440p", "1080p", "720p", "540p")
COLOR_MODES = ("420", "444")
# Windows viewer defaults to 4:4:4 (sharp text on white backgrounds); mobile
# clients keep sending 4:2:0 unless the user opts in.
WINDOWS_DEFAULT_COLOR_MODE = "444"

CODEC_LABELS = {
    "jpeg": "图片编码（兼容性最好）",
    "h264": "标准视频编码（推荐）",
    "hevc": "高效视频编码（更省带宽）",
    "av1": "新一代视频编码（压缩率最高）",
}
QUALITY_LABELS = {
    "low": "流畅（省流量，画面较糊）",
    "medium": "均衡（清晰与流畅兼顾）",
    "high": "清晰（推荐，细节更好）",
    "ultra": "超清（最清晰，流量最大）",
    "original": "原画（原始画质，几乎无损）",
    "custom": "自定义（自己调整参数）",
}
RESOLUTION_LABELS = {
    "native": "原始分辨率（跟随被控电脑）",
    "4k": "超高清 3840×2160（最清晰，最吃性能）",
    "1440p": "2K 2560×1440（清晰，较吃性能）",
    "1080p": "全高清 1920×1080（推荐）",
    "720p": "高清 1280×720（更流畅）",
    "540p": "标清 960×540（最流畅，画面较糊）",
}
COLOR_LABELS = {
    "420": "标准色彩 4:2:0（省带宽，颜色稍淡）",
    "444": "全色彩 4:4:4（颜色更鲜艳，带宽更高）",
}

FILE_CHUNK_MAGIC = b"LDFF"
FILE_CHUNK_HEADER = struct.Struct("!4sI")
FILE_CHUNK_SIZE = 64 * 1024

AUDIO_FRAME_MAGIC = b"LDA1"
MIC_FRAME_MAGIC = b"LDM1"
AUDIO_HEADER = struct.Struct("!4sIIII")
AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_FRAME_SAMPLES = 960

AUTH_TIMEOUT = 10.0
APPROVAL_TIMEOUT = 60.0

DEFAULT_PERMISSIONS = {
    "input": True,
    "clipboard": True,
    "files": True,
    "audio": True,
    "mic": True,
    "terminal": True,
    "power": True,
    "recording": True,
    "annotation": True,
    "chat": True,
    "wol": True,
}


def normalize_codec(value: object, default: str = "h264") -> str:
    codec = str(value or "").lower()
    return codec if codec in CODECS else default


def normalize_quality(value: object, default: str = "high") -> str:
    quality = str(value or "").lower()
    return quality if quality in QUALITY_PRESETS else default


def normalize_resolution(value: object, default: str = "native") -> str:
    resolution = str(value or "").lower()
    return resolution if resolution in RESOLUTION_PRESETS else default


def normalize_color_mode(value: object, default: str = "420") -> str:
    mode = str(value or "").lower()
    return mode if mode in COLOR_MODES else default


def normalize_permissions(value: object) -> dict:
    result = dict(DEFAULT_PERMISSIONS)
    if isinstance(value, dict):
        for key in result:
            if key in value:
                result[key] = bool(value[key])
    return result


def resolution_width(value: object) -> Optional[int]:
    preset = normalize_resolution(value)
    return {"4k": 3840, "1440p": 2560, "1080p": 1920, "720p": 1280, "540p": 960}.get(preset)


def quality_crf(value: object, custom: int = 20) -> int:
    preset = normalize_quality(value)
    if preset == "custom":
        try:
            return max(12, min(40, int(custom)))
        except (TypeError, ValueError):
            return 20
    return {"low": 26, "medium": 22, "high": 18, "ultra": 14, "original": 10}.get(preset, 18)


def quality_bitrate_kbps(value: object) -> int:
    preset = normalize_quality(value)
    if preset == "custom":
        return 0
    return {"low": 2500, "medium": 6000, "high": 12000, "ultra": 24000, "original": 40000}.get(preset, 12000)

def quality_jpeg(value: object, adaptive: int = 90) -> int:
    preset = normalize_quality(value)
    if preset == "custom":
        return max(60, min(100, int(adaptive)))
    return {"low": 70, "medium": 80, "high": 90, "ultra": 95, "original": 100}.get(preset, 90)


def pack_frame(seq: int, width: int, height: int, jpeg: bytes) -> bytes:
    return FRAME_HEADER.pack(FRAME_MAGIC, seq & 0xFFFFFFFF, width, height, len(jpeg)) + jpeg


def pack_h264_frame(seq: int, width: int, height: int, payload: bytes) -> bytes:
    return FRAME_HEADER.pack(H264_FRAME_MAGIC, seq & 0xFFFFFFFF, width, height, len(payload)) + payload


def pack_video_frame(codec: str, seq: int, width: int, height: int, payload: bytes) -> bytes:
    magic = {
        "jpeg": FRAME_MAGIC,
        "h264": H264_FRAME_MAGIC,
        "hevc": HEVC_FRAME_MAGIC,
        "av1": AV1_FRAME_MAGIC,
    }.get(str(codec).lower(), FRAME_MAGIC)
    return FRAME_HEADER.pack(magic, seq & 0xFFFFFFFF, width, height, len(payload)) + payload


def pack_audio_frame(seq: int, sample_rate: int, channels: int, payload: bytes) -> bytes:
    return AUDIO_HEADER.pack(AUDIO_FRAME_MAGIC, seq & 0xFFFFFFFF, sample_rate, channels, len(payload)) + payload


def pack_mic_frame(seq: int, sample_rate: int, channels: int, payload: bytes) -> bytes:
    return AUDIO_HEADER.pack(MIC_FRAME_MAGIC, seq & 0xFFFFFFFF, sample_rate, channels, len(payload)) + payload


def unpack_audio_frame(data: bytes) -> tuple[str, int, int, int, bytes]:
    if len(data) < AUDIO_HEADER.size:
        raise ValueError("audio frame too short")
    magic, seq, sample_rate, channels, payload_len = AUDIO_HEADER.unpack_from(data, 0)
    if magic == AUDIO_FRAME_MAGIC:
        kind = "audio"
    elif magic == MIC_FRAME_MAGIC:
        kind = "mic"
    else:
        raise ValueError("bad audio magic")
    if payload_len > MAX_FRAME_SIZE or AUDIO_HEADER.size + payload_len > len(data):
        raise ValueError("bad audio length")
    return kind, seq, sample_rate, channels, data[AUDIO_HEADER.size:AUDIO_HEADER.size + payload_len]


def pack_file_chunk(transfer_id: int, data: bytes) -> bytes:
    return FILE_CHUNK_HEADER.pack(FILE_CHUNK_MAGIC, transfer_id & 0xFFFFFFFF) + data


def unpack_file_chunk(data: bytes) -> tuple[int, bytes]:
    if len(data) < FILE_CHUNK_HEADER.size:
        raise ValueError("file chunk too short")
    magic, transfer_id = FILE_CHUNK_HEADER.unpack_from(data, 0)
    if magic != FILE_CHUNK_MAGIC:
        raise ValueError("bad file chunk magic")
    return transfer_id, data[FILE_CHUNK_HEADER.size:]


def unpack_frame(data: bytes) -> tuple[int, int, int, bytes]:
    codec, seq, width, height, payload = unpack_video_frame(data)
    if codec != "jpeg":
        raise ValueError("bad frame magic")
    return seq, width, height, payload


def unpack_video_frame(data: bytes) -> tuple[str, int, int, int, bytes]:
    if len(data) < FRAME_HEADER.size:
        raise ValueError("frame too short")
    magic, seq, width, height, payload_len = FRAME_HEADER.unpack_from(data, 0)
    if magic == FRAME_MAGIC:
        codec = "jpeg"
    elif magic == H264_FRAME_MAGIC:
        codec = "h264"
    elif magic == HEVC_FRAME_MAGIC:
        codec = "hevc"
    elif magic == AV1_FRAME_MAGIC:
        codec = "av1"
    else:
        raise ValueError("bad frame magic")
    if payload_len > MAX_FRAME_SIZE or FRAME_HEADER.size + payload_len > len(data):
        raise ValueError("bad frame length")
    return codec, seq, width, height, data[FRAME_HEADER.size:FRAME_HEADER.size + payload_len]


# Legacy challenge-response helpers kept for older clients; the host no longer
# requires a password and ignores any response field.
def make_nonce() -> str:
    return secrets.token_hex(16)


def make_auth_response(nonce: str, password: str) -> str:
    return hashlib.sha256(f"{nonce}:{password}".encode("utf-8")).hexdigest()


def normalize_mode(mode: object) -> str:
    return "control" if str(mode).lower() == "control" else "view"


def normalize_fps(value: object, default: int = DEFAULT_FPS) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number in FPS_OPTIONS else default


def clamp01(value: object, default: float = 0.5) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(0.0, min(1.0, number))


# Portable key names -> Windows virtual-key codes.
KEYS: dict[str, int] = {
    **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)},
    **{str(d): ord(str(d)) for d in range(10)},
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
    "enter": 0x0D,
    "esc": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "ctrl": 0x11,
    "lctrl": 0xA2,
    "rctrl": 0xA3,
    "alt": 0x12,
    "lalt": 0xA4,
    "ralt": 0xA5,
    "shift": 0x10,
    "lshift": 0xA0,
    "rshift": 0xA1,
    "win": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    "caps": 0x14,
    "numlock": 0x90,
    "scrolllock": 0x91,
    "printscreen": 0x2C,
    "pause": 0x13,
    "apps": 0x5D,
    "minus": 0xBD,
    "equals": 0xBB,
    "comma": 0xBC,
    "period": 0xBE,
    "slash": 0xBF,
    "backslash": 0xDC,
    "semicolon": 0xBA,
    "quote": 0xDE,
    "grave": 0xC0,
    "bracketleft": 0xDB,
    "bracketright": 0xDD,
    **{f"numpad{d}": 0x60 + d for d in range(10)},
    "numpad_multiply": 0x6A,
    "numpad_add": 0x6B,
    "numpad_subtract": 0x6D,
    "numpad_decimal": 0x6E,
    "numpad_divide": 0x6F,
    "numpad_enter": 0x0D,
}

KEY_ALIASES: dict[str, str] = {
    "return": "enter",
    "escape": "esc",
    "del": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "prior": "pageup",
    "pgdn": "pagedown",
    "next": "pagedown",
    "control": "ctrl",
    "super": "win",
    "meta": "win",
    "cmd": "win",
    "command": "win",
    "back_space": "backspace",
    "kp_enter": "numpad_enter",
    "add": "numpad_add",
    "subtract": "numpad_subtract",
    "multiply": "numpad_multiply",
    "divide": "numpad_divide",
    "decimal": "numpad_decimal",
    "equal": "equals",
    "apostrophe": "quote",
}

EXTENDED_KEYS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E,
    0x5B, 0x5C, 0x5D, 0x6F, 0x90, 0xA3, 0xA5, 0x2C,
}


def normalize_key(name: object) -> Optional[str]:
    if not isinstance(name, str):
        return None
    key = name.strip().lower()
    if not key:
        return None
    key = KEY_ALIASES.get(key, key)
    return key if key in KEYS else None


_TK_NAMED_KEYS = {
    "Return": "enter",
    "KP_Enter": "numpad_enter",
    "BackSpace": "backspace",
    "Tab": "tab",
    "Escape": "esc",
    "space": "space",
    "Delete": "delete",
    "Insert": "insert",
    "Home": "home",
    "End": "end",
    "Prior": "pageup",
    "Next": "pagedown",
    "Up": "up",
    "Down": "down",
    "Left": "left",
    "Right": "right",
    "Shift_L": "lshift",
    "Shift_R": "rshift",
    "Control_L": "lctrl",
    "Control_R": "rctrl",
    "Alt_L": "lalt",
    "Alt_R": "ralt",
    "Win_L": "lwin",
    "Win_R": "rwin",
    "Super_L": "lwin",
    "Super_R": "rwin",
    "Caps_Lock": "caps",
    "Num_Lock": "numlock",
    "Scroll_Lock": "scrolllock",
    "Print": "printscreen",
    "Pause": "pause",
    "Menu": "apps",
    "minus": "minus",
    "equal": "equals",
    "comma": "comma",
    "period": "period",
    "slash": "slash",
    "backslash": "backslash",
    "semicolon": "semicolon",
    "apostrophe": "quote",
    "grave": "grave",
    "bracketleft": "bracketleft",
    "bracketright": "bracketright",
    **{f"F{i}": f"f{i}" for i in range(1, 13)},
    **{f"KP_{d}": f"numpad{d}" for d in range(10)},
    "KP_Add": "numpad_add",
    "KP_Subtract": "numpad_subtract",
    "KP_Multiply": "numpad_multiply",
    "KP_Divide": "numpad_divide",
    "KP_Decimal": "numpad_decimal",
}

# Shifted punctuation keysyms map to the physical base key; the Shift key is
# tracked separately as a normal key event.
_TK_SHIFTED_KEYS = {
    "exclam": "1",
    "at": "2",
    "numbersign": "3",
    "dollar": "4",
    "percent": "5",
    "asciicircum": "6",
    "ampersand": "7",
    "asterisk": "8",
    "parenleft": "9",
    "parenright": "0",
    "underscore": "minus",
    "plus": "equals",
    "braceleft": "bracketleft",
    "braceright": "bracketright",
    "bar": "backslash",
    "colon": "semicolon",
    "quotedbl": "quote",
    "less": "comma",
    "greater": "period",
    "question": "slash",
    "asciitilde": "grave",
}

_TK_PUNCT = {
    "-": "minus",
    "=": "equals",
    ",": "comma",
    ".": "period",
    "/": "slash",
    "\\": "backslash",
    ";": "semicolon",
    "'": "quote",
    "`": "grave",
    "[": "bracketleft",
    "]": "bracketright",
}


def tk_keysym_to_key(keysym: str) -> Optional[str]:
    """Map a Tk keysym to a portable key name, or None if it should be sent as text."""
    if keysym in _TK_NAMED_KEYS:
        return _TK_NAMED_KEYS[keysym]
    if keysym in _TK_SHIFTED_KEYS:
        return _TK_SHIFTED_KEYS[keysym]
    if len(keysym) == 1:
        ch = keysym.lower()
        if ch.isascii() and ch.isalnum():
            return ch
        if ch in _TK_PUNCT:
            return _TK_PUNCT[ch]
    return None
