#!/usr/bin/env bash
# Build LanDesk iOS controller IPA on Windows with TheosWin (no macOS/Xcode).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
THEOS="${THEOS:-$HOME/.theos/theos}"
SDK="${SDK:-$THEOS/sdks/iPhoneOS16.5.sdk}"
TCB="$THEOS/toolchain/windows/iphone/bin"
LDID="${LDID:-$HOME/.theos/tools-bin/ldid.exe}"
NAME="LanDesk"
BUILD="$HERE/build"

HERE_WIN="$(cygpath -m "$HERE")"
SDK_WIN="$(cygpath -m "$SDK")"
TCB_WIN="$(cygpath -m "$TCB")"
LDID_WIN="$(cygpath -m "$LDID")"
BUILD_WIN="$(cygpath -m "$BUILD")"

if [ ! -x "$TCB/clang.exe" ]; then
  echo "clang not found: $TCB/clang.exe" >&2
  exit 1
fi
if [ ! -d "$SDK" ]; then
  echo "iOS SDK not found: $SDK" >&2
  exit 1
fi
if [ ! -x "$LDID" ]; then
  echo "ldid not found: $LDID" >&2
  exit 1
fi

rm -rf "$BUILD"
mkdir -p "$BUILD"

CFLAGS=(-target arm64-apple-ios14.0 -isysroot "$SDK_WIN" -fobjc-arc -O2 -Wall -Wno-unused-variable -Wno-unused-function -I"$HERE_WIN")
for source in main.m LanDeskSession.m HomeViewController.m ViewerViewController.m RemoteView.m; do
  echo "[compile] $source"
  "$TCB/clang.exe" "${CFLAGS[@]}" -c "$HERE_WIN/$source" -o "$BUILD_WIN/${source%.m}.o"
done

echo "[link] $NAME"
"$TCB/clang.exe" -target arm64-apple-ios14.0 -isysroot "$SDK_WIN" \
  "$BUILD_WIN"/*.o \
  -framework UIKit -framework Foundation -framework CoreGraphics -framework QuartzCore -framework UniformTypeIdentifiers \
  -framework AVFoundation -framework CoreMedia -framework VideoToolbox -framework CoreVideo -framework GameController -framework ImageIO \
  -o "$BUILD_WIN/$NAME"

mkdir -p "$BUILD/Payload/$NAME.app"
cp "$BUILD/$NAME" "$BUILD/Payload/$NAME.app/$NAME"
cp "$HERE/Info.plist" "$BUILD/Payload/$NAME.app/Info.plist"
cp "$HERE"/Resources/*.png "$BUILD/Payload/$NAME.app/"

echo "[sign] ldid -S entitlements"
"$LDID_WIN" -S"$(cygpath -m "$HERE/entitlements.plist")" "$BUILD_WIN/Payload/$NAME.app/$NAME"

echo "[package] LanDesk-iOS.ipa"
rm -f "$HERE/LanDesk-iOS.ipa"
ZIP="${ZIP:-$HOME/.theos/tools-bin/zip.exe}"
if [ -x "$ZIP" ]; then
  (cd "$BUILD" && "$ZIP" -qr "$(cygpath -m "$HERE/LanDesk-iOS.ipa")" Payload)
else
  (cd "$BUILD" && python -c "import zipfile,os; z=zipfile.ZipFile(r'$(cygpath -m "$HERE/LanDesk-iOS.ipa")','w',zipfile.ZIP_DEFLATED); [z.write(os.path.join(r,f), os.path.relpath(os.path.join(r,f), r'$BUILD_WIN')) for r,_,fs in os.walk('Payload') for f in fs]; z.close()")
fi
echo "DONE -> $HERE/LanDesk-iOS.ipa"
