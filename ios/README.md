# LanDesk iOS 控制端

iPhone / iPad 上的 LanDesk 控制端（仅控制端，不能被控），通过 TrollStore（巨魔）安装。

## 功能

- 自动发现局域网内的 Windows 被控端（UDP 8766），也支持手动输入 IP / 端口；**无需密码**。
- 控制模式 / 仅观看模式；单控制端由 Windows 被控端强制校验。
- **指针式触控**（鼠标不跟随手指）：单指拖动相对移动指针、单指点击左键、单指长按左键按下并保持（抬起时左键抬起，长按后可继续拖动）、双指点击右键、双指长按右键按下并保持（抬起时右键抬起）、三指上下滑动滚轮、双击后按住拖动拖拽。
- **画面缩放**：双指捏合缩放（100%–400%），放大后双指拖动平移画面；把指针移到画面边缘时画面会自动向该方向平移；顶部“缩放”按钮可放大 / 缩小 / 还原 100%。
- **只显示箭头光标**（不再显示圆圈）。
- **顶部控制栏可收起/展开**：点“收起”隐藏整栏，只留角落“展开”按钮，进入**真全屏**：隐藏状态栏 / Home 指示条，画面按比例铺满屏幕（`AVLayerVideoGravityResizeAspectFill`，不留黑边，超出部分可把指针移到屏幕边缘自动平移查看）；点“展开”恢复控制栏和适应屏幕模式。
- 顶部“键盘”**直接弹出系统键盘，不出现输入框**；输入的文字、退格、回车直接发送到电脑（支持中文输入法组合输入）；键盘上方显示**“手机键盘 / 电脑键盘 / 收起”切换栏和快捷键栏**（Esc、Tab、Ctrl+C、Ctrl+V、Ctrl+Z、←↑↓→、Win、Alt+Tab，可横向滑动）；点“电脑键盘”切到底部半屏 PC 键盘面板（顶部有“手机键盘 / 收起”，上方仍可看到远程画面），点“手机键盘”切回系统键盘，点“收起”或点画面收起键盘。
- **首页选择刷新率**（默认 120 fps，可选 60 / 90 / 120 / 144 / 165 / 180 / 240 fps）；连接后可在“工具 → 刷新率”实时修改。
- **电脑键盘面板**：底部半屏面板（不遮挡上方远程画面），完整 PC 按键 + Ctrl / Alt / Shift / Win 修饰键，可发送组合键；顶部可切回手机键盘或收起。
- 远程工具扩展：键盘、刷新率、复制/粘贴/剪切/撤销/全选/保存、显示桌面/文件资源管理器/运行/锁定电脑/切换输入法/关闭窗口/截图、Win、Alt+Tab、任务管理器、Esc、Tab、回车、退格、右键、画面缩放。
- 剪贴板自动双向同步（仅观看模式只接收）；iOS 16+ 首次读取可能弹出系统“允许粘贴”提示。
- 远程工具 → 发送文件到电脑：系统文件选择器，可多选，上传到电脑 `下载\LanDesk`。
- **H.264 低延迟视频**：优先协商 H.264，使用 `AVSampleBufferDisplayLayer` + `VideoToolbox` 硬件解码（Annex B 转 AVCC、SPS/PPS 生成 `CMVideoFormatDescription`、`CMSampleBuffer` 入队）；解码失败自动发送 `set_codec: jpeg` 回退 JPEG。被控端默认 H.264（libx264 ultrafast/zerolatency，CRF 20，无 B 帧）；旧控制端回退 JPEG 90 + 4:2:0，带宽不足时在 80–100 之间调整质量并跳帧，分辨率不变。

## 构建（Windows，无需 macOS / Xcode）

依赖 [TheosWin](https://github.com/CacheW/TheosWin)（LLVM 19 + iOS 16.5 SDK + ldid）。安装后：

```bash
cd ios
bash build_ios.sh
```

输出 `ios/LanDesk-iOS.ipa`。脚本会：

1. 用 `clang -target arm64-apple-ios14.0` 编译 `main.m`、`LanDeskSession.m`、`HomeViewController.m`、`ViewerViewController.m`、`RemoteView.m`。
2. 链接 `UIKit`、`Foundation`、`CoreGraphics`、`UniformTypeIdentifiers`、`AVFoundation`、`CoreMedia`、`VideoToolbox`、`CoreVideo`。
3. 用 `ldid -S entitlements.plist` 写入最小 entitlements（不含 `get-task-allow`，避免 iOS 16+ 额外要求开发者模式）。
4. 打包 `Payload/LanDesk.app` 为 IPA。

## 安装

把 `LanDesk-iOS.ipa` 传到已安装 TrollStore 的设备，在 TrollStore 中打开并安装。支持 iOS 14.0 及以上 arm64 设备（TrollStore 支持范围以 TrollStore 版本为准）。

首次打开请允许“本地网络”权限；若没有弹出，可到“设置 → 隐私与安全性 → 本地网络”中打开 LanDesk。

## 说明

- 本机没有 macOS / Xcode / iOS 设备，因此 IPA 只完成了交叉编译、链接、ldid 签名、IPA 结构校验和 clang 静态分析，未在真机上运行验证；H.264 硬件解码、真全屏、箭头光标、直接键盘、键盘切换栏/快捷键栏、单指/双指点击与长按、三指滚轮、刷新率选择、电脑键盘面板和扩展工具均需通过 TrollStore 安装后实测。
- 剪贴板自动同步依赖 `UIPasteboardChangedNotification` 和前台读取剪贴板；iOS 16+ 首次读取会弹出系统“允许粘贴”提示，这是系统行为。
- 文件上传使用 `UIDocumentPickerViewController` 的 `asCopy:YES`，文件会先复制到应用临时目录再上传。
