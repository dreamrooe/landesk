# 远程桌面架构对比与 LanDesk 改进报告

> 调研日期：2026-12-31  
> 对象：UU 远程、ToDesk、向日葵、RustDesk、Moonlight / Sunshine、Parsec。  
> 说明：RustDesk、Moonlight / Sunshine 可直接对照开源代码与官方文档；Parsec、ToDesk、向日葵、UU 远程主要依据厂商官方技术文章、帮助中心与公开资料，未公开的编码器内部参数不做臆测。

## 1. 结论摘要

LanDesk 当前已经具备低延迟 H.264/H.265/AV1 编解码、DXGI 采集、虚拟显示器、移动端硬解和简单的反馈自适应；与主流产品相比，差距主要不在“能不能出画面”，而在于**弱网传输与拥塞控制、关键帧生命周期的确定性、控制/视频通道隔离、GPU 零拷贝链路以及 P2P/中继网络**。

本轮优先修复了影响可用性的关键帧卡死问题：

- host 的每个非 JPEG 连接都有独立的关键帧等待状态和超时（0.6 秒），超过后依次重新强制关键帧、重建编码器，约 1.8 秒后降级恢复发送普通帧。
- 新连接建立即强制 IDR，且编码器重建时同步强制关键帧；队列满不再让整个编码器停止为该编码格式出帧。
- CaptureWorker 增加线程自愈：采集线程或编码线程意外退出后，`set_active(True)` 或统计循环会重新拉起。
- `VideoEncoder.force_keyframe()` 在 libx264 / libx265 / libsvtav1 与 NVENC 路径上均验证下一包为关键帧；若硬件编码器忽略帧级强制，则自动重建编码上下文再编码一次。
- 客户端增加无画面看门狗：连接后 1 秒没有收到视频帧就重新发送关键帧请求；重连时会重置等待状态。
- Windows 查看端诊断日志补上实际 `host_encoded_fps`、`host_capture_fps`、`host_target_fps` 和 `host_keyframe_fallbacks`，不再把 `effective_fps` 误当成实际编码帧率。

## 2. 采集

| 产品 | 公开可见方案 | 光标 | 多屏 / 虚拟显示 |
| --- | --- | --- | --- |
| RustDesk | Windows 使用加速桌面采集路径（DXGI / Windows Graphics Capture 一类接口），失败回退 GDI；采集线程持续读取变化并交给编码器 | 开源实现中有光标处理；部分后端可单独合成/隐藏 | 支持多显示器切换；开源客户端会发送虚拟显示器切换消息 |
| Moonlight / Sunshine | Sunshine 在 Windows 提供 DXGI Desktop Duplication（`ddx`）与 Windows.Graphics.Capture（`wgc`）采集后端，自动选择可用后端 | WGC 后端可设置是否把光标合成进画面 | 支持多屏；普通电脑可配合 IddCx 虚拟显示驱动（如 Virtual Display Driver）作为扩展屏 |
| Parsec | 硬件 GPU 采集，官方描述为低延迟桌面采集 + GPU 零拷贝到编码器 | 采集端处理 | Parsec 主机带虚拟显示器驱动；支持多屏 |
| ToDesk | 厂商公开资料主要描述 RTP/RTC/弱网与智能路由，未公开具体 Windows 采集后端细节 | 未公开 | 产品提供虚拟屏/多屏能力 |
| 向日葵 | 自研 SADDC 视频编解码算法；采集与传输细节未公开 | 未公开 | 产品提供虚拟屏/多屏能力 |
| UU 远程 | 自研 UDP 传输、P2P 直连；官方提到多 GPU 场景采集/处理/编码链路优化、4K144 | 未公开 | 产品提供多屏/虚拟屏能力；官方强调真彩 4:4:4 |
| **LanDesk 现状** | Windows 默认 `dxcam`（DXGI Desktop Duplication）采集，失败时回退 `mss` / GDI；采集与编码在独立线程；`capture_raw()` 传给 RawEncoder | 被控端采集时不绘制光标，另发光标位置状态；非硬件光标元数据 | 支持多显示器和虚拟屏幕；2.5.7 起优先使用已有虚拟显示适配器，并通过 PnP 尝试启用未启用设备；尚未自研 IddCx 驱动 |

**差距判断**：

