# LanDesk 局域网远程桌面 v2.0

LanDesk 是一套只在局域网内使用的远程桌面软件：Windows 电脑可以作为**被控端**，也可以作为**控制端**（控制 / 仅观看）；安卓手机、安卓电视、iPhone / iPad 只能作为**控制端**，不能被其他设备控制。v2.0 新增浏览器 Web 控制端、可选安全认证、多显示器、音频/麦克风、HEVC/AV1/4:4:4、文件下载与断点续传、聊天/批注/终端/电源/WOL、会话录制、隐私屏等能力。

## v2.0 新增功能

- **安全（全部可选，默认仍免密码 / ws，兼容旧客户端）**：访问密码（挑战-响应 SHA-256）、TOTP 两步验证、新连接手动审批、自签 TLS（wss + 证书指纹校验）、审计日志（JSONL）、细粒度权限（输入/剪贴板/文件/音频/麦克风/终端/电源/录制/批注/聊天/WOL）、可选多控制端。
- **视频**：H.264 / HEVC / AV1；4:2:0 / 4:4:4（AV1 自动使用 4:2:0）；硬件编码 NVENC / QSV / AMF 自动回退软件；画质预设 low/medium/high/ultra；分辨率 native/4k/1440p/1080p/720p/540p；码率上限；多显示器选择；水印。
- **音频**：被控端系统声音回环采集（Opus 48 kHz 立体声）→ 控制端播放；控制端麦克风 → 被控端播放；仅控制端可用麦克风。
- **文件**：上传/下载/断点续传/远端文件列表；下载限制在允许目录（默认用户主目录）；上传仍只保存到被控端 `下载\LanDesk`。
- **协作与运维**：文字聊天（双向）、屏幕批注、终端 / CMD、电源操作（锁定/睡眠/注销/重启/关机）、WOL 远程开机、剪贴板图片同步。
- **隐私与自动化**：隐私屏（本机黑屏，远程仍可见，基于 `WDA_EXCLUDEFROMCAPTURE`）、被控静音、断开后自动锁屏、物理键鼠锁定（仅控制会话期间）、隐藏壁纸、阻止休眠、会话录制 MP4、开机自启动、设备别名、最近连接/收藏。
- **浏览器 Web 控制端**：被控端内置 HTTP(S) 页面（默认端口 8767），浏览器打开即可控制/观看、发送键鼠、聊天、终端、文件列表/上传/下载、电源操作、画质/分辨率/显示器切换；Web 端使用 JPEG 画面。
- **Windows 控制端**：工具栏新增显示器/画质/音频/麦克风/更多菜单；支持连接设置（密码/TOTP/TLS/指纹/编码/画质/分辨率/色彩/硬件/码率/显示器/音频/麦克风/高延迟屏蔽输入）；高延迟时自动临时屏蔽输入；本地会话录制；批注绘制。
- **CLI**：`--version`、`--selftest`、`--host`（无界面被控，可配 `--web`）、`--probe HOST`（测试连接并打印远端信息）。

## 功能一览

| 端 | 角色 | 支持功能 |
| --- | --- | --- |
| Windows（`LanDesk-Windows.exe`） | 被控端 | 开启/停止被控、端口、允许/禁止控制、设备列表与断开、文件接收（`下载\LanDesk`）、剪贴板文字+图片双向同步、文件下载/列表/断点续传、多显示器、H.264/HEVC/AV1、硬件编码回退、4:4:4、画质/分辨率/码率、音频回环/麦克风、聊天/批注/终端/电源/WOL、密码/TOTP/审批/TLS/权限/审计、隐私屏/静音/自动锁屏/物理键鼠锁定/隐藏壁纸/防休眠/水印/录制、Web 控制端、二维码、开机自启动、设备别名 |
| Windows（同一个 exe） | 控制端 | 自动发现、手动 IP、控制/仅观看、60–240 fps、H.264/HEVC/AV1 解码、硬件编码、真全屏、发送文字、Win/Alt+Tab/任务管理器、拖拽/选择文件发送、文件列表/下载/断点续传、剪贴板文字+图片、音频/麦克风、显示器/画质/分辨率/色彩/硬件/码率切换、聊天/终端/批注/电源/WOL、录制、连接设置、最近/收藏、高延迟屏蔽输入 |
| 浏览器 Web（`http://被控IP:8767`） | 仅控制端 | 连接认证（密码/TOTP/TLS）、控制/仅观看、JPEG 画面、鼠标/键盘/滚轮/文字、剪贴板文字、聊天、终端、远端文件列表/上传/下载、电源操作、画质/分辨率/显示器切换、全屏 |
| Android 手机/电视（`LanDesk-Android.apk`） | 仅控制端 | 自动发现、手动 IP、控制/仅观看、60–240 fps、H.264 硬件解码（失败回退 JPEG）、真全屏、指针式触控（单指移动/点击/长按、双指点击/长按、三指滚轮、双指缩放/平移、双击拖拽）、遥控器、直接系统键盘、电脑键盘面板、快捷键栏、剪贴板文字、发送文件；**不包含被控服务** |
| iPhone / iPad（`LanDesk-iOS.ipa`，TrollStore） | 仅控制端 | 与 Android 同级的触控/键盘/剪贴板/文件上传/H.264 硬件解码/真全屏能力；**不包含被控服务** |

