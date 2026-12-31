# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

ROOT = Path(SPECPATH).parent
APP_NAME = "LanDesk"

a = Analysis(
    [str(ROOT / "macos" / "landesk_entry.py")],
    pathex=[str(ROOT / "macos"), str(ROOT / "windows")],
    binaries=[],
    datas=[],
    hiddenimports=[
        "landesk_core.client",
        "landesk_core.audio",
        "landesk_core.protocol",
        "landesk_core.security",
        "landesk_core.video",
        "landesk_core.capture",
        "landesk_core.discovery",
        "landesk_core.host_server",
        "landesk_core.web_client",
        "landesk_mac.macapi",
        "landesk_mac.capture_mac",
        "landesk_mac.input_mac",
        "landesk_mac.gamepad_mac",
        "landesk_mac.host_compat",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)
app = BUNDLE(
    coll,
    name=APP_NAME + ".app",
    icon=None,
    bundle_identifier="com.landesk.mac",
    info_plist={
        "CFBundleShortVersionString": "2.5.10",
        "CFBundleVersion": "2.5.10",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSScreenCaptureUsageDescription": "LanDesk 需要屏幕录制权限才能把本机画面分享给其他设备。",
        "NSAccessibilityUsageDescription": "LanDesk 需要辅助功能权限才能向本机注入键盘和鼠标操作。",
    },
)