- LanDesk 的 DXGI 路径方向正确，但还没有 Sunshine 的双后端（DXGI/WGC）选择，也缺少脏区/变化区域显式反馈和 GPU 纹理直通编码。
- 主流方案的虚拟显示要么有自有 IddCx 驱动，要么随产品安装；LanDesk 当前复用第三方虚拟显示驱动，兼容性受外部软件影响。

## 3. 编码

| 产品 | 编码器与码控 | 低延迟特性 |
| --- | --- | --- |
| RustDesk | 开源代码按协商结果选择 H.264/H.265/VP8/VP9/AV1；优先 GPU 硬编，失败回退软件编码；质量参数由客户端协商 | 视频帧带 `key` 标记；关键帧优先传输；可选 `video_ack_required`（主要用于 Web 端逐帧确认） |
| Moonlight / Sunshine | H.264 / HEVC / AV1；主机侧优先 NVENC / AMF / QSV，软件编码作回退；码率由客户端需求下发 | 面向游戏串流，极低延迟预设、控制/视频分离、帧级 RTP 打包 |
| Parsec | 要求主机具备硬件视频编码器；支持 H.265；官方描述 GPU 零拷贝管线 | 低延迟帧同步、网络码率动态调整 |
| ToDesk | 官方资料未公开详细编码器参数；重点公开 RTP、带宽预测、HARQ | RTP 序列号、RTT/丢包检测、ARQ + FEC |
| 向日葵 | 自研 SADDC 智能动态编码；公开资料强调弱网下画质/流畅度动态调整 | 码率随弱网调整 |
| UU 远程 | 支持最高 500 Mbps 自定义码率、真彩 4:4:4、4K144；依赖硬件编码（NVENC/AMF/QuickSync） | 自研私有 UDP 协议、P2P 优先 |
| **LanDesk 现状** | PyAV：`libx264` / `libx265` / `libsvtav1` 软件编码；可用时 `h264_nvenc` / `hevc_nvenc` / `av1_nvenc`；superfast、zerolatency、无 B 帧、GOP 约 1 秒（低延迟约 0.5 秒）；CRF 或码率上限 VBR；本轮补强强制关键帧 | 无 intra-refresh；无 ROI；无长期参考帧/前向纠错编码选项；切换分辨率、质量、编码时重建编码器 |

**差距判断**：

- LanDesk 的码控是“反馈触发型”的粗粒度缩放，主流产品更强调编码器侧持续刷新和弱网内环控制。
- 可高收益改进：对低延迟模式引入 intra-refresh 或码控关键帧节奏、ROI 编码（窗口/游戏区域）、NVENC 的无 B 帧 ULL 专属参数；后续再评估 H.265/AV1 与浏览器兼容矩阵。

## 4. 传输与网络

| 产品 | 传输 | 分组/重组与可靠性 | P2P / 中继 |
| --- | --- | --- | --- |
| RustDesk | TCP、WebSocket、KCP over UDP 可选；自建 hbbs 信令 + hbbr 中继 | KCP 自带 ARQ / 重传；连接内用长度分帧，视频帧是 protobuf 消息 | 优先 NAT 打洞直连，失败回落中继 |
| Moonlight / Sunshine | 视频 UDP RTP 47998、音频 UDP 48000、控制 ENet UDP 47999、RTSP/TCP 用于启动 | 视频 NAL 拆成固定大小 RTP 分片；Reed-Solomon FEC 默认约 20% | 局域网/账号配对为主，官方协议强调 UDP 低延迟 |
| Parsec | 自研 BUD（Better User Datagrams）UDP；TCP 443 控制/信令；STUN 3478 | DTLS 1.2 加密，每个 UDP 包加密；BUD 面向丢包和拥塞动态调整 | P2P 打洞 + 官方中继 |
| ToDesk | 官方帮助中心列出 RUDP(relay)、RUDP P2P、P2P TCP、TCP 中转、UDP 中转；新版优先 RTP/WebRTC | RTP 序列化、Kalman Jitter Buffer、RTT/丢包预测、HARQ（ARQ + Reed-Solomon FEC） | 六种连接模式，按 NAT 自动切换 P2P / 中转 |
| 向日葵 | 自研传输，公开资料主要描述节点和弱网优化 | 未公开细节 | 官方节点中转 |
| UU 远程 | 自研 UDP 私有协议；P2P 优先、中继兜底 | 官方提到 UDP P2P / Relay；未公开分包和 FEC 参数 | P2P 直连 + 中继 |
| **LanDesk 现状** | v2.5.9 起：认证后通过 WS `udp_open` 协商独立 UDP 视频通道；WebSocket 继续承载认证、输入、剪贴板、文件、音频和 JSON 消息；UDP 不可用或超时自动回退 TCP WebSocket 视频 | UDP 分片（MTU 1200）、帧重组、NACK + 环形缓冲重传、单包 XOR FEC、关键帧请求；TCP 回退仍保留队列满丢旧帧/关键帧兜底 | 无 P2P、无中继服务器；局域网或用户自行提供公网端口 / 隧道 |

