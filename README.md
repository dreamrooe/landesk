# LanDesk 局域网远程桌面

LanDesk 是一套只在局域网内使用的远程桌面软件：Windows 电脑可以作为**被控端**，也可以作为**控制端**（控制 / 仅观看）；安卓手机、安卓电视、iPhone / iPad 只能作为**控制端**，不能被其他设备控制。

## 功能一览

| 端 | 角色 | 支持功能 |
| --- | --- | --- |
| Windows（`LanDesk-Windows.exe`） | 被控端 | 开启 / 停止被控、服务端口、允许 / 禁止控制端操作、已连接设备列表（显示各控制端请求的 fps）、断开指定 / 全部设备、**接收控制端发送的文件**（保存到 `下载\LanDesk`）、**剪贴板自动双向同步**、打开接收文件夹；**无需密码**；刷新率由控制端选择（默认 120 fps，可选 60–240 fps）；优先使用 **H.264 低延迟视频（libx264 ultrafast/zerolatency，CRF 20）**，不支持 H.264 的旧控制端自动回退 **JPEG 90 + 4:2:0**；JPEG 回退时带宽不足会自动在 80–100 之间调整质量并跳帧，分辨率保持原始 |
| Windows（同一个 exe） | 控制端 | 自动发现局域网电脑、手动 IP 连接、**控制模式**、**仅观看模式**、**工具栏选择刷新率（默认 120 fps，可选 60–240 fps，当前连接实时生效）**、**H.264 解码**、**真全屏（F11 隐藏工具栏/状态栏，画面铺满屏幕）**、发送文字（支持中文）、Win / Alt+Tab / 任务管理器快捷键按钮、**拖拽文件 / 文件夹到窗口发送**、发送文件按钮、**剪贴板自动双向同步** |
| Android 手机 / 电视（`LanDesk-Android.apk`） | 仅控制端 | 自动发现电脑、手动 IP 连接、**控制模式**、**仅观看模式**、**首页选择刷新率（默认 120 fps，可选 60–240 fps）**、**H.264 硬件解码（MediaCodec，失败自动回退 JPEG）**、**真全屏（收起顶栏后隐藏系统栏，画面铺满屏幕，可边缘平移）**、**指针式触控**（单指拖动移动指针，不跟随手指）、**只显示箭头光标（无圆圈）**、**单指点击=左键 / 双指点击=右键 / 单指长按=左键长按 / 双指长按=右键长按 / 三指滑动=滚轮**、**双指捏合缩放画面**（最高 400%，放大后双指拖动平移、指针到边缘自动平移画面）、电视遥控器方向键操作、**点击“键盘”直接弹出系统键盘（无输入框，输入即发送）**，键盘上方集成**“手机键盘 / 电脑键盘 / 收起”切换栏和快捷键栏**（Esc、Tab、Ctrl+C/V/Z、方向键、Win、Alt+Tab），可切换到**底部半屏电脑键盘面板**（完整 PC 按键 + Ctrl/Alt/Shift/Win 组合键，上方仍可看到远程画面）、**远程工具扩展**（键盘、刷新率、复制/粘贴/剪切/撤销/全选/保存、显示桌面/资源管理器/运行/锁定/切换输入法/关闭窗口/截图、Win/Alt+Tab/任务管理器/Esc/Tab/回车/退格/右键等）、**剪贴板自动双向同步**、**远程工具 → 发送文件到电脑**（系统文件选择器，可多选）；**不包含任何被控服务，不能被控** |
| iPhone / iPad（`LanDesk-iOS.ipa`，TrollStore 安装） | 仅控制端 | 自动发现电脑、手动 IP 连接、**控制模式**、**仅观看模式**、**首页选择刷新率（默认 120 fps，可选 60–240 fps）**、**H.264 硬件解码（AVSampleBufferDisplayLayer + VideoToolbox，失败自动回退 JPEG）**、**真全屏（收起顶栏后隐藏状态栏/Home 指示条，画面铺满屏幕，可边缘平移）**、**指针式触控**（单指拖动移动指针，不跟随手指）、**只显示箭头光标（无圆圈）**、**单指点击=左键 / 双指点击=右键 / 单指长按=左键长按 / 双指长按=右键长按 / 三指滑动=滚轮**、**双指捏合缩放画面**（最高 400%，放大后双指拖动平移、指针到边缘自动平移画面）、**点击“键盘”直接弹出系统键盘（无输入框，输入即发送）**，键盘上方集成**“手机键盘 / 电脑键盘 / 收起”切换栏和快捷键栏**（Esc、Tab、Ctrl+C/V/Z、方向键、Win、Alt+Tab），可切换到**底部半屏电脑键盘面板**（完整 PC 按键 + Ctrl/Alt/Shift/Win 组合键，上方仍可看到远程画面）、**远程工具扩展**（键盘、刷新率、复制/粘贴/剪切/撤销/全选/保存、显示桌面/资源管理器/运行/锁定/切换输入法/关闭窗口/截图、Win/Alt+Tab/任务管理器/Esc/Tab/回车/退格/右键等）、**剪贴板自动双向同步**、**远程工具 → 发送文件到电脑**（系统文件选择器，可多选）；**不包含任何被控服务，不能被控** |

