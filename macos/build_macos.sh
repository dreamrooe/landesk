#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 -m pip install --upgrade pip
python3 -m pip install -r macos/requirements-macos.txt
python3 -m PyInstaller --noconfirm --clean macos/LanDeskMac.spec
rm -f dist/LanDesk-macOS.dmg dist/LanDesk-macOS.zip
if command -v hdiutil >/dev/null 2>&1; then
  hdiutil create -volname "LanDesk" -srcfolder "dist/LanDesk.app" -ov -format UDZO "dist/LanDesk-macOS.dmg"
fi
(cd dist && zip -qry LanDesk-macOS.zip LanDesk.app)
ls -lh dist/LanDesk.app dist/LanDesk-macOS.dmg dist/LanDesk-macOS.zip 2>/dev/null || true