**差距判断**：

- 这是 LanDesk 与主流最大的差距。TCP WebSocket 在公网丢包时会被队头阻塞，视频帧和输入也共享同一连接；Moonlight/ToDesk/Parsec 则把视频和控制/输入分开，并使用 UDP/QUIC 级传输。
- 建议后续优先实现“控制通道保留 TCP/WebSocket、视频走 QUIC 或 KCP/UDP”，再引入 FEC（Reed-Solomon 或简单的 N+1 XOR 奇偶包）和 ARQ。P2P/中继需要额外的信令服务，属于更大工程。

## 5. 自适应与拥塞控制

| 产品 | 反馈与调节 |
| --- | --- |
| RustDesk | 客户端可按帧确认（可选），服务端发送队列按最新帧优先；具体码控由客户端质量参数与服务端编码器配合 |
| Moonlight / Sunshine | 客户端报告渲染、网络状态；主机按配置码率/FEC；RTP 序列号和 FEC 恢复是核心 |
| Parsec | BUD 根据实时丢包/拥塞动态调整码率，官方称对丢包和拥塞快速响应 |
| ToDesk | 官方公开 RTP + delay-based / loss-based 带宽预测，Kalman-Filter 自适应 Jitter Buffer（约 9–20 ms），HARQ |
| 向日葵 | SADDC + 弱网码率动态调整（官方宣传） |
| UU 远程 | 自研 UDP 协议与网络状态面板（P2P/Relay、ms、frm、loss） |
| **LanDesk 现状** | v2.5.9 起：`rx_report` 在 rx_fps、decode_ms、dropped、need_keyframe 基础上增加 UDP RTT、丢包率、jitter、乱序统计；host 对丢包 >2.5% 或 RTT >120ms 连续两次异常后降帧/将码率乘 0.8，连续三次恢复后再逐步回升 |

**本轮已修复**：

- 关键帧等待不再无限期丢弃；ack/关键帧恢复由超时兜底。
- 队列满时不再因 `wanted` 过滤导致编码器完全不产出。
- 新增 `host_encoded_fps`、`host_capture_fps` 等真实指标，便于区分“编码端卡住”和“自适应下调了目标帧率”。

**后续建议**：

- 引入基于 RTT、接收速率、发送队列的码控；将 `rx_report` 中的丢帧/解码耗时作为输入，但增加对实际编码帧率的判定。
- 在 UDP/QUIC 路线上配合 FEC 与 ack 做平滑码率；短期可先在 TCP 上做帧级别背压与关键帧限频。

## 6. 解码与渲染

| 产品 | 解码 / 渲染 |
| --- | --- |
| RustDesk | 开源实现使用硬件/软件解码，视频帧以 `MediaData::VideoFrame` 交给渲染线程；不同平台有对应渲染层 |
| Moonlight | 客户端使用平台硬解（Windows D3D11VA、Apple VideoToolbox、Android MediaCodec 等），低延迟显示队列与帧节奏控制 |
| Parsec | 官方强调全平台硬件解码、GPU 零拷贝管线和帧时序优化 |
| ToDesk / 向日葵 / UU | 未公开内部渲染细节；移动端普遍使用平台硬解 |
| **LanDesk 现状** | Windows 查看端通过 PyAV 解码，v2.5.9 开发中加入 NVDEC（`h264_cuvid` / `hevc_cuvid`）优先、软解自动回退的硬件解码探测，并提高软解线程数；当前 PyAV 19.1 构建未暴露 D3D11VA hwdevice API，Tk Canvas / PIL 仍作为最终呈递；iOS 已改为 `VideoToolbox` / `AVSampleBufferDisplayLayer` 默认硬解，JPEG 仅兜底；Android 使用平台解码 |

**差距判断**：

