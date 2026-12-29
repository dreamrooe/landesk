# LanDesk macOS 端

macOS 上的蓝桌 LanDesk 客户端，目标是提供与 Windows 端一致的 IP 直连控制端，并在本机可授予权限时提供 macOS 被控能力。当前为社区预览版，作者没有真实 Mac 测试机，以下边界请测试后反馈。

## 当前实现

### 控制端

- 连接对方 IP:端口、[IPv6]:端口 或 landesk:// / landesk+tls:// 链接；地址和端口仍以 IP 直连为准，不提供云账号或扫码登录。
- 左侧导航：我的设备、全部设备、远程协助、收藏设备、设置；卡片式主界面、顶部状态信息，整体信息架构对齐 UU 远程 macOS 版的左侧导航 + 卡片主界面 + 会话顶栏/控制中心，但不使用 UU 的 logo、素材或文案。
- 设备列表、最近连接、收藏、本地保存；所有地址展示默认脱敏：IPv4 只露最后一段，IPv6 全部隐藏，地址旁提供“显示 / 复制”，复制始终复制完整地址。
- 远程画面查看：默认 JPEG 画面，也支持 H.264 / HEVC 解码（取决于本机 PyAV/VideoToolbox 支持情况）。
- 鼠标移动、左右/中键、滚轮、键盘、组合键、中文文本输入；Touchpad/鼠标位置按远端画面比例映射。
- 剪贴板双向同步（连接后自动发送本机剪贴板文本；远端剪贴板自动写入本机）。
- 文件传输：会话控制中心“发送文件”选择本机文件上传到远端；远程文件窗口可浏览远端目录并下载文件。
- 全屏、窗口缩放、适应窗口、100% / 放大 / 缩小。
- 控制中心：全屏/缩放、刷新率、画质、编码、文件、剪贴板、远端地址掩码显示/复制。

### 被控端

- 复用 Windows 端共享的 landesk_core.host_server WebSocket 协议、认证、屏幕流、文件/剪贴板/控制消息处理。
- macOS 平台实现：
  - 屏幕采集：Quartz CGDisplayCreateImage + Pillow/numpy（不是 CGDisplayStream，属于轮询式采集，帧率/CPU 表现需要真实 Mac 验证）。
  - 键鼠注入：Quartz CGEvent（鼠标、滚轮、键盘、组合键、Unicode 文本事件）。
  - 剪贴板：AppKit NSPasteboard（文本/图片）。
  - 多显示器：Quartz 显示器列表；支持显示器选择。
- 首次开启被控需要在 macOS“系统设置 → 隐私与安全性”中授予“屏幕录制”和“辅助功能”权限，然后重启应用；具体提示因系统版本而异。

## 当前限制（未实现/未验证）

- 没有真实 Mac 测试机：控制端/被控端、屏幕采集、Quartz 输入注入和 PyInstaller 打包均未在本机 macOS 上运行验证；发布后需要社区测试反馈。
- 帧率与编码：macOS 采集采用 Quartz 轮询 + 共享 PyAV 编码，不能保证 Windows 端 2.5K/120fps 的水平；默认控制端使用 JPEG 画面。H.264/HEVC 解码取决于 av/VideoToolbox 构建。
- 音频/麦克风：macOS 端未实现音频播放/采集，未包含 soundcard 依赖。
- 游戏手柄：未实现手柄注入，手柄按钮不会生效。
- 端口映射 / 远程唤醒等 Windows 系统级能力未在 macOS 被控端实现；Windows 共享 HostServer 中相关功能若依赖 Windows API 会返回失败或无操作。
- 隐私屏 / 静音 / 物理输入锁定 / 壁纸隐藏 / 防休眠在 macOS 下是 no-op 兼容实现，不宣称支持。
- 录制未实现。
- 系统级电源操作（锁屏/关机/重启/睡眠）通过 pmset/AppleScript 尽力实现，受系统权限限制，不能保证全部成功。
- 签名与公证：CI 仅构建未签名 .app/.dmg/.zip（ad-hoc/未签名取决于 PyInstaller 输出）；首次打开可能被 Gatekeeper 拦截，需要右键打开或自行签名/公证。
- 架构：GitHub Actions macos-latest 生成的是该 runner 的默认架构产物（当前通常为 arm64），未在 CI 中做 universal2 / Intel 双架构构建。

## 构建（在 macOS 上执行）

依赖清单：macos/requirements-macos.txt（Python 3.12 推荐）。

~~~bash
cd /path/to/landesk-github
bash macos/build_macos.sh
~~~

脚本会：

1. 安装 requirements-macos.txt；
2. 用 macos/LanDeskMac.spec 执行 PyInstaller，生成 dist/LanDesk.app；
3. 用 hdiutil 生成 dist/LanDesk-macOS.dmg，并生成 dist/LanDesk-macOS.zip。

如果系统没有 hdiutil（非 macOS 环境），脚本仍会生成 zip 并跳过 dmg。

## GitHub Actions 自动构建

工作流：.github/workflows/build-macos.yml

- 手动触发（workflow_dispatch）或推送 v* 标签时，在 macos-latest 上执行；
- 自动安装依赖、运行 bash macos/build_macos.sh；
- 上传 LanDesk-macOS.dmg 和 LanDesk-macOS.zip 作为 Actions artifact；
- 当触发源是 v* tag 时，自动作为 GitHub Release 附件上传。

## 在 Windows 上可执行的检查

macOS UI/Quartz 部分无法在 Windows 运行，但以下纯逻辑检查可在 Windows、macOS、Linux 执行：

~~~bash
python -m py_compile macos/landesk_mac/logic.py macos/landesk_mac/app.py macos/landesk_mac/macapi.py macos/landesk_mac/capture_mac.py macos/landesk_mac/input_mac.py macos/landesk_mac/gamepad_mac.py macos/landesk_mac/host_compat.py
python macos/tests/test_logic.py
~~~

## 文件结构

~~~text
macos/
├─ landesk_entry.py           PyInstaller 入口
├─ LanDeskMac.spec            PyInstaller .app 配置
├─ build_macos.sh             依赖安装 + .app + dmg/zip
├─ requirements-macos.txt     依赖清单
├─ landesk_mac/
│  ├─ app.py                  主窗口 + 远程会话窗口（Tkinter）
│  ├─ logic.py                地址掩码 / URL 解析 / 本地 IP
│  ├─ macapi.py               Quartz/AppKit 平台 API
│  ├─ capture_mac.py          Quartz 屏幕采集
│  ├─ input_mac.py            Quartz 键鼠注入
│  ├─ gamepad_mac.py          手柄占位（未实现）
│  └─ host_compat.py          复用共享 HostServer 并注入 macOS 平台模块
└─ tests/test_logic.py        可在 Windows 执行的纯逻辑测试
~~~