## 成品下载（GitHub Releases）

成品不再提交到源码仓库，统一放在 [Releases v1.0.0](https://github.com/dreamrooe/landesk/releases/tag/v1.0.0)：

- [LanDesk-Windows.exe](https://github.com/dreamrooe/landesk/releases/download/v1.0.0/LanDesk-Windows.exe)：Windows 单文件程序（被控端 + 控制端），Windows 10/11 x64。
- [LanDesk-Android.apk](https://github.com/dreamrooe/landesk/releases/download/v1.0.0/LanDesk-Android.apk)：安卓安装包（手机 + 电视通用，已签名）。
- [LanDesk-iOS.ipa](https://github.com/dreamrooe/landesk/releases/download/v1.0.0/LanDesk-iOS.ipa)：iOS 控制端安装包（iPhone / iPad，TrollStore / 巨魔安装，iOS 14.0 及以上，arm64）。
- [allow_firewall.bat](https://github.com/dreamrooe/landesk/releases/download/v1.0.0/allow_firewall.bat)：Windows 防火墙放行脚本（TCP 8765、UDP 8766，专用网络），右键“以管理员身份运行”。
- [USAGE-zh.txt](https://github.com/dreamrooe/landesk/releases/download/v1.0.0/USAGE-zh.txt)：简明使用说明。
- [LanDesk-1.0.0.zip](https://github.com/dreamrooe/landesk/releases/download/v1.0.0/LanDesk-1.0.0.zip)：以上文件的打包合集，方便拷贝到另一台电脑。

源码在 `windows/`、`android/`、`ios/`；本地构建输出目录 `dist/` 已加入 `.gitignore`，不提交到仓库。

## 快速开始

### 1. 两台 Windows 电脑

1. 在两台 Windows 电脑上分别运行 `LanDesk-Windows.exe`（无需安装）。
2. 在**要被控制的那台电脑**上：
   - 点击“**开启被控**”。
   - 首次开启时 Windows 防火墙会弹窗，请勾选“**专用网络**”并点击“**允许访问**”。如果误点了取消，可右键以管理员身份运行 `allow_firewall.bat`，或在“Windows Defender 防火墙 → 允许应用通过防火墙”中放行 `LanDesk.exe`。
   - 记下界面显示的“**局域网地址**”（例如 `192.168.1.20:8765`）。**无需密码**，局域网内设备输入地址即可连接。
   - 被控端界面**不再设置刷新率**；刷新率由控制端选择（默认 **120 fps**，可选 **60 / 90 / 120 / 144 / 165 / 180 / 240 fps**）。被控端会按已连接控制端请求的最高 fps 采集画面，并在设备列表显示各控制端请求的 fps。
   - 画质默认原始分辨率 + **H.264 低延迟编码（libx264 ultrafast/zerolatency，CRF 20，GOP=fps×2，无 B 帧，关键帧带 SPS/PPS）**；不支持 H.264 的旧控制端自动回退 **JPEG 90 + 4:2:0**。JPEG 回退时带宽不足会在 80–100 之间自动调整质量并跳帧，分辨率保持不变；网络恢复后质量逐步回升到 100。被控端状态栏会在降码率时显示“画质 xx%”。
   - 保持程序运行。界面会显示“已开启 · 等待连接”。
3. 在**用来控制的那台电脑**上：
   - 在“发现的电脑”列表中点击被控电脑（会自动填入 IP 和端口）；如果没有发现，手动输入 IP 和端口。
   - 选择“**控制模式**”或“**仅观看模式**”，点击“**连接**”。
   - 控制模式下，点击画面后即可使用鼠标和键盘；`F11` 切换**真全屏**（隐藏工具栏、状态栏和标题栏，画面按比例铺满屏幕，鼠标坐标同步映射）；中文输入请用工具栏“**发送文字**”。
   - 控制端工具栏有刷新率下拉框（默认 120 fps，可选 60–240 fps），修改后当前连接立即生效；被控端会按控制端请求的 fps 采集。
   - **发送文件**：控制模式下，直接把文件或文件夹从资源管理器拖到控制端窗口；或点击工具栏“**发送文件**”选择文件。文件会保存到被控电脑的 `下载\LanDesk`（即 `%USERPROFILE%\Downloads\LanDesk`），被控端界面会显示接收提示，也可点击“**打开接收文件夹**”查看。重名文件会自动加 `(1)`、`(2)` 后缀，不会覆盖原文件。
   - **剪贴板自动同步**：控制模式下，两台电脑的剪贴板会自动双向同步（复制文字后约 0.5 秒内同步到另一端）；仅观看模式只接收被控端剪贴板，不会向被控端写入。
   - 仅观看模式下只显示画面和接收剪贴板，不发送任何鼠标、键盘、滚轮、文字、文件或剪贴板写入操作。

### 2. 安卓手机 / 电视

1. 将 `LanDesk-Android.apk` 传到手机或电视上安装（需允许“安装未知来源应用”）。支持 Android 7.0 及以上；电视端包含 Leanback 启动入口和 TV 横幅。
2. 确保手机 / 电视与 Windows 电脑在**同一个局域网 / Wi-Fi**。
3. 打开 LanDesk：
   - 等待“发现的电脑”出现，点击电脑条目自动填入 IP 和端口；或手动输入电脑上显示的 IP 和端口。
   - 在“刷新率”下拉框选择目标帧率（默认 **120 fps**，可选 60 / 90 / 120 / 144 / 165 / 180 / 240 fps）；该选择会随连接发送给电脑，也可在连接后通过“工具 → 刷新率”实时修改。
   - 选择“控制模式”或“仅观看模式”，点击“连接”。
4. 手机触控操作（默认“指针式”，鼠标不跟随手指）：
   - 单指拖动 = 相对移动鼠标指针（像笔记本触控板）
   - 单指点击 = 左键单击
   - 单指长按 = 左键按下并保持，抬起时左键抬起（长按后继续拖动可拖拽）
   - 双指点击 = 右键单击
   - 双指长按 = 右键按下并保持，抬起时右键抬起
   - 三指上下滑动 = 滚轮
   - 双击后按住拖动 = 按住左键拖拽（拖窗口、拖文件）
   - 双指捏合 = 缩放画面（100%–400%）；放大后双指拖动 = 平移画面
   - 放大后把指针移到画面边缘 = 画面自动向该方向平移，继续移动指针可看到另一半画面
   - 顶部“缩放”按钮 = 放大 / 缩小 / 还原 100%
   - 顶部控制栏有“收起”按钮：点一下隐藏整栏（只留角落“展开”按钮），进入**真全屏**：隐藏系统栏、画面按比例铺满屏幕（不留黑边，超出部分可把指针移到屏幕边缘自动平移查看）；点“展开”恢复控制栏和适应屏幕模式
   - 顶部“键盘”按钮 = **直接弹出系统键盘，不出现输入框**；输入的文字、退格、回车会直接发送到电脑（支持中文输入法组合输入）；键盘上方显示**“手机键盘 / 电脑键盘 / 收起”切换栏和快捷键栏**（Esc、Tab、Ctrl+C、Ctrl+V、Ctrl+Z、←↑↓→、Win、Alt+Tab，可横向滑动）；点“电脑键盘”切到底部半屏 PC 键盘面板（顶部有“手机键盘 / 收起”，上方仍可看到远程画面），点“手机键盘”切回系统键盘，点“收起”或点画面收起键盘
   - 顶部“工具”按钮 = **键盘**、**刷新率（当前 xx fps）**、复制/粘贴/剪切/撤销/全选/保存、显示桌面/文件资源管理器/运行/锁定电脑/切换输入法/关闭窗口/截图、任务管理器/Alt+Tab/Win/Esc/Tab/回车/退格、右键单击、画面缩放、**发送文件到电脑**、手动发送本机剪贴板、断开连接
   - 画面上的鼠标光标只显示**箭头**，不再显示圆圈。
   - **发送文件**：控制模式下打开“工具 → 发送文件到电脑”，在系统文件选择器中单选或多选文件，确认后上传到电脑的 `下载\LanDesk`。
   - **剪贴板自动同步**：控制模式下，手机复制文字会自动发送到电脑；电脑复制文字会自动写入手机剪贴板（仅观看模式只接收、不发送）。Android 10 及以上系统限制后台读取剪贴板，因此需要保持 LanDesk 在前台；Android 12 及以上首次读取时系统可能弹出“已粘贴”提示，这是系统行为。如自动同步被系统限制，可用“工具 → 手动发送本机剪贴板”兜底。
5. 电视遥控器操作：
   - 方向键 = 移动鼠标指针
   - OK / 确认键 = 左键单击
   - 返回键 / 菜单键 = 打开“远程工具”菜单（可用方向键选择“键盘”“刷新率”“复制/粘贴”等快捷键、“右键单击”“画面缩放”“发送文件到电脑”“手动发送本机剪贴板”“断开连接”）
   - 电视遥控器始终使用指针式操作；触摸屏设备也统一使用指针式，不会出现鼠标跟随手指的情况。
   - 电视没有系统软键盘时，点“键盘”会直接打开**电脑键盘面板**（不出现输入框，也不显示“手机键盘”按钮），用遥控器方向键选择按键即可发送；面板顶部“收起”可关闭。

### 3. iPhone / iPad（TrollStore / 巨魔）

1. 将 `LanDesk-iOS.ipa` 传到已安装 **TrollStore（巨魔）** 的 iPhone / iPad（支持 iOS 14.0 及以上，arm64）。
2. 在 TrollStore 中点击 IPA 选择安装；TrollStore 会完成永久签名并安装到桌面。
3. 首次打开时允许“本地网络”权限（用于发现和连接同一局域网内的 Windows 电脑）。
4. 打开 LanDesk：
   - 等待“发现的电脑”出现，点击电脑条目自动填入 IP 和端口；或手动输入电脑上显示的 IP 和端口。
   - 在“刷新率”按钮选择目标帧率（默认 **120 fps**，可选 60 / 90 / 120 / 144 / 165 / 180 / 240 fps）；该选择会随连接发送给电脑，也可在连接后通过“工具 → 刷新率”实时修改。
   - 选择“控制模式”或“仅观看模式”，点击“连接”。
5. 触控操作（默认“指针式”，鼠标不跟随手指）：
   - 单指拖动 = 相对移动鼠标指针（像笔记本触控板）
   - 单指点击 = 左键单击
   - 单指长按 = 左键按下并保持，抬起时左键抬起（长按后继续拖动可拖拽）
   - 双指点击 = 右键单击
   - 双指长按 = 右键按下并保持，抬起时右键抬起
   - 三指上下滑动 = 滚轮
   - 双击后按住拖动 = 按住左键拖拽（拖窗口、拖文件）
   - 双指捏合 = 缩放画面（100%–400%）；放大后双指拖动 = 平移画面
   - 放大后把指针移到画面边缘 = 画面自动向该方向平移，继续移动指针可看到另一半画面
   - 顶部“缩放” = 放大 / 缩小 / 还原 100%
   - 顶部控制栏有“收起”按钮：点一下隐藏整栏（只留角落“展开”按钮），进入**真全屏**：隐藏系统栏、画面按比例铺满屏幕（不留黑边，超出部分可把指针移到屏幕边缘自动平移查看）；点“展开”恢复控制栏和适应屏幕模式
   - 顶部“键盘” = **直接弹出系统键盘，不出现输入框**；输入的文字、退格、回车会直接发送到电脑（支持中文输入法组合输入）；键盘上方显示**“手机键盘 / 电脑键盘 / 收起”切换栏和快捷键栏**（Esc、Tab、Ctrl+C、Ctrl+V、Ctrl+Z、←↑↓→、Win、Alt+Tab，可横向滑动）；点“电脑键盘”切到底部半屏 PC 键盘面板（顶部有“手机键盘 / 收起”，上方仍可看到远程画面），点“手机键盘”切回系统键盘，点“收起”或点画面收起键盘
   - 顶部“工具” = **键盘**、**刷新率（当前 xx fps）**、复制/粘贴/剪切/撤销/全选/保存、显示桌面/文件资源管理器/运行/锁定电脑/切换输入法/关闭窗口/截图、任务管理器/Alt+Tab/Win/Esc/Tab/回车/退格、右键单击、画面缩放、发送文件到电脑、手动发送本机剪贴板、断开连接
   - 画面上的鼠标光标只显示**箭头**，不再显示圆圈。
   - 控制模式下，手机复制文字会自动发送到电脑；电脑复制文字会自动写入手机剪贴板（仅观看模式只接收、不发送）。iOS 16 及以上首次读取剪贴板时系统可能弹出“允许粘贴”提示，这是系统行为；如自动同步被限制，可用“工具 → 手动发送本机剪贴板”兜底。
   - 发送文件：控制模式下打开“工具 → 发送文件到电脑”，在系统文件选择器中单选或多选文件，确认后上传到电脑的 `下载\LanDesk`。

## 权限与安全说明

- **仅限局域网**：程序使用 `ws://` 明文 WebSocket 传输画面和输入，不加密内容，请只在可信的家庭 / 办公局域网使用，**不要将端口映射到公网**。
- **无需密码**：连接时不再校验访问密码，局域网内设备只要知道 IP 和端口即可连接。请只在可信的家庭 / 办公局域网使用，不要将端口暴露到公网。
- **仅观看强制生效**：
  - 仅观看客户端不会发送输入事件、文件或剪贴板写入。
  - 被控端在服务端强制校验：只有当前控制端且处于控制模式时，才会执行鼠标、键盘、滚轮、文字、剪贴板写入和文件接收；仅观看连接发来的输入、文件请求会被忽略并提示。
  - 被控端取消勾选“允许控制端操作鼠标键盘”后，已连接的控制端会立即被降为仅观看，正在进行的文件传输会被中止，新建连接也强制仅观看。
- **单控制端**：同一时间只允许一个控制端；其他请求控制模式的连接会自动降为仅观看，并在界面提示原因。
- **文件传输安全**：文件只保存到被控电脑的 `下载\LanDesk` 目录；服务端会过滤 `..`、绝对路径、盘符、非法 Windows 字符和保留设备名，防止路径穿越；重名文件自动改名，不覆盖已有文件；传输中的临时文件放在 `.landesk_tmp`，完成或中止后清理。
- **剪贴板自动同步**：被控端每 0.5 秒检查一次本机剪贴板，变化时广播给所有已连接控制端；控制端（Windows / Android / iOS）检测本机剪贴板变化并发送给被控端，同时避免回环重复。仅观看连接只接收、不写入被控端。
- **安卓端不可被控**：APK 只包含 WebSocket 客户端和画面显示 / 输入发送逻辑，不监听任何端口，也没有被控服务。
- **iOS 端不可被控**：IPA 只包含 WebSocket 客户端和画面显示 / 输入发送逻辑，不监听任何端口，也没有被控服务；使用 TrollStore 安装时已用 `ldid` 写入最小 entitlements（不含 `get-task-allow`，避免 iOS 16+ 额外要求开发者模式）。

## 常见问题

- **发现不到电脑**：确认两台设备在同一网段；路由器可能开启了 AP 隔离 / 访客网络隔离；Windows 防火墙未放行。可直接手动输入电脑上显示的 IP 和端口。
- **连接被拒绝 / 超时**：确认被控端已点击“开启被控”；IP、端口正确；防火墙已允许 `LanDesk.exe` 访问专用网络；两台设备在同一局域网。
- **电视用网线连接**：自动发现依赖 UDP 广播，部分电视盒子 / 路由器会拦截广播；此时手动输入电脑 IP 和端口即可。
- **中文输入**：Windows 控制端使用“发送文字”；安卓 / iOS 端点击“键盘”直接弹出系统键盘（无输入框），输入法组合完成后通过 Unicode 注入，不依赖远端输入法；键盘上方可随时切换到“电脑键盘”面板逐键发送；电视端点“键盘”直接打开电脑键盘面板。
- **Ctrl+Alt+Del**：Windows 安全限制不允许普通应用模拟该组合键；可使用“任务管理器”按钮（Ctrl+Shift+Esc）或远程桌面自带功能。
- **Win 键 / Alt+Tab**：本地系统会拦截这些快捷键，所以请使用键盘上方快捷键栏、电脑键盘面板或远程工具中的按钮。
- **多显示器**：被控端会捕获所有显示器拼成的虚拟桌面，画面包含全部屏幕；鼠标坐标按整个虚拟桌面映射。
- **画质与带宽**：默认画质为 **原始分辨率（不缩放）+ H.264 低延迟编码（libx264 ultrafast/zerolatency，CRF 20，无 B 帧）**；不支持 H.264 的旧控制端自动回退 **JPEG 90 + 4:2:0**。刷新率由控制端选择，默认 **120 fps**，可选 **60 / 90 / 120 / 144 / 165 / 180 / 240 fps**。H.264 模式不再使用 1 MB 级 JPEG 帧，1080p 静态桌面约 2–6 KB/帧、运动画面约 10–50 KB/帧，带宽和清晰度都明显优于 JPEG；JPEG 回退时带宽不足会在 80–100 之间自动调整质量并跳帧，分辨率保持不变。本机 1080p 实测：H.264 编码约 1.7–2.0 ms/帧，被控端 240 档原始输出约 210–220 fps（受屏幕变化、CPU 和同时运行的其他程序影响）；Android 11 x86_64 模拟器（软件解码）约 150–160 fps，真机硬件解码通常更高；Windows 控制端本机同进程测试约 130–140 fps（编码+解码共享 CPU），两台电脑分开时更高。请尽量使用 5GHz Wi-Fi 或有线局域网；仅观看连接同样接收画面。
- **拖拽文件没反应**：请确认控制端是“控制模式”，并且拖到控制端窗口内；如果系统拖拽被其他程序拦截，可点击工具栏“发送文件”选择文件。Windows 控制端支持拖拽文件和文件夹（文件夹会递归发送）；Android 端通过“工具 → 发送文件到电脑”选择文件。
- **文件保存在哪里**：被控电脑的 `下载\LanDesk`（`%USERPROFILE%\Downloads\LanDesk`）；被控端界面会显示接收提示，点击“打开接收文件夹”可直接打开。
- **剪贴板不同步**：确认控制端处于控制模式；Android 10+ 需要 LanDesk 在前台，Android 12+ 首次读取会有系统提示；iOS 16+ 首次读取会弹出“允许粘贴”提示；可先用“工具 → 手动发送本机剪贴板”确认连接正常。剪贴板只同步纯文本，不同步图片或文件。
- **iOS 安装 / 打开问题**：确认设备已安装 TrollStore 且系统在支持范围内（iOS 14.0–16.6.1 / 16.7 RC / 17.0，具体以 TrollStore 版本为准）；IPA 为 arm64，不支持 32 位老设备。首次打开若没有“本地网络”权限，请到“设置 → 隐私与安全性 → 本地网络”中打开 LanDesk；若发现不到电脑，可直接手动输入电脑 IP 和端口。
- **杀毒软件误报**：Windows 单文件由 PyInstaller 打包，个别杀毒软件可能误报；可添加信任，或按下方“从源码运行”直接使用 Python 运行。

## 从源码运行与构建

### Windows 端

环境：Windows 10/11 x64、Python 3.12、依赖见 `windows/requirements.txt`。

```bat
cd windows
pip install -r requirements.txt
python landesk.py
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
python tests\test_real_input.py
python tests\test_gui_flow.py
python tests\test_viewer_events.py
```

### Android 端

环境：JDK 17、Android SDK（platform 34、build-tools 34.0.0）、Gradle Wrapper（8.9）。

```bash
cd android
./gradlew testDebugUnitTest assembleDebug
# 发布版（可选：通过环境变量提供签名）
./gradlew assembleRelease
```

签名环境变量（不提供时 release 为未签名包，debug 包可直接安装）：

- `LANDESK_KEYSTORE`：keystore 文件路径
- `LANDESK_STORE_PASSWORD`
- `LANDESK_KEY_ALIAS`
- `LANDESK_KEY_PASSWORD`

### iOS 端（Windows 交叉编译）

环境：Git for Windows、Python 3、TheosWin（LLVM 19 + iOS 16.5 SDK + `ldid`）。安装 TheosWin 后：

```bash
cd ios
bash build_ios.sh
```

生成 `ios/LanDesk-iOS.ipa`。构建脚本使用 `clang -target arm64-apple-ios14.0` 编译 Objective-C 源码，链接 `UIKit / Foundation / CoreGraphics / UniformTypeIdentifiers`，用 `ldid -S entitlements.plist` 写入最小 entitlements，再打包为 IPA。`ios/entitlements.plist` 不含 `get-task-allow`，避免 iOS 16+ 额外要求开发者模式。

## 技术实现

- **Windows**：Python 3.12 + Tkinter 界面；`websockets` 提供 WebSocket 服务 / 客户端（关闭 permessage-deflate、放大写缓冲以降低大帧开销）；屏幕捕获优先使用 `dxcam`（DXGI Desktop Duplication，单显示器），多显示器 / 不可用时回退 `mss` 或 `Pillow`；`PyAV`（内置 FFmpeg / libx264）负责 H.264 编码与解码，默认 `libx264` ultrafast + zerolatency + CRF 20 + 无 B 帧 + 关键帧重复 SPS/PPS；`CaptureWorker` 使用 Windows 1ms 定时器精度和混合等待实现 60–240 fps 目标帧率；H.264 客户端使用有序帧队列，队列溢出时丢弃并强制下一帧关键帧；JPEG 回退使用 `simplejpeg` 90 + 4:2:0，并支持运行时在 80–100 之间调整质量；`tkinterdnd2`（tkdnd 2.10.3）提供系统文件拖拽；`ctypes` 调用 Win32 `SendInput` 注入鼠标键盘、`GetCursorPos`、剪贴板 API；UDP 8766 广播发现；PyInstaller 打包单文件（已收集 tkinterdnd2 / tkdnd、dxcam 的 `_numpy_kernels`、PyAV 的 `av.libs` / FFmpeg DLL 等原生库）。
- **Android**：Java + 原生 Android 控件（无 AndroidX 依赖）；OkHttp 3.14.9 WebSocket 客户端；优先协商 H.264，使用 `MediaCodec` 硬件解码到 `SurfaceView`（`RemoteView` 透明覆盖层只绘制光标，并按画面矩形同步 `SurfaceView` 位置/大小）；解码失败自动发送 `set_codec: jpeg` 回退 `BitmapFactory` JPEG（RGB_565）；自定义 `RemoteView` 处理指针式触控、单指/双指点击与长按、三指滚轮、双指捏合缩放 / 放大后平移、双击拖拽、方向键，并绘制箭头光标；收起顶栏后进入真全屏（隐藏系统栏、按比例铺满屏幕、边缘自动平移）；隐藏 `EditText` + `SHOW_FORCED` + `flagNoExtractUi` 实现直接弹出系统键盘、无输入框；键盘上方 `keyboardBar` 提供“手机键盘 / 电脑键盘 / 收起”和快捷键栏，电脑键盘面板为底部半屏面板（不遮挡上方远程画面），顶部可切回手机键盘；`ClipboardManager.OnPrimaryClipChangedListener` 监听本机剪贴板；`ACTION_OPEN_DOCUMENT` 系统文件选择器上传文件；UDP 广播发现；Gradle 8.9 + AGP 8.5.2。
- **iOS**：Objective-C + UIKit（纯代码界面，无 Storyboard / Xcode 工程依赖）；`NSURLSessionWebSocketTask` 实现 WebSocket 客户端；优先协商 H.264，使用 `AVSampleBufferDisplayLayer` + `VideoToolbox` 硬件解码（Annex B 转 AVCC、`CMVideoFormatDescriptionCreateFromH264ParameterSets`、`CMSampleBuffer` 入队），失败自动发送 `set_codec: jpeg` 回退 `UIImage` JPEG；自定义 `RemoteView` 处理指针式触控、单指/双指点击与长按、三指滚轮、双指捏合缩放 / 放大后平移、双击拖拽，并绘制箭头光标；收起顶栏后进入真全屏（隐藏状态栏 / Home 指示条、`AVLayerVideoGravityResizeAspectFill` 铺满屏幕、边缘自动平移）；隐藏 `UITextField` 实现直接弹出系统键盘、无输入框；键盘上方 `keyboardBar` 提供“手机键盘 / 电脑键盘 / 收起”和快捷键栏，电脑键盘面板为底部半屏面板（不遮挡上方远程画面），顶部可切回手机键盘；`UIPasteboard` + `UIPasteboardChangedNotification` 自动同步剪贴板；`UIDocumentPickerViewController` 选择文件上传；BSD UDP socket 广播发现；在 Windows 上用 TheosWin（LLVM 19 + iOS 16.5 SDK + `ldid`）交叉编译、签名并打包 IPA，无需 macOS / Xcode。
- **协议**：
  - 发现：UDP 8766，`LANDESK_DISCOVER_V1` 广播，主机单播回复 JSON。
  - 连接：WebSocket TCP 8765；服务端先发 `challenge`，客户端回 `auth`（请求模式、设备名、请求的 `fps`、`codec`（`h264` 或 `jpeg`），无需密码）；服务端回 `hello_ok`（含协商后的 `codec`）或 `error`。连接后控制端可发送 `set_fps` 实时修改刷新率，服务端回 `fps_changed`；可发送 `keyframe` 请求关键帧，或发送 `set_codec` 在 H.264 / JPEG 之间切换；被控端按所有已连接客户端请求的最大 fps 采集。
  - 画面：二进制帧，20 字节头 `LDF1` + seq + width + height + payloadLength，后接 JPEG 数据；或 `LDH1` + seq + width + height + payloadLength，后接 H.264 Annex B 访问单元（关键帧带 SPS/PPS）。
  - 输入：JSON 文本消息 `mouse` / `wheel` / `key` / `combo` / `text` / `clipboard`；坐标归一化为 0–1，映射到被控端整个虚拟桌面。
  - 文件传输：JSON `file_offer`（transfer_id、相对路径、大小、batch_id）→ 服务端 `file_accept` / `file_error`；二进制块 `LDFF` + 4 字节 transfer_id + 最多 64 KB 数据；JSON `file_end` → `file_received` / `file_error`；`file_cancel` 中止；`file_batch_end` → `file_batch_done`。仅控制端可发送。
  - 剪贴板自动同步：被控端轮询本机剪贴板并广播 `clipboard`；控制端检测本机变化后发送 `clipboard`；仅观看连接只接收。
  - 统计：每秒发送 `stats`（实际 fps、目标 fps、当前 JPEG 质量、KB/s、连接数）；模式变更发送 `mode_changed`；编解码切换发送 `codec_changed`。

## 验证记录

已实际验证：

- Windows 核心单元测试 21 项通过：协议帧、文件块、按键映射、无密码连接、默认 120 fps、客户端请求 fps 驱动采集、`set_fps` 实时切换、多客户端取最大 fps 与断开重算、自适应 JPEG 质量降低 / 恢复、仅观看拦截、单控制端锁、被控端撤销控制、剪贴板权限、剪贴板自动同步、文件传输保存与路径清洗、仅观看拒绝文件、RemoteClient 发送文件、断开连接、端口冲突、真实屏幕捕获（原始分辨率 / 质量 100 / 4:4:4）。
- Windows H.264 端到端验证通过：本机 HostServer + RemoteClient 协商 `codec=h264`，收到 `LDH1` 帧并解码为 1920×1080 图像；240 档原始输出约 210–220 fps（被控端采集+编码，1080p 桌面约 2–6 KB/帧）；`keyframe` 请求与 `set_codec: jpeg` 回退验证通过（回退后收到约 547 KB 的 JPEG 90 4:2:0 帧）；打包后的 `LanDesk.exe` 自检确认 `h264=true`、抓屏 1920×1080、编码/解码成功（PyAV/FFmpeg/libx264 DLL 已随 exe 打包）。
- Windows 控制端真全屏测试通过：`F11` 后隐藏工具栏/状态栏，画面按比例铺满画布（cover），退出全屏恢复工具栏/状态栏和适应屏幕；`test_viewer_events.py` 全部通过。
- 真实 Win32 输入注入端到端测试通过：远程鼠标点击 Tk 按钮、Unicode 中文文字输入、Ctrl+A 组合键、Backspace 按键。
- Windows GUI 流程测试通过（TkinterDnD 根窗口）：被控端界面已移除刷新率下拉框；控制端连接默认 120 fps；控制端工具栏切换 144 fps 后，被控端设备列表实时显示 144 fps；控制模式连接并渲染画面 → 拖拽目标注册成功 → 仅观看模式 → 被控端关闭控制权限后控制端实时降级；被控端接收文件后界面提示并保存到接收目录。
- 打包后的 `LanDesk.exe` 启动正常；在旧配置 `fps=60` 的情况下，默认客户端连接仍协商为 120 fps，`set_fps` 切到 144 / 240 fps 均生效；H.264 自检通过。
- Android 发布版 APK 已重新构建并通过 v2 签名校验，`testDebugUnitTest` 通过；本轮在 Android 11 x86_64 手机模拟器上验证了：H.264 协商成功并通过 `MediaCodec` 解码显示（模拟器软件解码约 150–160 fps，1080p），收起顶栏后隐藏系统栏、画面按比例铺满屏幕（无黑边，`SurfaceView` 矩形与 `RemoteView` 坐标映射同步），点“展开”恢复顶栏和适应屏幕模式；单指点击发送左键 click；单指长按发送左键 down/up（长按后移动会先 down、再 move、最后 up）；双指点击发送右键 click；双指长按发送右键 down/up；三指滑动发送滚轮 ±120；双指拖动在 100% 时不再发送滚轮/点击；双指捏合放大后画面铺满屏幕（黑边消失）；点击“键盘”直接弹出系统键盘且没有输入框，键盘上方显示“手机键盘 / 电脑键盘 / 收起”切换栏和快捷键栏；输入 `abc`、退格、回车分别发送为 `text a/b/c`、`key backspace`、`key enter`；快捷键栏 Esc、Tab、Ctrl+C、Ctrl+V、Ctrl+Z、←↑↓→、Win、Alt+Tab 均发送对应按键/组合键；点“电脑键盘”切到底部半屏 PC 键盘面板（顶部有“手机键盘 / 收起”，上方仍可看到远程画面），点“手机键盘”切回系统键盘，点“收起”或按返回键关闭键盘并隐藏切换栏；远程工具显示“键盘”“刷新率（当前 120 fps）”“复制 (Ctrl+C)”等，不再单独显示“电脑键盘”；顶部控制栏“收起”后整栏隐藏、左上角出现“展开”按钮，点“展开”恢复；此前还验证过箭头光标、指针式滑动、缩放、放大后指针到边缘自动平移、自动发现、剪贴板双向同步、文件选择器上传、仅观看拦截和被控端撤销控制。**双指放大后拖动平移、双击拖拽尚未通过自动化手势验证，需在真机上手测试。**
- Android TV 无触摸屏时，点“键盘”直接打开电脑键盘面板（不出现输入框，也不显示“手机键盘”按钮）；该分支已编译通过，未在物理电视上逐项手测。
- iOS IPA 已在 Windows 上使用 TheosWin 重新交叉编译成功：Mach-O 64-bit arm64、`LC_BUILD_VERSION` platform=iOS、minOS 14.0，链接 UIKit / Foundation / CoreGraphics / UniformTypeIdentifiers / AVFoundation / CoreMedia / VideoToolbox / CoreVideo，`ldid` 写入最小 entitlements（不含 `get-task-allow`），IPA 结构为 `Payload/LanDesk.app/{LanDesk, Info.plist, 图标}`，clang 静态分析无告警；已加入 H.264 解码（`AVSampleBufferDisplayLayer` + `VideoToolbox`，Annex B 转 AVCC，失败回退 JPEG）、真全屏（收起顶栏后隐藏状态栏 / Home 指示条，`AVLayerVideoGravityResizeAspectFill` 铺满屏幕）、箭头光标、隐藏输入框直接键盘、键盘上方“手机键盘 / 电脑键盘 / 收起”切换栏和快捷键栏、底部半屏 PC 键盘面板（顶部“手机键盘 / 收起”，不遮挡上方远程画面）、顶部控制栏“收起/展开”、单指/双指点击与长按、三指滚轮、首页 / 工具刷新率选择（默认 120 fps）和扩展工具。**iOS 端所有功能尚未在真机 / 模拟器上运行验证。**

未在真实硬件上验证的项目：

- 物理安卓电视 / 手机（在 Android 11 手机模拟器上验证；真实电视的 Leanback 桌面磁贴外观、不同厂商遥控器按键映射可能略有差异；Android TV 无软键盘时的电脑键盘面板分支未在物理电视上逐项手测）。
- 物理 iPhone / iPad 上运行 iOS IPA（本机没有 macOS / Xcode / iOS 设备，无法启动 iOS 模拟器或真机；已完成交叉编译、链接、ldid 签名、IPA 结构校验和静态分析，需通过 TrollStore 安装后实测箭头光标、直接键盘、键盘切换栏/快捷键栏、单指/双指点击与长按、三指滚轮、刷新率选择、电脑键盘面板和扩展工具）。
- 两台独立 Windows 电脑通过物理局域网连接（本机回环 + 模拟器 NAT 验证；协议与真实输入注入已验证）。
- 从 Windows 资源管理器真实拖拽文件到控制端窗口（已验证 tkdnd 原生库随 exe 加载、拖拽目标注册成功、`<<Drop>>` 处理逻辑与文件传输协议端到端；未做真实鼠标拖拽自动化）。
- Android 12 及以上系统的剪贴板隐私提示与后台限制（在 Android 11 模拟器验证；Android 12+ 首次读取可能弹出系统提示）。
- 多显示器、三指滚轮 / 双指长按在物理触摸屏上的手感、Ctrl+Alt+Del（系统限制，不支持）。