- 移动端硬解方向已对齐主流；Windows 查看端仍有 CPU 解码与进 GDI/Canvas 的额外拷贝，适合后续做 D3D11VA 硬件解码 + SwapChain/直接显示。
- 本轮 iOS 的 SPS/PPS 缓存、关键帧请求和诊断浮层，缩小了移动端硬解的可观测性差距。

## 7. 输入

| 产品 | 输入方式 |
| --- | --- |
| RustDesk | 独立控制消息，支持绝对/相对鼠标、键盘、组合键，服务端通过系统输入注入 |
| Moonlight | ENet UDP 控制通道单独承载键鼠/手柄；游戏场景强调相对鼠标和扫描码 |
| Parsec | 独立控制通道优化输入时延，游戏场景使用相对鼠标 |
| ToDesk / 向日葵 / UU | 游戏/远控场景提供相对鼠标、组合键和手柄；内部协议未公开 |
| **LanDesk 现状** | v2.5.9 起：UDP 视频通道启用后，输入/控制消息与视频天然分离（控制走 WebSocket，视频走 UDP），输入不再被视频大帧队头阻塞；相对鼠标用于游戏模式；服务端通过 Win32 `SendInput` 注入；TCP 回退时仍共用 WS |

**差距判断**：

- 输入时延与“视频帧阻塞输入”在 TCP 单连接下存在结构性风险。后续如改用 UDP/QUIC，应把输入放到独立可靠通道（或高优先级流），输入事件用序列号去重/补发。

## 8. 虚拟显示与多屏

- RustDesk 开源代码中有 `toggle_virtual_display` 消息与虚拟显示切换流程；Sunshine/Moonlight 依赖 IddCx 虚拟显示驱动或 Virtual Display Driver；Parsec 主机自带虚拟显示器驱动；ToDesk、向日葵、UU 均提供虚拟屏功能。
- LanDesk 2.5.7 已实现：默认优先虚拟屏、通过 PnP 启用已安装虚拟显示适配器、1920×1080/2560×1440、60/120 Hz、退出/断线/崩溃恢复、失败保留状态并提示手动恢复；本轮修复 `ChangeDisplaySettingsEx` 参数和主虚拟屏不应用配置分辨率的问题。
- 差距：LanDesk 没有自有 IddCx 驱动，不能保证所有机器都具备第三方虚拟显示适配器；需要额外的驱动签名和安装链路，符合“不发布未签名内核驱动”的约束。

## 9. 安全、FEC 与连接架构

- **RustDesk**：自建 ID/中继，连接可直连或中继；消息层可加密；视频与控制共享会话通道。
- **Moonlight / Sunshine**：视频 RTP、控制 ENet、音频 RTP 分离；控制/音频有加密，开源协议文档中视频 RTP 为不加密明文（依赖网络/配对场景）。
- **Parsec**：BUD UDP + DTLS 1.2，AES128/256，每包加密；TCP 443 信令 + STUN。
- **ToDesk**：官方公开 RTP + UA 端到端加密和 HARQ；P2P/中转多路径。
- **LanDesk**：WebSocket over TLS（可选，证书指纹校验）、密码/TOTP、自定义控制协议；没有 FEC，也没有独立传输层加密之外的媒体加密。局域网/公网必须由用户提供可达端口，没有 P2P/中继。

## 10. 与主流产品的差距清单

| 维度 | 主流 | LanDesk 现状 | 优先级 |
| --- | --- | --- | --- |
| 视频传输 | UDP/QUIC/KCP + FEC/ARQ，控制/视频分离 | **v2.5.9 已加 UDP 视频通道、分片重组、NACK、单包 FEC、自动 TCP 回退** | 已落地 |
| 自适应码控 | RTT/丢包/ack 驱动，Jitter Buffer | 0.35s rx_report 已加入 RTT/丢包/jitter/乱序触发降帧降码率 | 已增强 |
| 关键帧恢复 | 关键帧优先、超时重建/请求 | **已补超时重建、强制 IDR、队列保护** | 已修 |
| Windows 解码渲染 | D3D11VA + SwapChain/直接呈递 | NVDEC 探测与软解自动回退；D3D11VA 受 PyAV API 限制 | 中高 |
| 采集 | DXGI + WGC 双后端、GPU 零拷贝 | dxcam DXGI + mss 回退 | 中 |
| 输入通道 | 独立通道/低延迟优先级 | **UDP 模式下控制走独立 WS，不再被视频阻塞**；TCP 回退仍共用 | 已改善 |
| P2P/中继 | STUN/打洞 + 官方中继 | 无 | 中（需服务端基础设施） |
| 虚拟显示 | 自有 IddCx 驱动/随产品安装 | 复用第三方驱动 + PnP 启用 | 中 |
| 编码特性 | intra-refresh、ROI、低延迟预设 | 无 B 帧 + GOP；无 intra-refresh/ROI | 中 |

