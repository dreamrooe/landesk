"""Built-in browser controller for LanDesk (served on WEB_PORT)."""

from __future__ import annotations

import json
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from . import edition as E
from .protocol import VERSION, WEB_PORT


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__WEB_TITLE__</title>
<style>
:root{--bg:#F2F2F7;--card:#FFFFFF;--field:#F2F2F7;--text:#1C1C1E;--muted:#8E8E93;--accent:#0A84FF;--green:#34C759;--red:#FF3B30;--border:#E5E5EA}
*{box-sizing:border-box}
html,body{margin:0;width:100%;height:100%;background:var(--bg);color:var(--text);font:14px/1.45 "Microsoft YaHei UI","Segoe UI",system-ui,sans-serif}
button,select,input{background:var(--field);color:var(--text);border:1px solid var(--border);border-radius:10px;padding:7px 11px;font:inherit}
button{cursor:pointer}button.primary{background:var(--accent);color:#fff;border-color:var(--accent);font-weight:600}
button.danger{background:var(--red);border-color:var(--red);color:#fff}button:disabled{opacity:.45;cursor:not-allowed}
.screen{display:none;min-height:100vh}.screen.active{display:flex;flex-direction:column}
#devicesScreen{background:var(--bg)}
.devices-top{display:flex;align-items:center;gap:16px;padding:16px 20px;background:var(--card);border-bottom:1px solid var(--border)}
.brand{display:flex;align-items:center;gap:10px;min-width:0}.brand-mark{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,#0A84FF,#32ADE6);color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:17px}
.brand h1{font-size:17px;margin:0;line-height:1.2}.brand small{display:block;color:var(--muted);font-size:11px;margin-top:2px}
.top-actions{display:flex;gap:8px;margin-left:auto;flex-wrap:wrap}
.devices-wrap{width:min(900px,100%);margin:0 auto;padding:22px 18px 80px}
.devices-hero{padding:6px 2px 14px}.devices-hero h2{font-size:26px;margin:0 0 6px}.devices-hero p{margin:0;color:var(--muted);font-size:13px;max-width:640px}
.notice{min-height:18px;color:var(--red);font-size:12px;margin-top:8px}
.device-list{display:flex;flex-direction:column;gap:10px}
.device-card{display:flex;align-items:center;gap:12px;background:var(--card);border:1px solid var(--border);border-radius:16px;padding:12px;box-shadow:0 2px 10px rgba(0,0,0,.04);cursor:pointer}
.device-card:hover{border-color:#b9d9ff;box-shadow:0 4px 16px rgba(10,132,255,.12)}
.device-thumb{width:96px;height:64px;border-radius:11px;background:linear-gradient(135deg,#0A84FF,#32ADE6);display:flex;align-items:center;justify-content:center;color:#fff;font-size:12px;flex:none}
.device-main{flex:1;min-width:0}.device-name{font-weight:600;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.device-addr-row{display:flex;align-items:center;gap:4px;margin-top:4px;color:var(--muted);font-size:12px;flex-wrap:wrap}
.device-addr{color:var(--muted);font-family:ui-monospace,Consolas,monospace}.chip-btn{border:0;background:transparent;color:var(--accent);padding:2px 4px;font-size:12px;font-weight:600}
.device-open{color:var(--accent);font-size:13px;font-weight:600;white-space:nowrap}
.empty-state{text-align:center;color:var(--muted);padding:52px 16px;border:1px dashed #cfd6e3;border-radius:16px;background:rgba(255,255,255,.55)}
.empty-state strong{display:block;color:var(--text);font-size:17px;margin-bottom:6px}
.tip-card{margin-top:16px;padding:14px 16px;border-radius:14px;background:#EAF3FF;color:#37506e;font-size:12px;line-height:1.6}
#sessionScreen{position:relative;background:#000;height:100vh;overflow:hidden;color:#fff}
#commandBar{position:fixed;left:14px;right:14px;top:10px;z-index:40;display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 10px;border:1px solid rgba(255,255,255,.14);border-radius:14px;background:rgba(18,18,20,.84);backdrop-filter:blur(14px);color:#fff;box-shadow:0 8px 28px rgba(0,0,0,.28)}
#commandBar.dragging{cursor:grabbing;opacity:.96}
#commandBar select,#commandBar button{background:#2c2c2e;color:#fff;border-color:#48484a;padding:6px 9px;font-size:12px}
#commandBar button.primary{background:var(--accent);border-color:var(--accent)}
#commandBar .danger{background:var(--red);border-color:var(--red)}
#dragHandle{cursor:grab;color:#8e8e93;padding:0 2px;font-size:16px;user-select:none}
#hostInfo{font-size:13px;white-space:nowrap;max-width:230px;overflow:hidden;text-overflow:ellipsis}
.addr-chip{display:inline-flex;align-items:center;gap:3px;padding:4px 7px;border-radius:9px;background:rgba(255,255,255,.08);font-size:12px;color:#d1d1d6}
.addr-chip button{border:0!important;padding:2px 4px!important;background:transparent!important;color:#64d2ff!important;font-size:12px}
#cursorState{font-size:11px;color:#c7c7cc}
.spacer{flex:1;min-width:8px}
#stage{position:absolute;inset:0;background:#000;display:flex;align-items:center;justify-content:center;overflow:hidden}
#screen{max-width:100%;max-height:100%;outline:none;cursor:none;background:#000}
#banner{position:absolute;left:0;right:0;top:72px;padding:7px 12px;background:#dbeafe;color:#1d4ed8;font-size:12px;display:none;z-index:5;text-align:center}
#status{position:absolute;left:10px;bottom:10px;background:rgba(0,0,0,.66);padding:4px 8px;border-radius:5px;font-size:12px;color:#cbd5e1;z-index:6}
#netPanel{position:absolute;right:10px;bottom:10px;background:#0f172aee;border:1px solid var(--accent);border-radius:8px;padding:8px 10px;color:#e2e8f0;font-size:12px;display:none;max-width:min(440px,calc(100% - 20px));z-index:7;text-align:left}
#netPanel button{margin-top:6px;padding:4px 8px;font-size:12px}
#netWarn{color:#f59e0b;font-weight:600;margin-top:4px;display:none}
#toolsBackdrop{position:fixed;inset:0;background:rgba(0,0,0,.35);z-index:48;display:none}
#toolsDrawer{position:fixed;top:0;right:0;bottom:0;width:min(380px,94vw);background:var(--bg);color:var(--text);z-index:50;padding:14px;overflow:auto;transform:translateX(105%);transition:transform .18s ease;box-shadow:-12px 0 30px rgba(0,0,0,.25)}
#toolsDrawer.open{transform:translateX(0)}
#toolsDrawer .drawer-head{display:flex;align-items:center;gap:8px;position:sticky;top:-14px;background:var(--bg);padding:10px 0;z-index:2}
#toolsDrawer .drawer-head h2{font-size:17px;margin:0;flex:1;color:var(--text)}
.panel{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:12px;display:flex;flex-direction:column;gap:6px;min-height:0;box-shadow:0 2px 10px rgba(0,0,0,.04);margin-bottom:10px}
.panel h2{font-size:13px;margin:0;color:var(--muted);font-weight:600}
.row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.row>*{min-width:0}
.row input[type=text],.row input[type=password]{flex:1}
#log{flex:1;min-height:80px;max-height:180px;overflow:auto;background:#f8fafc;border:1px solid var(--border);border-radius:6px;padding:6px;font:12px/1.4 Consolas,monospace;white-space:pre-wrap}
#files{max-height:150px;overflow:auto;border:1px solid var(--border);border-radius:6px;background:#f8fafc}
.file{display:flex;justify-content:space-between;gap:8px;padding:4px 6px;border-bottom:1px solid #e2e8f0;cursor:pointer;font-size:12px}.file:hover{background:#eff6ff}
.file.dir{color:var(--accent)}.file small{color:var(--muted)}
#connectPanel{position:fixed;inset:0;background:rgba(15,23,42,.48);display:none;align-items:center;justify-content:center;z-index:70;padding:16px}
#connectPanel.open{display:flex}
#connectBox{width:min(480px,94vw);max-height:92vh;overflow:auto;background:var(--card);border:1px solid var(--border);border-radius:20px;padding:20px;display:flex;flex-direction:column;gap:10px;box-shadow:0 16px 48px rgba(0,0,0,.2)}
.dialog-head{display:flex;align-items:center;gap:8px}.dialog-head h2{margin:0;font-size:18px;flex:1;color:var(--text)}.dialog-head button{padding:5px 10px}
#connectBox label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--muted)}
#connectBox input[type=checkbox]{accent-color:var(--green)}
#connectBox input,#connectBox select{padding:8px}
@media(max-width:700px){#commandBar{left:8px;right:8px;top:8px;padding:6px}#hostInfo{max-width:140px}.devices-top{padding:12px}.devices-wrap{padding:16px 12px 70px}.device-thumb{width:76px;height:54px}#stage{top:0}#banner{top:108px}}
</style>
</head>
<body>
<div id="devicesScreen" class="screen active">
  <div class="devices-top">
    <div class="brand">
      <div class="brand-mark">L</div>
      <div><h1>__WEB_TITLE__</h1><small>IP 直连 · 无需账号</small></div>
    </div>
    <div class="top-actions">
      <button id="refreshWebDevicesBtn">刷新</button>
      <button id="addDeviceBtn" class="primary">＋ 添加设备</button>
    </div>
  </div>
  <div class="devices-wrap">
    <div class="devices-hero">
      <h2>我的设备</h2>
      <p>输入对方电脑的 IP 地址（IPv4 / [IPv6]:端口）或粘贴 landesk:// 链接，连接后即可远程控制。</p>
      <div class="notice" id="deviceNotice"></div>
    </div>
    <div id="webDeviceList" class="device-list"></div>
    <div class="empty-state" id="webDeviceEmpty"><strong>还没有保存的设备</strong>点击右上角“添加设备”，输入对方 IP 地址即可开始连接。</div>
    <div class="notice" id="webHistoryEmpty" style="display:none">暂无连接历史，成功连接过的设备会记录在这里。</div>
    <div id="webHistoryList" class="device-list"></div>
    <div class="tip-card">浏览器控制端使用图片画面；音频、麦克风和批注请使用电脑客户端。<br>__CONNECT_HINT__</div>
  </div>
</div>

<div id="sessionScreen" class="screen">
  <div id="commandBar">
    <span id="dragHandle" title="拖动命令栏">⋮⋮</span>
    <strong id="hostInfo">未连接</strong>
    <span class="addr-chip"><span id="sessionAddr"></span><button id="toggleSessionAddr" type="button">显示</button><button id="copySessionAddr" type="button">复制</button></span>
    <span class="spacer"></span>
    <select id="quality" title="画质：越高越清晰，越吃网络；自定义可输入精细度和码率"><option value="low">流畅（省流量）</option><option value="medium">均衡</option><option value="high" selected>清晰（推荐）</option><option value="ultra">超清（流量最大）</option><option value="custom">自定义</option></select>
    <select id="resolution" title="分辨率：越高越清晰，越吃性能"><option value="native">原始分辨率</option><option value="1080p">全高清 1920×1080</option><option value="720p">高清 1280×720</option><option value="540p">标清 960×540</option></select>
    <select id="monitor" title="显示器"><option value="0">显示器 1</option></select>
    <span id="cursorState">鼠标：显示</span>
    <button id="gameModeBtn" title="游戏模式：低延迟 + 全画质 + 手柄输入">游戏模式：关</button>
    <button id="fullscreenBtn">全屏</button>
    <button id="moreBtn">更多</button>
    <button id="disconnectBtn" class="danger" disabled>断开</button>
  </div>
  <section id="stage">
    <div id="banner"></div>
    <canvas id="screen" tabindex="0" width="1280" height="720"></canvas>
    <div id="status">请先连接</div>
    <div id="netPanel"><div id="netText"></div><div id="netWarn"></div><button id="lowerQualityBtn" type="button">降低画质</button></div>
  </section>
  <div id="toolsBackdrop"></div>
  <aside id="toolsDrawer">
    <div class="drawer-head"><h2>更多功能</h2><button id="closeDrawerBtn" type="button">关闭</button></div>
    <div class="panel">
      <h2>控制</h2>
      <div class="row">
        <input id="textInput" type="text" placeholder="输入文字发送到远端（支持中文和符号）">
        <button id="sendTextBtn">发送</button>
      </div>
      <div class="row">
        <button id="winBtn">开始菜单键</button><button id="altTabBtn">切换窗口</button><button id="taskMgrBtn">任务管理器</button>
      </div>
      <div class="row">
        <button id="clipReadBtn">读取本机剪贴板</button><button id="clipSendBtn">发送剪贴板</button>
      </div>
    </div>
    <div class="panel">
      <h2>聊天</h2>
      <div id="log"></div>
      <div class="row"><input id="chatInput" type="text" placeholder="输入消息"><button id="chatSendBtn">发送</button></div>
    </div>
    <div class="panel">
      <h2>命令提示符</h2>
      <div id="termLog" style="max-height:110px;overflow:auto;background:#f8fafc;border:1px solid var(--border);border-radius:6px;padding:6px;font:12px/1.4 Consolas,monospace;white-space:pre-wrap"></div>
      <div class="row"><input id="termInput" type="text" placeholder="输入要执行的命令"><button id="termSendBtn">执行</button></div>
    </div>
    <div class="panel">
      <h2>远程文件</h2>
      <div class="row"><input id="pathInput" type="text" placeholder="目录路径（留空表示用户目录）"><button id="listBtn">刷新</button></div>
      <div id="files"></div>
      <div class="row"><input id="uploadInput" type="file" multiple><button id="uploadBtn">上传</button></div>
    </div>
    <div class="panel">
      <h2>电源</h2>
      <div class="row">
        <button id="lockBtn">锁定</button><button id="sleepBtn">睡眠</button><button id="logoffBtn">注销</button>
        <button id="rebootBtn" class="danger">重启</button><button id="shutdownBtn" class="danger">关机</button>
        <button id="wolBtn">远程开机(WOL)</button>
      </div>
    </div>
  </aside>
</div>

<div id="connectPanel">
  <div id="connectBox">
    <div class="dialog-head"><h2>连接蓝桌被控端</h2><button id="connectCloseBtn" type="button">取消</button></div>
    <label>__ADDR_LABEL__<div class="row"><input id="hostInput" type="text" placeholder="__ADDR_PLACEHOLDER__"><button id="pasteAddrBtn" type="button">粘贴地址</button></div></label>
    <label>端口<input id="portInput" type="number" value="8765"></label>
    <label>权限模板<select id="modeInput"><option value="control">协助操作（控制模式）</option><option value="view">只读演示（仅观看模式）</option></select></label>
    <label>访问密码（可选）<input id="passwordInput" type="password" autocomplete="off"></label>
    <label>动态口令（可选）<input id="totpInput" type="text" inputmode="numeric" maxlength="8" placeholder="6 位数字"></label>
    <label>自定义画质精细度（12–40，越小越清晰）<input id="customCrfInput" type="number" min="12" max="40" value="20"></label>
    <label>码率上限（千比特/秒，0=自动）<input id="bitrateInput" type="number" min="0" value="0"></label>
    <label style="flex-direction:row;align-items:center;gap:6px"><input id="tlsInput" type="checkbox" style="width:24px;height:24px;accent-color:var(--green)"> __TLS_LABEL__</label>
    <div class="row"><button id="connectBtn" class="primary" style="flex:1">连接</button></div>
    <div id="connectError" style="color:#dc2626;font-size:12px;min-height:18px"></div>
    <div style="color:var(--muted);font-size:11px;line-height:1.5">浏览器控制端使用图片画面；音频、麦克风和批注请使用电脑客户端。<br>__CONNECT_HINT__</div>
  </div>
</div>
<script>
(() => {
  const $ = (id) => document.getElementById(id);
  const canvas = $("screen"), ctx = canvas.getContext("2d");
  let ws = null, info = null, mode = "view", display = null, seq = 0;
  let transferId = 1, downloads = new Map(), uploads = new Map(), pendingUpload = null;
  let termReq = 1, lastFrameAt = 0, frameCount = 0, statsTimer = null;
  let currentHost = "", currentTls = false, composing = false;
  let cursorVisible = true, cursorRelative = false, gameMode = false, gamepadAvailable = false;
  let gamepadLoop = null, lastGamepadState = "";
  let latencyMs = 0, netFps = 0, netKbps = 0, netDropped = 0, netTargetFps = 60, netQuality = "high";
  let netUnstableCount = 0, netPanelTimer = null, pingTimer = null;
  let netCaptureBackend = "", netCaptureMs = 0;
  const PUBLIC_IPV6 = __PUBLIC_IPV6__;
  const qualityNames = { low: "流畅", medium: "均衡", high: "清晰", ultra: "超清", custom: "自定义" };
  const resolutionNames = { native: "原始分辨率", "4k": "超高清", "1440p": "2K", "1080p": "全高清", "720p": "高清", "540p": "标清" };
  const powerNames = { lock: "锁定", sleep: "睡眠", logoff: "注销", reboot: "重启", shutdown: "关机" };
  const normalizeHost = (host) => String(host || "").trim().replace(/^\[|\]$/g, "");
  const isIPv6 = (host) => normalizeHost(host).includes(":");
  const formatHostPort = (host, port) => isIPv6(host) ? "[" + normalizeHost(host) + "]:" + port : normalizeHost(host) + ":" + port;
  const parseAddressText = (text) => {
    let line = String(text || "").trim().split(/\r?\n/).map((s) => s.trim()).find((s) => s);
    if (!line) return null;
    let tls = null, password = null;
    const m = line.match(/^(landesk(?:\+tls)?):\/\/(.+)$/i);
    if (m) {
      tls = m[1].toLowerCase() === "landesk+tls";
      line = m[2];
      const q = line.indexOf("?");
      if (q >= 0) {
        const query = line.slice(q + 1);
        line = line.slice(0, q);
        query.split("&").forEach((part) => { if (part.startsWith("password=")) password = decodeURIComponent(part.slice(9)); });
      }
    }
    line = line.split("/")[0].trim();
    if (!line) return null;
    let host = "", port = null;
    if (line.startsWith("[")) {
      const end = line.indexOf("]");
      if (end < 0) return null;
      host = line.slice(1, end).trim();
      const rest = line.slice(end + 1).trim();
      if (rest.startsWith(":")) port = rest.slice(1).trim();
    } else if (line.includes(":")) {
      const parts = line.split(":");
      if (parts.length === 2) { host = parts[0].trim(); port = parts[1].trim(); }
      else {
        const idx = line.lastIndexOf(":");
        const tail = line.slice(idx + 1);
        const head = line.slice(0, idx);
        if (/^\d+$/.test(tail) && head.includes(":")) { host = head; port = tail; }
        else host = line;
      }
    } else host = line;
    if (!host) return null;
    const portNum = port && /^\d+$/.test(port) ? Number(port) : null;
    return { host, port: portNum, tls, password };
  };
  const status = (text) => { $("status").textContent = text; };
  const banner = (text) => { const b = $("banner"); b.textContent = text; b.style.display = text ? "block" : "none"; };
  const log = (el, text) => { el.textContent += text + "\n"; el.scrollTop = el.scrollHeight; };
  const send = (obj) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj)); };
  const updateCursorLabel = () => {
    $("cursorState").textContent = cursorRelative ? "鼠标：隐藏（相对）" : "鼠标：显示";
    $("cursorState").style.color = cursorRelative ? "var(--accent)" : "var(--muted)";
  };
  const updateGameModeButton = () => {
    $("gameModeBtn").textContent = gameMode ? "游戏模式：开" : "游戏模式：关";
    $("gameModeBtn").classList.toggle("primary", gameMode);
  };
  const netPanelText = () => "延迟 " + Math.round(latencyMs) + " ms · " + Math.round(netFps) + " FPS · " + Math.round(netKbps) + " KB/s · " + (netKbps * 8 / 1024).toFixed(1) + " Mbps · 丢帧 " + netDropped + " · 画质 " + (qualityNames[netQuality] || netQuality) + " · 采集后端 " + (netCaptureBackend ? netCaptureBackend.toUpperCase() : "未知") + " · " + netCaptureMs.toFixed(1) + " ms" + (netCaptureBackend && netCaptureBackend !== "dxgi" ? " · 兼容采集模式，可能卡顿/缺开始菜单" : "");
  const hideNetPanel = () => { $("netPanel").style.display = "none"; };
  const showNetPanel = (duration) => {
    $("netText").textContent = netPanelText();
    $("netPanel").style.display = "block";
    if (netPanelTimer) { clearTimeout(netPanelTimer); netPanelTimer = null; }
    if (duration) netPanelTimer = setTimeout(() => { netPanelTimer = null; if (netUnstableCount === 0) hideNetPanel(); }, duration);
  };
  const updateNetStatus = () => {
    if (!ws || ws.readyState !== 1) return;
    const unstable = latencyMs > 120 || (netTargetFps > 0 && netFps > 0 && netFps < netTargetFps * 0.55) || netDropped >= 3;
    if (unstable) {
      netUnstableCount += 1;
      $("netWarn").textContent = netUnstableCount >= 3 ? "网络持续卡顿，建议降低画质" : "网络不稳定，建议降低画质";
      $("netWarn").style.display = "block";
      $("lowerQualityBtn").style.display = netUnstableCount >= 3 ? "inline-block" : "none";
      showNetPanel(0);
    } else {
      netUnstableCount = 0;
      $("netWarn").style.display = "none";
      $("lowerQualityBtn").style.display = "none";
      if ($("netPanel").style.display === "block") showNetPanel(5000);
    }
  };
  const lowerQualityFromPanel = () => {
    const order = ["ultra", "high", "medium", "low"];
    let index = order.indexOf($("quality").value);
    if (index < 0) index = 1;
    const target = order[Math.min(order.length - 1, index + 1)];
    $("quality").value = target;
    netQuality = target;
    send({ type: "set_video", quality: target });
    status("已降低画质：" + (qualityNames[target] || target));
    showNetPanel(5000);
  };
  const setConnectedUi = (connected) => {
    $("disconnectBtn").disabled = !connected;
    document.querySelectorAll("aside button, aside input, header select").forEach((el) => { el.disabled = !connected; });
    $("gameModeBtn").disabled = !connected || mode !== "control";
    if (!connected) { stopGamepadLoop(); hideNetPanel(); if (pingTimer) { clearInterval(pingTimer); pingTimer = null; } if (document.pointerLockElement === canvas && document.exitPointerLock) document.exitPointerLock(); }
    if (connected && mode !== "control") {
      ["textInput","sendTextBtn","winBtn","altTabBtn","taskMgrBtn","clipReadBtn","clipSendBtn","chatSendBtn","chatInput","termSendBtn","termInput","uploadBtn","uploadInput","lockBtn","sleepBtn","logoffBtn","rebootBtn","shutdownBtn","wolBtn"].forEach((id) => { const el = $(id); if (el) el.disabled = true; });
    }
  };
  const connect = () => {
    const host = normalizeHost($("hostInput").value);
    const port = $("portInput").value.trim() || "8765";
    if (!host) { $("connectError").textContent = "请输入网络地址"; return; }
    const tls = $("tlsInput").checked;
    if (isIPv6(host) && !PUBLIC_IPV6) { $("connectError").textContent = "局域网版仅支持局域网 IPv4 地址，公网直连请使用公网版"; return; }
    if (PUBLIC_IPV6 && isIPv6(host) && !tls) {
      if (!confirm("你正在使用公网 IPv6 地址连接，但当前未开启 TLS 加密。\n\n画面、键盘输入、剪贴板和文件内容可能被网络中的其他人截获。\n建议勾选“启用 TLS 加密”。\n\n仍要继续连接吗？")) return;
    }
    currentHost = host; currentTls = tls;
    const scheme = tls ? "wss" : "ws";
    const hostPart = isIPv6(host) ? "[" + host + "]" : host;
    $("connectError").textContent = "正在连接…";
    try { ws = new WebSocket(scheme + "://" + hostPart + ":" + port + "/"); ws.binaryType = "arraybuffer"; }
    catch (e) { $("connectError").textContent = "连接地址格式不正确，请检查网络地址和端口"; return; }
    ws.onopen = () => { $("connectError").textContent = "等待验证…"; };
    ws.onerror = () => { $("connectError").textContent = "连接失败，请检查网络地址、端口和 TLS 加密设置"; };
    ws.onclose = (ev) => {
      status("连接已断开"); banner(""); setConnectedUi(false); hideNetPanel(); showDevicesScreen(); if ($("deviceNotice")) $("deviceNotice").textContent = String(ev.reason || "连接已断开");
      const reason = String(ev.reason || "");
      const reasonMap = { "host stopped": "被控端已停止", "host closed": "被控端已关闭", "kicked": "已被被控端断开", "replaced": "已被其他控制端替换" };
      $("connectError").textContent = reasonMap[reason] || reason || "连接已断开";
    };
    ws.onmessage = (ev) => {
      if (typeof ev.data === "string") { handleText(JSON.parse(ev.data)); return; }
      handleBinary(ev.data);
    };
  };
  const handleText = (msg) => {
    switch (msg.type) {
      case "challenge": {
        const auth = {
          type: "auth", role: "controller", mode: $("modeInput").value, name: "网页控制端",
          fps: 60, codec: "jpeg", quality: $("quality").value, resolution: $("resolution").value,
          color_mode: "420", hardware: false, bitrate_kbps: Number($("bitrateInput").value || 0), custom_crf: Number($("customCrfInput").value || 20), monitor: 0, audio: false, mic: false,
          app: "LanDesk", version: "2.5.10", conflict_choice: true
        };
        const pw = $("passwordInput").value;
        if (pw) auth.password = pw;
        const totp = $("totpInput").value.trim();
        if (totp) auth.totp = totp;
        send(auth);
        break;
      }
      case "approval_pending":
        $("connectError").textContent = msg.message || "等待被控端批准…";
        break;
      case "control_conflict": {
        const current = msg.current_controller || "其他控制端";
        const takeover = confirm("当前已有控制端“" + current + "”正在操作。\n\n点击“确定”接管控制（对方会被断开）；\n点击“取消”以仅观看模式连接。");
        send({ type: "conflict_choice", choice: takeover ? "takeover" : "view" });
        break;
      }
      case "taken_over":
        status(msg.message || "你已被其他控制端接管");
        banner(msg.message || "你已被其他控制端接管");
        break;
      case "hello_ok":
        info = msg; mode = msg.mode || "view";
        cursorVisible = msg.cursor_visible !== false;
        cursorRelative = !!msg.cursor_relative;
        gameMode = !!msg.game_mode;
        gamepadAvailable = !!msg.gamepad_available;
        updateCursorLabel();
        updateGameModeButton();
        closeConnectDialog();
        $("hostInfo").textContent = (msg.host_name || "远端") + " · " + (mode === "control" ? "控制模式" : "仅观看模式");
        onConnectedWeb(msg);
        if (msg.monitors && msg.monitors.length) {
          const sel = $("monitor"); sel.innerHTML = "";
          msg.monitors.forEach((m, i) => { const o = document.createElement("option"); o.value = String(i); o.textContent = "显示器 " + (i + 1) + (m.primary ? "（主）" : ""); sel.appendChild(o); });
          sel.value = String(msg.monitor || 0);
        }
        if (msg.quality_preset) $("quality").value = msg.quality_preset;
        netQuality = msg.quality_preset || msg.quality || $("quality").value;
        netTargetFps = msg.target_fps || msg.fps || 60;
        if (msg.resolution) $("resolution").value = msg.resolution;
        if (msg.custom_crf) $("customCrfInput").value = msg.custom_crf;
        if (msg.bitrate_kbps !== undefined) $("bitrateInput").value = msg.bitrate_kbps;
        if (mode === "control") {
          if (PUBLIC_IPV6 && isIPv6(currentHost) && !currentTls) banner("公网 IPv6 地址连接未加密：画面、键盘和文件可能被截获，建议断开后勾选“启用 TLS 加密”。");
          else banner("");
        } else {
          banner(msg.mode_reason ? "已降为仅观看：" + msg.mode_reason : "仅观看模式：不会向远端发送鼠标或键盘操作");
        }
        setConnectedUi(true);
        if (isIPv6(currentHost)) status(currentTls ? "已连接（公网 IPv6 地址，已加密）" : "已连接（公网 IPv6 地址，未加密）");
        else status(currentTls ? "已连接（已加密）" : "已连接");
        canvas.focus();
        showNetPanel(5000);
        if (pingTimer === null) pingTimer = setInterval(() => send({ type: "ping", t: Date.now() / 1000 }), 1000);
        break;
      case "error":
        $("connectError").textContent = msg.message || "连接被拒绝";
        if (ws) ws.close();
        break;
      case "stats":
        netFps = Number(msg.fps || 0);
        netKbps = Number(msg.kbps || 0);
        netDropped = Number(msg.dropped || 0);
        netTargetFps = Number(msg.target_fps || netTargetFps);
        if (msg.quality) netQuality = msg.quality;
        if (msg.capture_backend) netCaptureBackend = String(msg.capture_backend);
        if (msg.capture_ms !== undefined) netCaptureMs = Number(msg.capture_ms || 0);
        status((msg.fps || 0).toFixed(0) + " FPS · " + (msg.kbps || 0).toFixed(0) + " KB/s · " + (msg.clients || 0) + " 个连接");
        updateNetStatus();
        break;
      case "pong":
        if (typeof msg.t === "number") { latencyMs = Math.max(0, (Date.now() / 1000 - msg.t) * 1000); updateNetStatus(); }
        break;
      case "cursor_state":
        cursorVisible = msg.visible !== false;
        cursorRelative = !!msg.relative;
        updateCursorLabel();
        if (!cursorRelative && document.pointerLockElement === canvas && document.exitPointerLock) document.exitPointerLock();
        break;
      case "game_mode_changed":
        gameMode = !!msg.enabled;
        gamepadAvailable = !!msg.gamepad_available;
        if (msg.quality) { $("quality").value = msg.quality; netQuality = msg.quality; }
        if (msg.resolution) $("resolution").value = msg.resolution;
        if (msg.bitrate_kbps !== undefined) $("bitrateInput").value = msg.bitrate_kbps;
        updateGameModeButton();
        if (gameMode) { lastGamepadState = ""; startGamepadLoop(); status("游戏模式已开启：低延迟 + 全画质 + 手柄输入"); }
        else { stopGamepadLoop(); status("游戏模式已关闭"); }
        break;
      case "toast": status(msg.text || ""); break;
      case "clipboard": $("textInput").value = msg.text || ""; break;
      case "chat": log($("log"), (msg.from || "远端") + ": " + (msg.text || "")); break;
      case "terminal_result":
        log($("termLog"), "> " + (msg.command || "") + "\n" + (msg.output || msg.error || ""));
        break;
      case "power_result": status("电源操作（" + (powerNames[msg.action] || msg.action || "") + "）" + (msg.ok ? "成功" : "失败")); break;
      case "wol_result": status("网络唤醒包：" + (msg.ok ? "已发送" : "发送失败")); break;
      case "video_changed":
        if (msg.quality) $("quality").value = msg.quality;
        if (msg.resolution) $("resolution").value = msg.resolution;
        if (msg.custom_crf) $("customCrfInput").value = msg.custom_crf;
        if (msg.bitrate_kbps !== undefined) $("bitrateInput").value = msg.bitrate_kbps;
        status("画质已切换：" + (qualityNames[msg.quality] || msg.quality || "") + " / " + (resolutionNames[msg.resolution] || msg.resolution || ""));
        break;
      case "monitor_changed": $("monitor").value = String(msg.monitor || 0); break;
      case "file_list_result": renderFiles(msg); break;
      case "file_offer":
        if (msg.direction === "download") acceptDownload(msg);
        else if (pendingUpload && msg.transfer_id === pendingUpload.id) { pendingUpload.accept(msg); }
        break;
      case "file_accept":
        if (pendingUpload && msg.transfer_id === pendingUpload.id) pendingUpload.accept(msg);
        break;
      case "file_received":
        status("文件已接收：" + (msg.name || ""));
        if (pendingUpload && msg.transfer_id === pendingUpload.id) { pendingUpload.done(); pendingUpload = null; }
        break;
      case "file_error":
        status("文件错误：" + (msg.message || ""));
        if (pendingUpload && msg.transfer_id === pendingUpload.id) { pendingUpload.fail(msg.message || "失败"); pendingUpload = null; }
        break;
      case "file_end": {
        const d = downloads.get(msg.transfer_id);
        if (d) {
          downloads.delete(msg.transfer_id);
          const blob = new Blob(d.chunks, { type: "application/octet-stream" });
          const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = d.name; a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 5000);
          status("已下载：" + d.name);
        }
        break;
      }
      case "mode_changed":
        mode = msg.mode || "view";
        if (mode === "control") {
          if (PUBLIC_IPV6 && isIPv6(currentHost) && !currentTls) banner("公网 IPv6 地址连接未加密：画面、键盘和文件可能被截获，建议断开后勾选“启用 TLS 加密”。");
          else banner("");
        } else {
          banner(msg.reason ? "已降为仅观看：" + msg.reason : "仅观看模式");
        }
        setConnectedUi(true);
        break;
    }
  };
  const handleBinary = (buf) => {
    const dv = new DataView(buf);
    if (buf.byteLength < 20) return;
    const magic = String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3));
    if (magic === "LDF1") {
      const width = dv.getUint32(8), height = dv.getUint32(12), len = dv.getUint32(16);
      const payload = new Uint8Array(buf, 20, len);
      const blob = new Blob([payload], { type: "image/jpeg" });
      createImageBitmap(blob).then((bmp) => {
        if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
        ctx.drawImage(bmp, 0, 0, width, height); bmp.close();
        frameCount++;
      }).catch(() => {});
      return;
    }
    if (magic === "LDFF") {
      const tid = dv.getUint32(4);
      const d = downloads.get(tid);
      if (d) d.chunks.push(new Uint8Array(buf, 8));
    }
  };
  const renderFiles = (msg) => {
    const box = $("files"); box.innerHTML = "";
    if (msg.error) { const d = document.createElement("div"); d.className = "file"; d.textContent = msg.error; box.appendChild(d); return; }
    $("pathInput").value = msg.path || "";
    (msg.entries || []).forEach((entry) => {
      const d = document.createElement("div"); d.className = "file" + (entry.is_dir ? " dir" : "");
      const name = document.createElement("span"); name.textContent = (entry.is_dir ? "[目录] " : "") + entry.name;
      const size = document.createElement("small"); size.textContent = entry.is_dir ? "" : formatSize(entry.size || 0);
      d.appendChild(name); d.appendChild(size);
      d.onclick = () => { if (entry.is_dir) { $("pathInput").value = entry.path; send({ type: "file_list", path: entry.path }); } else { downloadFile(entry.path); } };
      box.appendChild(d);
    });
  };
  const formatSize = (n) => { const u = ["字节","千字节","兆字节","吉字节"]; let v = n, i = 0; while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; } return i ? v.toFixed(1) + " " + u[i] : v + " 字节"; };
  const downloadFile = (path) => { send({ type: "file_download_request", transfer_id: transferId++, path: path, offset: 0 }); status("正在请求下载…"); };
  const acceptDownload = (msg) => {
    downloads.set(msg.transfer_id, { name: msg.name || "下载文件", chunks: [] });
    send({ type: "file_accept", transfer_id: msg.transfer_id, offset: 0 });
  };
  const uploadFiles = async () => {
    const files = Array.from($("uploadInput").files || []);
    if (!files.length) return;
    for (const file of files) {
      const id = transferId++;
      const name = file.name;
      await new Promise((resolve) => {
        pendingUpload = {
          id, file, offset: 0, resolve,
          accept: async (msg) => {
            const start = msg.offset || 0;
            const chunkSize = 64 * 1024;
            for (let pos = start; pos < file.size; pos += chunkSize) {
              const slice = await file.slice(pos, pos + chunkSize).arrayBuffer();
              const out = new Uint8Array(8 + slice.byteLength);
              out.set([76, 68, 70, 70], 0);
              new DataView(out.buffer).setUint32(4, id);
              out.set(new Uint8Array(slice), 8);
              ws.send(out.buffer);
              await new Promise((r) => setTimeout(r, 1));
            }
            send({ type: "file_end", transfer_id: id });
            status("正在上传：" + name);
          },
          done: () => resolve(),
          fail: (m) => { status("上传失败：" + m); resolve(); },
        };
        send({ type: "file_offer", transfer_id: id, name, size: file.size, offset: 0 });
      });
    }
    $("uploadInput").value = "";
  };
  const norm = (ev) => {
    const rect = canvas.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
    return [x, y];
  };
  const canControl = () => ws && ws.readyState === 1 && mode === "control";
  const buttonName = (ev) => ev.button === 2 ? "right" : ev.button === 1 ? "middle" : "left";
  canvas.addEventListener("mousemove", (ev) => {
    if (!canControl()) return;
    if (cursorRelative) {
      const dx = ev.movementX || 0, dy = ev.movementY || 0;
      if (dx || dy) send({ type: "mouse", action: "move", relative: true, dx, dy });
      return;
    }
    const [x, y] = norm(ev);
    send({ type: "mouse", action: "move", x, y });
  });
  canvas.addEventListener("mousedown", (ev) => {
    if (!canControl()) return;
    canvas.focus();
    const button = buttonName(ev);
    if (cursorRelative) {
      if (document.pointerLockElement !== canvas && canvas.requestPointerLock) canvas.requestPointerLock();
      send({ type: "mouse", action: "down", button, relative: true });
    } else {
      const [x, y] = norm(ev);
      send({ type: "mouse", action: "down", button, x, y });
    }
    ev.preventDefault();
  });
  canvas.addEventListener("mouseup", (ev) => {
    if (!canControl()) return;
    const button = buttonName(ev);
    if (cursorRelative) send({ type: "mouse", action: "up", button, relative: true });
    else { const [x, y] = norm(ev); send({ type: "mouse", action: "up", button, x, y }); }
  });
  document.addEventListener("pointerlockchange", () => {
    if (cursorRelative && document.pointerLockElement !== canvas) status("鼠标已释放，点击画面重新捕获相对鼠标");
  });
  canvas.addEventListener("contextmenu", (ev) => ev.preventDefault());
  canvas.addEventListener("wheel", (ev) => { if (!canControl()) return; send({ type: "wheel", delta: ev.deltaY < 0 ? 120 : -120 }); ev.preventDefault(); }, { passive: false });
  const keyMap = { Enter: "enter", Backspace: "backspace", Tab: "tab", Escape: "esc", Delete: "delete", ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Home: "home", End: "end", PageUp: "pageup", PageDown: "pagedown", " ": "space", Control: "lctrl", Shift: "lshift", Alt: "lalt", Meta: "lwin" };
  canvas.addEventListener("compositionstart", () => { composing = true; });
  canvas.addEventListener("compositionend", (ev) => {
    composing = false;
    if (canControl() && ev.data) send({ type: "text", text: ev.data });
  });
  canvas.addEventListener("keydown", (ev) => {
    if (!canControl()) return;
    if (composing || ev.isComposing || ev.key === "Process") return;
    if (ev.ctrlKey || ev.altKey || ev.metaKey) {
      const mods = [];
      if (ev.ctrlKey) mods.push("lctrl"); if (ev.altKey) mods.push("lalt"); if (ev.metaKey) mods.push("lwin"); if (ev.shiftKey) mods.push("lshift");
      let key = keyMap[ev.key] || (ev.key.length === 1 ? ev.key.toLowerCase() : "");
      if (key) { send({ type: "combo", keys: [...mods, key] }); ev.preventDefault(); }
      return;
    }
    if (ev.key.length === 1) { send({ type: "text", text: ev.key }); ev.preventDefault(); return; }
    const key = keyMap[ev.key] || (ev.key.startsWith("F") && ev.key.length <= 3 ? ev.key.toLowerCase() : "");
    if (key) { send({ type: "key", action: "down", key }); ev.preventDefault(); }
  });
  canvas.addEventListener("keyup", (ev) => {
    if (!canControl()) return;
    const key = keyMap[ev.key] || (ev.key.startsWith("F") && ev.key.length <= 3 ? ev.key.toLowerCase() : "");
    if (key && !ev.ctrlKey && !ev.altKey && !ev.metaKey) send({ type: "key", action: "up", key });
  });
  $("connectBtn").onclick = connect;
  $("pasteAddrBtn").onclick = async () => {
    try {
      const text = await navigator.clipboard.readText();
      const parsed = parseAddressText(text);
      if (!parsed) { $("connectError").textContent = "剪贴板为空或没有可识别的地址"; return; }
      if (isIPv6(parsed.host) && !PUBLIC_IPV6) { $("connectError").textContent = "局域网版仅支持局域网 IPv4 地址，公网直连请使用公网版"; return; }
      $("hostInput").value = parsed.host;
      if (parsed.port) $("portInput").value = String(parsed.port);
      if (parsed.tls !== null) $("tlsInput").checked = parsed.tls;
      if (parsed.password) $("passwordInput").value = parsed.password;
      $("connectError").textContent = "已粘贴地址和端口：" + formatHostPort(parsed.host, parsed.port || $("portInput").value);
    } catch (e) {
      $("connectError").textContent = "浏览器不允许读取剪贴板，请手动粘贴";
    }
  };
  $("disconnectBtn").onclick = () => { if (ws) ws.close(); };
  const gamepadButtonMap = { a: 0, b: 1, x: 2, y: 3, lb: 4, rb: 5, back: 8, start: 9, ls: 10, rs: 11, up: 12, down: 13, left: 14, right: 15, guide: 16 };
  const pollGamepad = () => {
    gamepadLoop = null;
    if (!gameMode || !canControl()) return;
    const pads = navigator.getGamepads ? navigator.getGamepads() : [];
    let pad = null;
    for (const item of pads) { if (item && item.connected) { pad = item; break; } }
    if (pad) {
      const buttons = {};
      Object.keys(gamepadButtonMap).forEach((name) => { const b = pad.buttons[gamepadButtonMap[name]]; buttons[name] = !!(b && b.pressed); });
      const axes = {
        lx: pad.axes[0] || 0, ly: -(pad.axes[1] || 0), rx: pad.axes[2] || 0, ry: -(pad.axes[3] || 0),
        lt: pad.buttons[6] ? pad.buttons[6].value : 0, rt: pad.buttons[7] ? pad.buttons[7].value : 0
      };
      const state = JSON.stringify({ buttons, axes });
      if (state !== lastGamepadState) { lastGamepadState = state; send({ type: "gamepad", buttons, axes }); }
    }
    gamepadLoop = requestAnimationFrame(pollGamepad);
  };
  const startGamepadLoop = () => { if (gamepadLoop === null) gamepadLoop = requestAnimationFrame(pollGamepad); };
  const stopGamepadLoop = () => { if (gamepadLoop !== null) { cancelAnimationFrame(gamepadLoop); gamepadLoop = null; } lastGamepadState = ""; };
  $("lowerQualityBtn").onclick = lowerQualityFromPanel;
  $("gameModeBtn").onclick = () => {
    if (!canControl()) return;
    gameMode = !gameMode;
    updateGameModeButton();
    send({ type: "set_game_mode", enabled: gameMode });
    if (gameMode) { lastGamepadState = ""; startGamepadLoop(); status("正在开启游戏模式：低延迟 + 全画质 + 手柄输入"); }
    else { stopGamepadLoop(); status("正在关闭游戏模式…"); }
  };
  $("fullscreenBtn").onclick = () => { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen && document.documentElement.requestFullscreen(); };
  document.addEventListener("fullscreenchange", () => { $("fullscreenBtn").textContent = document.fullscreenElement ? "退出全屏" : "全屏"; });
  $("quality").onchange = () => {
    const q = $("quality").value;
    if (q === "custom") {
      const crf = prompt("自定义画质精细度（12–40，越小越清晰）", $("customCrfInput").value || "20");
      if (crf === null) { $("quality").value = (info && info.quality_preset) || "high"; return; }
      const br = prompt("码率上限（千比特/秒，0=自动）", $("bitrateInput").value || "0");
      if (br === null) { $("quality").value = (info && info.quality_preset) || "high"; return; }
      $("customCrfInput").value = crf;
      $("bitrateInput").value = br;
      send({ type: "set_video", quality: "custom", custom_crf: Number(crf) || 20, bitrate_kbps: Number(br) || 0 });
      return;
    }
    send({ type: "set_video", quality: q });
  };
  $("resolution").onchange = () => send({ type: "set_video", resolution: $("resolution").value });
  $("monitor").onchange = () => send({ type: "set_monitor", monitor: Number($("monitor").value) });
  $("sendTextBtn").onclick = () => { const v = $("textInput").value; if (v) { send({ type: "text", text: v }); $("textInput").value = ""; } };
  $("textInput").addEventListener("keydown", (ev) => { if (ev.key === "Enter") $("sendTextBtn").click(); });
  $("winBtn").onclick = () => send({ type: "key", action: "tap", key: "win" });
  $("altTabBtn").onclick = () => send({ type: "combo", keys: ["lalt", "tab"] });
  $("taskMgrBtn").onclick = () => send({ type: "combo", keys: ["lctrl", "lshift", "esc"] });
  $("clipReadBtn").onclick = async () => { try { const t = await navigator.clipboard.readText(); $("textInput").value = t; send({ type: "clipboard", text: t }); } catch (e) { status("浏览器不允许读取剪贴板"); } };
  $("clipSendBtn").onclick = () => { const t = $("textInput").value; if (t) send({ type: "clipboard", text: t }); };
  $("chatSendBtn").onclick = () => { const v = $("chatInput").value.trim(); if (v) { send({ type: "chat", text: v }); log($("log"), "我: " + v); $("chatInput").value = ""; } };
  $("chatInput").addEventListener("keydown", (ev) => { if (ev.key === "Enter") $("chatSendBtn").click(); });
  $("termSendBtn").onclick = () => { const v = $("termInput").value.trim(); if (v) { send({ type: "terminal", command: v, request_id: termReq++ }); log($("termLog"), "> " + v); $("termInput").value = ""; } };
  $("termInput").addEventListener("keydown", (ev) => { if (ev.key === "Enter") $("termSendBtn").click(); });
  $("listBtn").onclick = () => send({ type: "file_list", path: $("pathInput").value.trim() });
  $("uploadBtn").onclick = uploadFiles;
  const power = (action) => {
    const critical = action === "shutdown" || action === "reboot";
    if (critical && !confirm("将在 5 秒后" + (action === "shutdown" ? "关闭" : "重启") + "远端电脑，请确认已保存全部工作。\n\n确定继续吗？")) return;
    send(critical ? { type: "power", action, delay: 5 } : { type: "power", action });
  };
  const wol = () => {
    const mac = info && info.mac;
    if (!mac) { status("未获取到远端网卡地址，无法发送远程开机包"); return; }
    send({ type: "wol", mac });
    status("正在发送远程开机包…");
  };
  $("lockBtn").onclick = () => power("lock"); $("sleepBtn").onclick = () => power("sleep"); $("logoffBtn").onclick = () => power("logoff");
  $("rebootBtn").onclick = () => power("reboot"); $("shutdownBtn").onclick = () => power("shutdown");
  $("wolBtn").onclick = wol;
  $("hostInput").value = normalizeHost(location.hostname || "");
  $("tlsInput").checked = location.protocol === "https:";
  // ------------------------------------------------ device list & session shell
  const WEB_DEVICE_KEY = "landesk_web_devices";
  const WEB_HISTORY_KEY = "landesk_web_history";
  let sessionAddressShown = false;
  const maskIp = (value) => {
    const text = String(value || "").trim();
    if (!text) return text;
    if (text.includes(":")) return "••••:••••:••••:••••";
    const parts = text.split(".");
    if (parts.length === 4 && parts.every((p) => /^\d{1,3}$/.test(p) && Number(p) <= 255)) return "•••.•••.•••." + parts[3];
    return text;
  };
  const maskHostPort = (host, port) => {
    const text = String(host || "").trim();
    if (!text) return text;
    if (text.startsWith("[")) {
      const end = text.indexOf("]");
      if (end > 0) return "[" + maskIp(text.slice(1, end)) + "]" + text.slice(end + 1);
    }
    const colonCount = (text.match(/:/g) || []).length;
    if (colonCount > 1) return port > 0 ? "[" + maskIp(text) + "]:" + port : maskIp(text);
    if (colonCount === 1) {
      const idx = text.lastIndexOf(":");
      const tail = text.slice(idx + 1);
      if (/^\d+$/.test(tail)) return maskIp(text.slice(0, idx)) + ":" + tail;
      return maskIp(text);
    }
    return port > 0 ? maskIp(text) + ":" + port : maskIp(text);
  };
  const loadWebDevices = () => {
    try {
      const raw = JSON.parse(localStorage.getItem(WEB_DEVICE_KEY) || "[]");
      return Array.isArray(raw) ? raw.filter((d) => d && d.host) : [];
    } catch (e) { return []; }
  };
  const saveWebDevices = (devices) => {
    try { localStorage.setItem(WEB_DEVICE_KEY, JSON.stringify(devices.slice(0, 24))); } catch (e) {}
  };
  const loadWebHistory = () => {
    try {
      const raw = JSON.parse(localStorage.getItem(WEB_HISTORY_KEY) || "[]");
      return Array.isArray(raw) ? raw.filter((d) => d && d.host) : [];
    } catch (e) { return []; }
  };
  const saveWebHistory = (items) => {
    try { localStorage.setItem(WEB_HISTORY_KEY, JSON.stringify(items.slice(0, 30))); } catch (e) {}
  };
  const renderWebHistory = () => {
    const list = $("webHistoryList");
    if (!list) return;
    list.innerHTML = "";
    let items = loadWebHistory();
    const demo = new URLSearchParams(location.search).has("demo");
    if (demo) items = [
      { name: "演示电脑 · 办公室", host: "192.168.1.20", port: 8765, time: Date.now() - 120000, result: "已连接" },
      { name: "演示电脑 · 家里", host: "240e:3b:2f00:1234:5678:9abc:def0:1", port: 8765, time: Date.now() - 86400000, result: "已连接" },
    ];
    if (!items.length) { if ($("webHistoryEmpty")) $("webHistoryEmpty").style.display = "block"; return; }
    if ($("webHistoryEmpty")) $("webHistoryEmpty").style.display = "none";
    const header = document.createElement("div");
    header.className = "notice"; header.textContent = "连接历史（双击条目可重新连接）"; header.style.marginBottom = "8px";
    list.appendChild(header);
    items.forEach((item) => {
      const host = normalizeHost(item.host);
      const port = Number(item.port || 8765);
      const card = document.createElement("div");
      card.className = "device-card";
      const main = document.createElement("div");
      main.className = "device-main";
      const name = document.createElement("div");
      name.className = "device-name";
      name.textContent = item.name || host;
      const addr = document.createElement("div");
      addr.className = "device-addr";
      const when = item.time ? new Date(item.time).toLocaleString() : "";
      addr.textContent = maskHostPort(host, port) + (when ? " · " + when : "");
      main.append(name, addr);
      const open = document.createElement("div");
      open.className = "device-open";
      open.textContent = "重连 ›";
      card.append(main, open);
      card.ondblclick = () => openConnectDialog(host, port);
      card.onclick = () => openConnectDialog(host, port);
      list.appendChild(card);
    });
  };
  const rememberWebDevice = (host, port, name) => {
    if (!host) return;
    const devices = loadWebDevices().filter((d) => !(d.host === host && Number(d.port || 8765) === Number(port || 8765)));
    devices.unshift({ name: name || host, host, port: Number(port || 8765), updated: Date.now() });
    saveWebDevices(devices);
    const history = loadWebHistory().filter((d) => !(d.host === host && Number(d.port || 8765) === Number(port || 8765)));
    history.unshift({ name: name || host, host, port: Number(port || 8765), time: Date.now(), result: "已连接" });
    saveWebHistory(history);
    renderWebHistory();
  };
  const showDevicesScreen = () => {
    $("sessionScreen").classList.remove("active");
    $("devicesScreen").classList.add("active");
    renderWebDevices();
    renderWebHistory();
  };
  const showSessionScreen = () => {
    $("devicesScreen").classList.remove("active");
    $("sessionScreen").classList.add("active");
  };
  const closeDrawer = () => { $("toolsDrawer").classList.remove("open"); $("toolsBackdrop").style.display = "none"; };
  const closeConnectDialog = () => { $("connectPanel").classList.remove("open"); };
  const openConnectDialog = (host, port) => {
    if (host !== undefined) $("hostInput").value = normalizeHost(host);
    if (port !== undefined) $("portInput").value = String(port);
    $("connectError").textContent = "";
    $("connectPanel").classList.add("open");
    setTimeout(() => $("hostInput").focus(), 30);
  };
  const updateSessionAddress = () => {
    const port = Number($("portInput").value || 8765);
    $("sessionAddr").textContent = sessionAddressShown ? formatHostPort(currentHost, port) : maskHostPort(currentHost, port);
    $("toggleSessionAddr").textContent = sessionAddressShown ? "隐藏" : "显示";
  };
  const renderWebDevices = () => {
    const list = $("webDeviceList");
    if (!list) return;
    list.innerHTML = "";
    let devices = loadWebDevices();
    const demo = new URLSearchParams(location.search).has("demo");
    if (demo) {
      devices = [
        { name: "演示电脑 · 办公室", host: "192.168.1.20", port: 8765 },
        { name: "演示电脑 · 家里", host: "240e:3b:2f00:1234:5678:9abc:def0:1", port: 8765 },
      ];
    } else if (location.hostname && location.hostname !== "127.0.0.1" && location.hostname !== "localhost") {
      if (!devices.some((d) => d.host === location.hostname && Number(d.port || 8765) === 8765)) {
        devices = [{ name: "当前主机", host: location.hostname, port: 8765, current: true }].concat(devices);
      }
    }
    if (!devices.length) {
      $("webDeviceEmpty").style.display = "block";
      return;
    }
    $("webDeviceEmpty").style.display = "none";
    devices.forEach((device) => {
      const host = normalizeHost(device.host);
      const port = Number(device.port || 8765);
      const raw = formatHostPort(host, port);
      const card = document.createElement("div");
      card.className = "device-card";
      const thumb = document.createElement("div");
      thumb.className = "device-thumb";
      thumb.textContent = "PC";
      const main = document.createElement("div");
      main.className = "device-main";
      const name = document.createElement("div");
      name.className = "device-name";
      name.textContent = device.name || host;
      const addrRow = document.createElement("div");
      addrRow.className = "device-addr-row";
      const addr = document.createElement("span");
      addr.className = "device-addr";
      addr.textContent = maskHostPort(host, port);
      let shown = false;
      const show = document.createElement("button");
      show.type = "button"; show.className = "chip-btn"; show.textContent = "显示";
      show.onclick = (ev) => { ev.stopPropagation(); shown = !shown; addr.textContent = shown ? raw : maskHostPort(host, port); show.textContent = shown ? "隐藏" : "显示"; };
      const copy = document.createElement("button");
      copy.type = "button"; copy.className = "chip-btn"; copy.textContent = "复制";
      copy.onclick = async (ev) => { ev.stopPropagation(); try { await navigator.clipboard.writeText(raw); if ($("deviceNotice")) $("deviceNotice").textContent = "设备地址已复制"; } catch (e) {} };
      const online = document.createElement("span");
      online.textContent = device.current ? " · 当前主机" : " · 已保存";
      online.style.color = "var(--green)";
      addrRow.append(addr, show, copy, online);
      main.append(name, addrRow);
      const open = document.createElement("div");
      open.className = "device-open";
      open.textContent = "连接 ›";
      card.append(thumb, main, open);
      card.onclick = () => openConnectDialog(host, port);
      list.appendChild(card);
    });
  };
  const onConnectedWeb = (msg) => {
    closeConnectDialog();
    closeDrawer();
    showSessionScreen();
    const port = Number($("portInput").value || 8765);
    if (currentHost) rememberWebDevice(currentHost, port, (msg && msg.host_name) || currentHost);
    sessionAddressShown = false;
    updateSessionAddress();
  };
  const webExtraInit = () => {
    if ($("addDeviceBtn").dataset.hooked) return;
    $("addDeviceBtn").dataset.hooked = "1";
    $("addDeviceBtn").onclick = () => openConnectDialog();
    $("refreshWebDevicesBtn").onclick = () => { if ($("deviceNotice")) $("deviceNotice").textContent = ""; renderWebDevices(); renderWebHistory(); };
    $("connectCloseBtn").onclick = closeConnectDialog;
    $("moreBtn").onclick = () => {
      $("toolsDrawer").classList.add("open");
      $("toolsBackdrop").style.display = "block";
    };
    $("closeDrawerBtn").onclick = closeDrawer;
    $("toolsBackdrop").onclick = closeDrawer;
    $("toggleSessionAddr").onclick = () => { sessionAddressShown = !sessionAddressShown; updateSessionAddress(); };
    $("copySessionAddr").onclick = async () => {
      const port = Number($("portInput").value || 8765);
      try { await navigator.clipboard.writeText(formatHostPort(currentHost, port)); status("连接地址已复制"); } catch (e) {}
    };
    const bar = $("commandBar");
    let dragging = null;
    $("dragHandle").addEventListener("pointerdown", (ev) => {
      const rect = bar.getBoundingClientRect();
      bar.style.left = rect.left + "px"; bar.style.top = rect.top + "px"; bar.style.right = "auto";
      dragging = { dx: ev.clientX - rect.left, dy: ev.clientY - rect.top };
      bar.classList.add("dragging");
      $("dragHandle").setPointerCapture && $("dragHandle").setPointerCapture(ev.pointerId);
    });
    document.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      bar.style.left = Math.max(4, Math.min(window.innerWidth - 120, ev.clientX - dragging.dx)) + "px";
      bar.style.top = Math.max(4, Math.min(window.innerHeight - 40, ev.clientY - dragging.dy)) + "px";
    });
    document.addEventListener("pointerup", () => { dragging = null; bar.classList.remove("dragging"); });
  };

  closeConnectDialog();
  renderWebDevices();
  renderWebHistory();
  setConnectedUi(false);
  webExtraInit();
})();
</script>
</body>
</html>
"""

HTML = (
    HTML.replace("__WEB_TITLE__", E.WEB_TITLE)
    .replace("__ADDR_LABEL__", "网络地址（局域网或公网 IPv6）" if E.SUPPORTS_PUBLIC_IPV6 else "网络地址（局域网）")
    .replace("__ADDR_PLACEHOLDER__", "例如 192.168.1.100 或 2408:..." if E.SUPPORTS_PUBLIC_IPV6 else "例如 192.168.1.100")
    .replace("__TLS_LABEL__", "启用 TLS 加密（使用公网 IPv6 地址时强烈建议开启）" if E.SUPPORTS_PUBLIC_IPV6 else "启用 TLS 加密（局域网内可选开启）")
    .replace(
        "__CONNECT_HINT__",
        "使用公网 IPv6 地址连接时，如果未开启 TLS 加密，会先提醒你确认。"
        if E.SUPPORTS_PUBLIC_IPV6
        else "局域网版仅支持同一局域网内连接，不开放公网 IPv6 地址。",
    )
    .replace("__PUBLIC_IPV6__", "true" if E.SUPPORTS_PUBLIC_IPV6 else "false")
)


class _Handler(BaseHTTPRequestHandler):
    server_version = "LanDeskWeb/" + VERSION

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path == "/health":
            body = json.dumps({"app": "LanDesk", "version": VERSION, "web": True}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, fmt, *args):
        return


class _HTTPServerV6(ThreadingHTTPServer):
    address_family = socket.AF_INET6


class WebClientServer:
    def __init__(self, port: int = WEB_PORT, bind_host: str = "0.0.0.0", ssl_context: Optional[ssl.SSLContext] = None):
        self.port = int(port)
        self.bind_host = bind_host or "0.0.0.0"
        self.ssl_context = ssl_context
        self._httpds: list[ThreadingHTTPServer] = []
        self._threads: list[threading.Thread] = []

    @property
    def running(self) -> bool:
        return bool(self._httpds)

    def start(self) -> None:
        if self._httpds:
            return
        bind_host = str(self.bind_host or "0.0.0.0")
        if bind_host in ("0.0.0.0", "::", "", "dual"):
            targets = [("0.0.0.0", ThreadingHTTPServer), ("::", _HTTPServerV6)] if E.SUPPORTS_PUBLIC_IPV6 else [("0.0.0.0", ThreadingHTTPServer)]
        elif ":" in bind_host:
            targets = [(bind_host, _HTTPServerV6)]
        else:
            targets = [(bind_host, ThreadingHTTPServer)]
        last_error: Optional[Exception] = None
        for host, server_cls in targets:
            try:
                httpd = server_cls((host, self.port), _Handler)
                httpd.daemon_threads = True
                if self.ssl_context is not None:
                    httpd.socket = self.ssl_context.wrap_socket(httpd.socket, server_side=True)
                thread = threading.Thread(target=httpd.serve_forever, name="LanDeskWeb", daemon=True)
                thread.start()
                self._httpds.append(httpd)
                self._threads.append(thread)
            except Exception as exc:
                last_error = exc
                if host == "::":
                    continue
                raise
        if not self._httpds:
            raise last_error or OSError("无法启动网页控制端")

    def stop(self) -> None:
        httpds = list(self._httpds)
        self._httpds.clear()
        for httpd in httpds:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        threads = list(self._threads)
        self._threads.clear()
        for thread in threads:
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=2.0)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="蓝桌网页控制端静态服务")
    parser.add_argument("--port", type=int, default=WEB_PORT)
    parser.add_argument("--bind", default="0.0.0.0")
    args = parser.parse_args()
    server = WebClientServer(port=args.port, bind_host=args.bind)
    server.start()
    print(f"{E.WEB_TITLE}: http://127.0.0.1:{args.port}/")
    try:
        while True:
            import time

            time.sleep(1)
    except KeyboardInterrupt:
        server.stop()