> 移动端 v2.0 已更新版本号并保持与默认 v2.0 被控端（ws、免密码、JPEG/H.264）兼容；密码/TOTP/TLS/审批、音频/麦克风、文件下载、聊天/终端/电源等 v2 新能力目前主要在 Windows 控制端和 Web 控制端提供。

## 成品下载（GitHub Releases）

成品不提交到源码仓库，统一放在 [Releases v2.0.0](https://github.com/dreamrooe/landesk/releases/tag/v2.0.0)：

- [LanDesk-Windows.exe](https://github.com/dreamrooe/landesk/releases/download/v2.0.0/LanDesk-Windows.exe)：Windows 单文件程序（被控端 + 控制端 + Web 服务），Windows 10/11 x64。
- [LanDesk-Android.apk](https://github.com/dreamrooe/landesk/releases/download/v2.0.0/LanDesk-Android.apk)：安卓安装包（手机 + 电视通用）。
- [LanDesk-iOS.ipa](https://github.com/dreamrooe/landesk/releases/download/v2.0.0/LanDesk-iOS.ipa)：iOS 控制端（TrollStore / 巨魔，iOS 14.0+，arm64）。
- [allow_firewall.bat](https://github.com/dreamrooe/landesk/releases/download/v2.0.0/allow_firewall.bat)：Windows 防火墙放行脚本（TCP 8765、UDP 8766、TCP 8767，专用网络）。
- [USAGE-zh.txt](https://github.com/dreamrooe/landesk/releases/download/v2.0.0/USAGE-zh.txt)：简明使用说明。
- [LanDesk-2.0.0.zip](https://github.com/dreamrooe/landesk/releases/download/v2.0.0/LanDesk-2.0.0.zip)：以上文件打包合集。

源码在 `windows/`、`android/`、`ios/`；本地构建输出目录 `dist/` 已加入 `.gitignore`。

## 快速开始

### 1. 两台 Windows 电脑

1. 两台电脑分别运行 `LanDesk-Windows.exe`（无需安装）。
2. **被控电脑**点击“开启被控”。首次开启时允许 Windows 防火墙访问**专用网络**；若误点取消，可右键以管理员身份运行 `allow_firewall.bat`，或手动放行 `LanDesk.exe`。
3. 记下界面显示的局域网地址（如 `192.168.1.20:8765`）。默认**无需密码**，局域网内直接连接。
4. **控制电脑**在“发现的电脑”中选择，或手动输入 IP/端口；选择控制/仅观看模式后点击“连接”。
5. 控制端工具栏：
   - 刷新率 60–240 fps（默认 120）；显示器下拉；画质下拉；音频/麦克风开关；“更多”菜单包含发送文字/文件、Win/Alt+Tab/任务管理器、聊天、终端、远端文件列表/下载、发送图片剪贴板、批注、录制、锁定/重启/关闭/睡眠/注销、WOL、分辨率/编码/色彩/硬件编码。
   - 连接前可点“连接设置”配置密码、TOTP、TLS/指纹、编码、画质、分辨率、色彩、硬件编码、码率、显示器、音频/麦克风、高延迟屏蔽输入阈值。
   - 控制端“安全与高级设置”可配置被控端密码/TOTP/审批/TLS/多控制端/权限/隐私屏/静音/自动锁屏/物理键鼠锁定/隐藏壁纸/防休眠/水印/录制/文件根目录/设备别名/Web 控制端/开机自启动，并可打开审计日志、录制目录、显示连接二维码、检查更新。
6. 控制模式下点击画面即可操作鼠标键盘；`F11` 真全屏。中文输入用“发送文字”或直接输入法（控制端会发送 Unicode 文字）。
7. **文件**：拖拽文件/文件夹到控制端窗口或“发送文件”上传到被控端 `下载\LanDesk`；在“更多 → 远程文件列表/下载”浏览被控端允许目录并下载（支持断点续传）。
8. **剪贴板**：文字约 0.5 秒内双向同步；图片剪贴板每约 4 秒检测并同步（控制端“更多 → 发送图片剪贴板”可手动发送）。
9. **仅观看模式**：只接收画面/剪贴板/音频，不发送任何鼠标、键盘、文件、麦克风或剪贴板写入；被控端服务端强制校验。

### 2. 浏览器 Web 控制端

1. 在被控端“安全与高级设置 → 文件与集成”勾选“启用浏览器 Web 控制端”，端口默认 8767（修改后立即生效）。
2. 同一局域网浏览器打开 `http://被控端IP:8767/`（若开启 TLS 则为 `https://被控端IP:8767/`，需在浏览器中信任自签证书）。
3. 输入被控端 IP/端口（默认 8765）、模式、密码/TOTP（如启用）、TLS 选项，点击连接。
4. 页面支持画面、鼠标/键盘/滚轮/文字、剪贴板文字、聊天、终端、远端文件列表/上传/下载、电源操作、画质/分辨率/显示器切换、全屏。
5. Web 端固定使用 JPEG 画面；音频/麦克风/批注/图片剪贴板请使用 Windows 控制端。

### 3. 安卓手机 / 电视

1. 安装 `LanDesk-Android.apk`（Android 7.0+，允许未知来源；电视含 Leanback 入口）。
2. 与 Windows 被控端同一局域网；打开后等待发现或手动输入 IP/端口，选择刷新率和控制/仅观看模式，点击连接。
3. 触控：单指拖动=移动指针；单指点击=左键；单指长按=左键按住（可拖动）；双指点击=右键；双指长按=右键按住；三指上下滑=滚轮；双击后按住拖动=左键拖拽；双指捏合=缩放 100–400%；放大后双指拖动/指针到边缘=平移。
4. 顶部“收起”进入真全屏；“键盘”直接弹出系统键盘（无输入框），上方有“手机键盘/电脑键盘/收起”和快捷键栏；“电脑键盘”切换底部半屏 PC 键盘面板；“工具”包含刷新率、复制/粘贴/剪切/撤销/全选/保存、显示桌面/资源管理器/运行/锁定/切换输入法/关闭窗口/截图、任务管理器/Alt+Tab/Win/Esc/Tab/回车/退格、右键、缩放、发送文件、手动发送剪贴板、断开。
5. 电视遥控器：方向键移动指针，OK=左键，返回/菜单=远程工具；无软键盘时点“键盘”直接打开电脑键盘面板。

### 4. iPhone / iPad（TrollStore / 巨魔）

1. 将 `LanDesk-iOS.ipa` 传到已安装 TrollStore 的设备（iOS 14.0+，arm64），在 TrollStore 中安装。
2. 首次打开允许“本地网络”；等待发现或手动输入 IP/端口，选择刷新率和模式后连接。
3. 触控、真全屏、直接系统键盘、电脑键盘面板、快捷键栏、剪贴板同步、文件上传与 Android 端一致；首次读取剪贴板时 iOS 16+ 可能弹出“允许粘贴”。

## 安全与权限说明

- **默认兼容旧行为**：默认不设密码、不启用 TLS、不要求审批，使用 `ws://` 明文 WebSocket；请只在可信局域网使用，**不要将端口映射到公网**。
- **可选安全**：
  - 访问密码：服务端发随机 nonce，客户端回 `SHA-256(nonce:password)`；也兼容直接密码字段（Web 端使用）。
  - TOTP：标准 Base32 密钥、6 位、30 秒窗口 ±1；设置界面可生成新密钥并显示当前验证码。
  - 连接审批：开启后新连接先收到 `approval_pending`，被控端弹窗批准/拒绝，超时 60 秒拒绝。
  - TLS：首次开启自动生成自签证书（`%APPDATA%\LanDesk\certs`），客户端可校验 SHA-256 证书指纹；Web 端在 TLS 下使用 HTTPS/WSS。
  - 审计日志：`%APPDATA%\LanDesk\logs\audit.jsonl`，记录连接、认证失败、审批、文件、终端、电源、录制、隐私操作等。
  - 权限：输入、剪贴板、文件、音频、麦克风、终端、电源、录制、批注、聊天、WOL 可分别关闭；关闭后服务端拒绝并提示。
  - 多控制端：默认单控制端，其他控制请求自动降为仅观看；开启“允许多个控制端同时控制”后多个控制端可同时操作。
- **仅观看强制生效**：仅观看连接不发送输入/文件/麦克风/剪贴板写入；服务端校验控制端身份与权限；被控端关闭“允许控制端操作鼠标键盘”后已连接控制端立即降级并中止文件传输。
- **文件安全**：上传只保存到被控端 `下载\LanDesk`，过滤 `..`、绝对路径、盘符、非法字符和保留设备名，重名自动加 `(1)`；下载/文件列表限制在允许目录（默认用户主目录，可在设置中配置分号分隔的目录）；临时文件在 `.landesk_tmp`。
- **隐私屏**：本机显示黑色置顶遮罩，使用 `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` 从屏幕捕获中排除，远程仍能看到桌面；按 `Esc` 可紧急退出。仅在至少一个客户端连接时显示。
- **物理键鼠锁定**：使用 Win32 `BlockInput`，仅在存在控制端时生效，最后一个控制端断开/被控停止时自动解除；需要相应权限，失败时不影响其他功能。
- **移动端不可被控**：Android/iOS 只包含 WebSocket 客户端，不监听端口，无被控服务；iOS 使用最小 entitlements（不含 `get-task-allow`）。

## 常见问题

- **发现不到电脑**：确认同一网段、未开 AP/访客隔离、防火墙已放行；可手动输入 IP/端口。
- **连接被拒绝/超时**：确认被控已开启、IP/端口正确、防火墙放行；若被控开启密码/TOTP/审批/TLS，请在控制端“连接设置”填写对应信息；旧移动端不支持这些安全选项，请关闭或使用 Windows/Web 控制端。
- **中文输入**：Windows 控制端“发送文字”或直接输入法；Android/iOS 直接系统键盘/电脑键盘面板；Web 端“输入文字发送到远端”。
- **Ctrl+Alt+Del**：Windows 安全限制不允许普通应用模拟；请用“任务管理器”（Ctrl+Shift+Esc）。
- **Win/Alt+Tab**：本地系统会拦截，请用工具栏/“更多”菜单/快捷键栏按钮。
- **多显示器**：被控端枚举所有显示器；控制端工具栏或“更多”菜单选择显示器，鼠标坐标映射到所选显示器；Web 端顶部下拉选择。默认显示器 1。
- **画质/编码**：默认 H.264 低延迟；可选 HEVC/AV1/JPEG 回退；4:4:4 适用于 H.264/HEVC（AV1 自动 4:2:0）；硬件编码优先 NVENC/QSV/AMF，失败自动回退软件；码率上限 0=自动。JPEG 回退仍支持自适应质量 80–100。
- **音频/麦克风**：被控端使用系统回环采集（soundcard），控制端播放 Opus；麦克风仅控制端可用。若设备没有默认扬声器/麦克风会静默失败，不影响画面。
- **文件下载/上传**：下载在“更多 → 远程文件列表/下载”；上传拖拽或“发送文件”；重名自动改名；断点续传依赖 `.landesk_tmp` 临时文件。
- **Web 控制端打不开**：确认设置中已启用、端口未被占用、防火墙放行 TCP 8767；TLS 下浏览器需信任自签证书。
- **录制文件在哪**：被控端 `%USERPROFILE%\Videos\LanDesk`；控制端本地录制在控制端同目录。设置界面可打开录制目录。
- **杀毒软件误报**：PyInstaller 单文件可能误报；可添加信任或从源码运行。

## 从源码运行与构建

### Windows

环境：Windows 10/11 x64、Python 3.12、依赖见 `windows/requirements.txt`。

```bat
cd windows
pip install -r requirements.txt
python landesk.py
```

CLI：

```bat
python landesk.py --version
python landesk.py --selftest
python landesk.py --host --port 8765 --web --web-port 8767
python landesk.py --probe 192.168.1.20 --port 8765 --mode view
```

打包单文件：

```bat
cd windows
build_windows.bat
```

生成 `windows\dist\LanDesk.exe`。

测试：

```bat
cd windows
python -m unittest tests.test_core -v
python -m unittest tests.test_v2 -v
python tests\test_viewer_events.py
python tests\test_gui_flow.py
python tests\test_real_input.py
```

### Android

环境：JDK 17、Android SDK（platform 34、build-tools 34.0.0）、Gradle Wrapper 8.9。

```bash
cd android
./gradlew testDebugUnitTest assembleDebug
./gradlew assembleRelease
```

签名环境变量（不提供时 release 未签名）：`LANDESK_KEYSTORE`、`LANDESK_STORE_PASSWORD`、`LANDESK_KEY_ALIAS`、`LANDESK_KEY_PASSWORD`。

### iOS（Windows 交叉编译）

环境：Git for Windows、Python 3、TheosWin（LLVM 19 + iOS 16.5 SDK + `ldid`）。

```bash
cd ios
bash build_ios.sh
```

生成 `ios/LanDesk-iOS.ipa`；`ios/entitlements.plist` 不含 `get-task-allow`。

## 技术实现

- **Windows**：Python 3.12 + Tkinter；`websockets` 服务/客户端（关闭 permessage-deflate、放大写缓冲）；`dxcam`（主显示器）/ `mss` / `Pillow` 捕获；`PyAV`（libx264/libx265/libsvtav1 + NVENC/QSV/AMF 回退）编码，`libdav1d` 解码 AV1；`soundcard` + `libopus` 音频；`cryptography` 自签证书；`qrcode` 连接二维码；`tkinterdnd2` 拖拽；`ctypes` Win32 输入/剪贴板/隐私屏/静音/锁屏/壁纸/防休眠；`http.server` 提供内置 Web 控制端；PyInstaller 单文件打包。
- **Web**：单页 HTML/CSS/JS，原生 WebSocket + Canvas 绘制 JPEG 帧；支持认证、键鼠、聊天、终端、文件列表/上传/下载、电源、画质/分辨率/显示器切换。
- **Android**：Java + 原生控件；OkHttp 3.14.9 WebSocket；H.264 MediaCodec 硬件解码（失败回退 JPEG）；自定义触控/键盘/电脑键盘面板/剪贴板/文件选择器；UDP 发现；Gradle 8.9 + AGP 8.5.2。
- **iOS**：Objective-C + UIKit；`NSURLSessionWebSocketTask`；`AVSampleBufferDisplayLayer` + VideoToolbox H.264 解码（失败回退 JPEG）；自定义触控/键盘/剪贴板/文件选择器；BSD UDP 发现；TheosWin 交叉编译 + `ldid` 签名。
- **协议 v2**：
  - 发现：UDP 8766，`LANDESK_DISCOVER_V1` 广播，主机单播回复 JSON（含 tls/fingerprint/mac/version/monitors/auth_required/approval_required/web_port/web_client）。
  - 连接：WebSocket TCP 8765（可选 TLS）；服务端先发 `challenge`（nonce/auth_required/totp_required/approval_required/tls/fingerprint）；客户端回 `auth`（mode/name/fps/codec/quality/resolution/color_mode/hardware/bitrate_kbps/monitor/audio/mic/password 或 response/totp）；服务端回 `approval_pending`（如启用审批）→ `hello_ok` 或 `error`。
  - 画面：20 字节头 + payload；`LDF1` JPEG、`LDH1` H.264、`LDH2` HEVC、`LDH3` AV1（Annex B/OBU 访问单元）。
  - 音频：`LDA1` 系统音频 Opus、`LDM1` 麦克风 Opus；20 字节头（magic/seq/sample_rate/channels/payload_len）。
  - 文件：`file_offer`/`file_accept`/`file_error`/`file_end`/`file_received`/`file_cancel`/`file_batch_end`/`file_batch_done`；`file_probe`/`file_probe_result` 断点续传；`file_list`/`file_list_result`；`file_download_request` → `file_offer(direction=download)` → `file_accept(offset)` → `LDFF` 块 → `file_end`；二进制块 `LDFF` + 4 字节 transfer_id + ≤64 KB 数据。
  - 控制：`set_fps`/`fps_changed`、`set_video`/`video_changed`、`set_monitor`/`monitor_changed`、`set_audio`/`audio_changed`、`set_mic`/`mic_changed`、`keyframe`、`ping`/`pong`、`clipboard`/`clipboard_image`、`chat`、`annotation`、`terminal`/`terminal_result`、`power`/`power_result`、`wol`/`wol_result`、`stats`、`mode_changed`、`toast`。

## 验证记录

已实际验证（本机 Windows 11 x64，2026-12）：

- `tests.test_core` 21 项通过（协议/帧/文件块/按键映射/无密码连接/默认 120 fps/fps 切换/自适应 JPEG/仅观看拦截/单控制端/撤销控制/剪贴板/文件保存与路径清洗/RemoteClient 发文件/断开/端口冲突/真实捕获）。
- `tests.test_v2` 19 项通过：协议 v2 帧/音频/规范化；TOTP/密码/URI/QR/审计/MP4 录制；H.264/HEVC/AV1 × 4:2:0/4:4:4 编解码与强制关键帧；密码+TOTP 认证；审批批准/拒绝；权限拒绝与恢复；多控制端；聊天/批注/终端/电源/WOL；文件列表/下载/断点续传/上传续传；剪贴板图片；音频/麦克风二进制流（假设备）；录制与视频设置；TLS 指纹校验；Web 控制端 HTTP。
- `tests.test_viewer_events`、`tests.test_gui_flow`、`tests.test_real_input` 通过（真实 Win32 输入注入、GUI 控制/仅观看/撤销控制、全屏、拖拽注册、剪贴板自动同步）。
- 真机功能验证：隐私屏 `SetWindowDisplayAffinity` 返回 `0x11`，屏幕捕获仍能看到桌面（本机黑屏不进入捕获）；`AudioMute` 静音/恢复成功；`SessionRecorder` 输出可播放 MP4；`soundcard` 回环/麦克风采集可用；NVENC H.264/HEVC/AV1 编码成功并可解码；AV1 解码使用 `libdav1d` 单线程实时输出；TLS + 密码 + TOTP 端到端连接成功；审批流程端到端成功。
- 浏览器 Web 控制端用无头 Chrome 实测：连接、JPEG 画面渲染（1920×1080）、聊天、终端 `echo web-ok`、远端文件列表（87 项）均通过，无控制台错误。
- `python landesk.py --selftest` 通过：H.264/HEVC/AV1 编解码、Opus 编解码、TOTP、真实抓屏 1920×1080。

未在真实硬件上验证的项目：

- 物理安卓电视/手机（此前在 Android 11 模拟器验证；v2.0 移动端仅更新版本号，未重新跑模拟器）。
- 物理 iPhone/iPad 运行 iOS IPA（Windows 交叉编译，无 macOS/Xcode/iOS 设备；v2.0 仅更新版本号，未真机验证）。
- 两台独立 Windows 电脑通过物理局域网连接（本机回环验证）。
- 从资源管理器真实拖拽文件到控制端窗口（已验证 tkdnd 加载与协议端到端，未做真实鼠标拖拽自动化）。
- 物理键鼠锁定 `BlockInput` 的实际锁定效果（需要管理员权限，未在自动化中启用以免锁死本机）。
- 多显示器真实切换（本机单显示器，已验证枚举/协议/坐标映射代码路径）。
- 高延迟屏蔽输入阈值（已验证逻辑，未在真实高延迟网络下手测）。