## 11. 本轮已实现并验证

1. **关键帧卡死修复**：为每个非 JPEG 连接增加关键帧等待截止时间、重试和降级；关键帧发出即清除等待状态；队列满不再阻断编码器；CaptureWorker 线程自愈。
2. **强制关键帧可靠性**：`force_keyframe()` 通过编码器上下文重建兜底，覆盖 H.264/H.265/AV1 软件及 NVENC 路径；新增自动化测试。
3. **首帧/重连加速**：连接建立时立即强制 IDR；客户端连接后 1 秒无画面自动重新请求关键帧；重连重置客户端等待和解码队列。
4. **可观测性**：诊断日志增加实际 host 编码/采集 fps、目标 fps 和关键帧降级次数；仍保留 `host_needs_keyframe`。
5. **回归测试**：新增 `test_keyframe_recovery.py`（4 项），覆盖 5 次“连接→断开→重连”每次 1 秒内首帧、关键帧分发后 `needs_keyframe` 清除、超时重试降级、全部编码器强制关键帧；Windows 全量 112 项自动化测试通过。
6. **UDP 视频通道（v2.5.9）**：新增 `test_udp_video.py`（9 项），覆盖分片/乱序重组、重复分片、XOR 奇偶恢复、NACK 重传、UDP 协商、UDP 不可用回退 TCP、运行期断流回退 TCP；回环基准数据见 11.1 节。

本机 2.5K 虚拟屏、真实 DXGI 采集的实测首帧时间（含握手与编码器初始化）：

| 连接 | 首帧耗时 |
| --- | --- |
| 第 1 次 | 322.8 ms |
| 第 2 次断开重连 | 198.2 ms |
| 第 3 次断开重连 | 199.5 ms |
| 第 4 次断开重连 | 193.9 ms |
| 第 5 次断开重连 | 190.2 ms |

说明：局域网测试机在本次复测时网络不可达（ping 与 TCP 8765 均超时），因此未纳入上述端到端数据；该场景需要在设备重新上线后补测。

## 11.1 v2.5.9 起：UDP 视频通道落地

**握手与回退**

- WebSocket 认证完成后，客户端发送 `udp_open`；host 返回临时 UDP 端口和 8 字节随机会话 token。
- 客户端发送 UDP HELLO(token)，host 校验 token 后记录客户端端点并回复 ACK；之后视频帧改走 UDP，WS 只保留控制面。
- 若 host 不支持 UDP、ACK 超时或 UDP 断流 1.2 秒，客户端自动发送 `udp_fallback` 切回 TCP WebSocket 视频并请求关键帧。

**封装与恢复**

- 分片格式：`magic LDU1 + session(8) + frameSeq(4) + chunkIdx(2) + chunkCount(2) + flags(1) + payload`，MTU 1200。
- 接收端按帧重组、支持乱序、去重；超过 100ms 未齐的帧发送 NACK（缺失位图），host 从最近 32 帧环形缓冲重传缺失分片；再过 100ms 仍缺失则丢弃并请求关键帧。
- 4 分片以上的帧附带一个 XOR 奇偶校验包，可立即修复单分片丢失；host 在收到首个 NACK 后动态开启 FEC，零丢包时不增加带宽。
- 客户端通过 UDP ping/pong 测量 RTT，并将 loss_rate、jitter、reorder 与 rx_fps 一起通过 `rx_report` 上报；host 据此平滑降帧/降码率，恢复后逐步回升。

**实现文件**

- `windows/landesk_core/udp_video.py`：分片、重组、NACK 位图、XOR FEC、环形缓冲与重传工具。
- `windows/landesk_core/host_server.py`：UDP 监听、`udp_open` 协商、视频分流、重传与回退处理。
- `windows/landesk_core/client.py`：UDP 客户端协议、握手、重组、NACK/关键帧请求、RTT 与自动 TCP 回退。
- `windows/landesk_core/video.py`：Windows NVDEC 硬件解码探测与软解回退、软解线程化。
- `windows/tests/test_udp_video.py`：9 项 UDP 单元/回环集成测试。
- `windows/tests/bench_udp_vs_tcp.py`：UDP vs TCP 回环基准脚本，支持 UDP 丢包中继。

**本机回环实测（640×360 H.264 随机帧，60fps，4 秒）**

| 场景 | 传输 | 接收帧率 | 端到端 p50 | p95 | NACK | 重传 |
| --- | --- | --- | --- | --- | --- | --- |
| TCP | tcp | 59.7 fps | 8.34 ms | 8.85 ms | 0 | 0 |
| UDP 0% | udp | 59.7 fps | 8.77 ms | 9.51 ms | 0 | 0 |
| UDP 1% 分片丢包 | udp | 59.0 fps | 10.03 ms | 11.16 ms | 7 | 12 |
| UDP 3% 分片丢包 | udp | 54.5 fps | 10.20 ms | 131.25 ms | 49 | 312 |

说明：丢包只作用在 UDP 视频分片上，HELLO/ACK/NACK/ping 不丢；0% 丢包时 UDP 与 TCP 基本持平（p50 差约 0.4ms），但 UDP 避免了 TCP 队头阻塞，实际公网/弱网收益更大。以上为本机回环数据，待真实局域网双机可用时补测。

## 11.2 v2.5.10：贴边布局、延迟治理与 4:4:4 默认

**窗口贴边自动布局**

- 纯几何模块 `snap_layout.py`：`snap_zone_at` 按光标所在显示器的 `rcWork` 检测 8px 边缘（左/右半屏、顶部最大化、四角 1/4 屏）；`zone_rect` 计算目标矩形；`restore_drag_rect` 计算吸附后拖出的还原窗口矩形并保持光标水平比例。
- `winapi.py` 新增 `get_monitor_work_rect_at` / `get_monitor_work_rect`（`MonitorFromPoint` + `GetMonitorInfo` 的 `rcWork`），支持多显示器与任务栏偏移；`enumerate_monitors` 补齐工作区字段。
- `snap_ui.py` 半透明置顶预览框；`ViewerWindow` 支持全部 7 个区域，主窗口支持左/右半屏与最大化；最大化按钮在贴边/最大化时显示还原图标；几何变化去抖 80ms 后发送 `display_size`，被控端按新宽度自适应采集（`resolution=native` + `adaptive_resolution`）。

**延迟根因修复（均有实测对比）**

1. `h264_cuvid` 不支持 H.264 4:4:4，失败后静默回退软解；旧软解 `thread_type=FRAME` 额外缓冲 7–15 帧。现 NVDEC 启用 `low_delay`，检测到 High 4:4:4（profile 244）后显式改用 slice 多线程软解并标记 `h264(sw)`/`decode_hw_fallback`；解码输出统一 BGRA，硬件首帧空结果用临时软解兜底。
2. PyAV 19 中 `frame.pict_type="I"` 抛 `TypeError`，每次强制关键帧都重建编码器（NVENC ~100–200ms）；改用 `av.video.frame.PictureType.I`，NVENC 开启 `forced-idr=1`，强制关键帧约 3–4ms 不重建。
3. `_encode_raw_frame` 用实际码率与期望码率比较，自适应 `set_bitrate` 后每帧重建编码器形成抖动；改为区分 `desired_bitrate_kbps` 与实际码率。
4. 客户端解码队列只保留最新待解码帧，丢旧帧触发关键帧等待；鼠标移动合并去掉 4ms sleep，改 `call_soon_threadsafe`；双端 WebSocket 启用 `TCP_NODELAY`；被控端独立高优先级 `InputWorker` 线程即时 `SendInput`、连续移动只保留最新、回传 `input_ack` 统计 RTT/排队/注入耗时。

**4:4:4 默认与渲染清晰度**

- Windows 查看端默认 `color_mode=444`（libx264 `high444` / NVENC `yuv444p`+`high444p`），旧配置自动迁移，控制中心可切 4:2:0/4:4:4 并显式持久化；编码失败自动回退 4:2:0 并推 `video_changed` + toast。移动端保持默认 4:2:0。
- 画质预设：CRF 低26/中22/高18/超清14/原画10；码率 2.5/6/12/24/40 Mbps。
- 渲染默认 1:1 像素映射；缩放仅 LANCZOS 或整数倍最近邻，移除 BILINEAR；全尺寸 `simplejpeg` 解码；被控端缩放用 LANCZOS 且输出偶数尺寸。

**本机回环实测（1080p 60fps，真实 DXGI 采集，`~/.capy/work/bench_2510.log`）**

| 编码/解码 | 接收帧率 | 解码 p50 | 解码 p95 | 采集→解码 p50 | 输入 RTT p50 |
| --- | --- | --- | --- | --- | --- |
| 4:4:4 NVENC / 软解 slice | 59.8 fps | 1.77 ms | 3.90 ms | 2.47 ms | 0.75 ms |
| 4:4:4 软编 / 软解 | 58.2 fps | 2.74 ms | — | — | — |
| 4:2:0 NVENC / cuvid | 60.0 fps | 2.10 ms | 2.33 ms | — | — |
| 4:2:0 软编 / 软解 | 55.5 fps | 1.25 ms | — | — | — |

**GUI 会话实测（真实 `LanDeskApp` + `ViewerWindow` 1280×730 120fps，`~/.capy/work/gui_bench_2510.log`）**

- 4:4:4 默认：118 fps，解码 p50 0.85 ms / p95 1.55 ms，呈递 p50 5.26 ms，输入 RTT p50 0.92 ms / p95 1.38 ms，端到端估算约 11.5 ms；主机 NVENC 编码 1.98 ms、采集 4.19 ms、输入注入 0.68 ms、输入线程高优先级生效。
- 切 4:2:0：117 fps，解码 p50 0.97 ms，端到端估算约 11.2 ms。

**测试**

- 新增 `windows/tests/test_v2510.py`（27 项）；新增纯模块 `snap_layout.py`、`snap_ui.py`、`render_geometry.py`、`net_util.py`。

## 12. 只做调研、后续建议

- **高优先级**：在 UDP 视频通道上继续完善拥塞控制（带宽估计、发送节奏）、多路径/中继与 FEC 组级恢复；TCP 回退场景下将输入控制拆分为独立连接。
- **中优先级**：Windows D3D11VA 硬解和零拷贝呈递；Sunshine 式 DXGI/WGC 双采集后端；intra-refresh 与 ROI；基于运动/窗口变化的局部编码。
- **中低优先级**：P2P + 中继信令（需要公网基础设施）；自研 IddCx 虚拟显示驱动（需要签名与安装策略）；多显示器独立码流和更低延迟的相对鼠标/扫描码通道。

## 13. 参考资料

- RustDesk self-host（hbbs/hbbr、打洞与中继）：https://rustdesk.com/docs/en/self-host/
- RustDesk 服务端视频编码配置：https://github.com/rustdesk/rustdesk/blob/master/src/server/video_service.rs
- RustDesk 连接/视频发送：https://github.com/rustdesk/rustdesk/blob/caadd72a/src/server/connection.rs
- RustDesk 客户端视频处理与关键帧优先：https://github.com/rustdesk/rustdesk/blob/caadd72a/src/client/io_loop.rs
- RustDesk KCP UDP 传输：https://github.com/rustdesk/rustdesk/blob/master/src/kcp_stream.rs
- Moonlight 协议端口与 RTP / FEC：https://games-on-whales.github.io/wolf/stable/protocols/index.html
- Moonlight RTP 视频与 Reed-Solomon FEC：https://games-on-whales.github.io/wolf/stable/protocols/rtp-video.html
- Sunshine 采集后端配置（ddx / wgc）：https://docs.lizardbyte.dev/projects/sunshine/latest/md_docs_2configuration.html
- Parsec BUD、硬件编码与零拷贝：https://support.parsec.app/hc/en-us/articles/32361354307348-Overview
- Parsec 连接与 UDP/STUN 端口：https://support.parsec.app/hc/en-us/articles/32381460716180-Parsec-Connectivity-Requirements
- ToDesk 连接模式：https://www.todesk.com/helpcenter/enterprise-75.html
- ToDesk RTC / RTP / ARQ / FEC / Jitter Buffer：https://www.todesk.com/news/420.html
- 向日葵降低延迟与 SADDC：https://sunlogin.oray.com/news/59884.html
- UU 远程网络状态与自研 UDP 协议：https://uuyc.163.com/blog/guide-worker-20250711.html
- UU 远程码率与真彩：https://uuyc.163.com/blog/20250331/41377_1223746.html
