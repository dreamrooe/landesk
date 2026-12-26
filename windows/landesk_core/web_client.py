"""Built-in browser controller for LanDesk (served on WEB_PORT)."""

from __future__ import annotations

import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from .protocol import VERSION, WEB_PORT


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LanDesk Web 控制端</title>
<style>
:root{--bg:#0b1220;--card:#111c2f;--field:#0a1322;--text:#e6eefb;--muted:#8aa0bd;--accent:#38bdf8;--green:#22c55e;--red:#ef4444;--border:#22344f}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 "Segoe UI",system-ui,sans-serif}
header{display:flex;align-items:center;gap:12px;padding:10px 14px;background:#0f1a2b;border-bottom:1px solid var(--border);flex-wrap:wrap}
header h1{font-size:16px;margin:0;color:var(--accent)}header .spacer{flex:1}
button,select,input{background:var(--field);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:6px 9px;font:inherit}
button{cursor:pointer}button.primary{background:var(--accent);color:#06121f;border-color:var(--accent);font-weight:600}
button.danger{background:var(--red);border-color:var(--red);color:#fff}button:disabled{opacity:.45;cursor:not-allowed}
main{display:grid;grid-template-columns:minmax(0,1fr) 330px;gap:10px;padding:10px;height:calc(100vh - 58px)}
#stage{position:relative;background:#000;border:1px solid var(--border);border-radius:8px;overflow:hidden;display:flex;align-items:center;justify-content:center;min-height:240px}
#screen{max-width:100%;max-height:100%;outline:none;cursor:crosshair;background:#000}
#banner{position:absolute;left:0;right:0;top:0;padding:6px 10px;background:#0b2233;color:#7dd3fc;font-size:12px;display:none}
#status{position:absolute;left:8px;bottom:8px;background:#000a;padding:3px 8px;border-radius:4px;font-size:12px;color:#cbd5e1}
aside{display:flex;flex-direction:column;gap:8px;min-height:0}
.panel{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:10px;display:flex;flex-direction:column;gap:6px;min-height:0}
.panel h2{font-size:13px;margin:0;color:var(--muted);font-weight:600}
.row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.row>*{min-width:0}
.row input[type=text],.row input[type=password]{flex:1}
#log{flex:1;min-height:80px;max-height:180px;overflow:auto;background:#020617;border:1px solid var(--border);border-radius:6px;padding:6px;font:12px/1.4 Consolas,monospace;white-space:pre-wrap}
#files{max-height:150px;overflow:auto;border:1px solid var(--border);border-radius:6px;background:#020617}
.file{display:flex;justify-content:space-between;gap:8px;padding:4px 6px;border-bottom:1px solid #122033;cursor:pointer;font-size:12px}.file:hover{background:#0f1a2b}
.file.dir{color:#7dd3fc}.file small{color:var(--muted)}
#connectPanel{position:fixed;inset:0;background:#000c;display:flex;align-items:center;justify-content:center;z-index:20}
#connectBox{width:min(420px,92vw);background:var(--card);border:1px solid var(--border);border-radius:12px;padding:18px;display:flex;flex-direction:column;gap:10px}
#connectBox h2{margin:0;color:var(--accent)}#connectBox label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--muted)}
#connectBox input,#connectBox select{padding:8px}
@media(max-width:900px){main{grid-template-columns:1fr;height:auto}#stage{height:55vh}aside{max-height:none}}
</style>
</head>
<body>
<header>
  <h1>LanDesk Web</h1>
  <span id="hostInfo" style="color:var(--muted)">未连接</span>
  <span class="spacer"></span>
  <select id="quality" title="画质"><option value="low">低</option><option value="medium">中</option><option value="high" selected>高</option><option value="ultra">超清</option></select>
  <select id="resolution" title="分辨率"><option value="native">原始</option><option value="1080p">1080p</option><option value="720p">720p</option><option value="540p">540p</option></select>
  <select id="monitor" title="显示器"><option value="0">显示器 1</option></select>
  <button id="fullscreenBtn">全屏</button>
  <button id="disconnectBtn" class="danger" disabled>断开</button>
</header>
<main>
  <section id="stage">
    <div id="banner"></div>
    <canvas id="screen" tabindex="0" width="1280" height="720"></canvas>
    <div id="status">请先连接</div>
  </section>
  <aside>
    <div class="panel">
      <h2>控制</h2>
      <div class="row">
        <input id="textInput" type="text" placeholder="输入文字发送到远端（支持中文）">
        <button id="sendTextBtn">发送</button>
      </div>
      <div class="row">
        <button id="winBtn">Win</button><button id="altTabBtn">Alt+Tab</button><button id="taskMgrBtn">任务管理器</button>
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
      <h2>终端 / CMD</h2>
      <div id="termLog" style="max-height:110px;overflow:auto;background:#020617;border:1px solid var(--border);border-radius:6px;padding:6px;font:12px/1.4 Consolas,monospace;white-space:pre-wrap"></div>
      <div class="row"><input id="termInput" type="text" placeholder="命令，如 ipconfig"><button id="termSendBtn">执行</button></div>
    </div>
    <div class="panel">
      <h2>远端文件</h2>
      <div class="row"><input id="pathInput" type="text" placeholder="目录路径（留空=用户主目录）"><button id="listBtn">刷新</button></div>
      <div id="files"></div>
      <div class="row"><input id="uploadInput" type="file" multiple><button id="uploadBtn">上传</button></div>
    </div>
    <div class="panel">
      <h2>电源</h2>
      <div class="row">
        <button id="lockBtn">锁定</button><button id="sleepBtn">睡眠</button><button id="logoffBtn">注销</button>
        <button id="rebootBtn" class="danger">重启</button><button id="shutdownBtn" class="danger">关机</button>
      </div>
    </div>
  </aside>
</main>
<div id="connectPanel">
  <div id="connectBox">
    <h2>连接 LanDesk 被控端</h2>
    <label>主机 IP<input id="hostInput" type="text" placeholder="例如 192.168.1.100"></label>
    <label>端口<input id="portInput" type="number" value="8765"></label>
    <label>模式<select id="modeInput"><option value="control">控制模式</option><option value="view">仅观看</option></select></label>
    <label>访问密码（可选）<input id="passwordInput" type="password" autocomplete="off"></label>
    <label>TOTP 验证码（可选）<input id="totpInput" type="text" inputmode="numeric" maxlength="8"></label>
    <label style="flex-direction:row;align-items:center;gap:6px"><input id="tlsInput" type="checkbox" style="width:auto"> 使用 TLS（wss）</label>
    <div class="row"><button id="connectBtn" class="primary" style="flex:1">连接</button></div>
    <div id="connectError" style="color:#fca5a5;font-size:12px;min-height:18px"></div>
    <div style="color:var(--muted);font-size:11px">浏览器控制端使用 JPEG 画面；音频/麦克风/批注请使用 Windows 客户端。</div>
  </div>
</div>
<script>
(() => {
  const $ = (id) => document.getElementById(id);
  const canvas = $("screen"), ctx = canvas.getContext("2d");
  let ws = null, info = null, mode = "view", display = null, seq = 0;
  let transferId = 1, downloads = new Map(), uploads = new Map(), pendingUpload = null;
  let termReq = 1, lastFrameAt = 0, frameCount = 0, statsTimer = null;
  const status = (text) => { $("status").textContent = text; };
  const banner = (text) => { const b = $("banner"); b.textContent = text; b.style.display = text ? "block" : "none"; };
  const log = (el, text) => { el.textContent += text + "\n"; el.scrollTop = el.scrollHeight; };
  const send = (obj) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj)); };
  const setConnectedUi = (connected) => {
    $("disconnectBtn").disabled = !connected;
    document.querySelectorAll("aside button, aside input, header select").forEach((el) => { el.disabled = !connected; });
    if (connected && mode !== "control") {
      ["textInput","sendTextBtn","winBtn","altTabBtn","taskMgrBtn","clipReadBtn","clipSendBtn","chatSendBtn","chatInput","termSendBtn","termInput","uploadBtn","uploadInput","lockBtn","sleepBtn","logoffBtn","rebootBtn","shutdownBtn"].forEach((id) => { const el = $(id); if (el) el.disabled = true; });
    }
  };
  const connect = () => {
    const host = $("hostInput").value.trim();
    const port = $("portInput").value.trim() || "8765";
    if (!host) { $("connectError").textContent = "请输入主机 IP"; return; }
    const tls = $("tlsInput").checked;
    const scheme = tls ? "wss" : "ws";
    $("connectError").textContent = "正在连接…";
    try { ws = new WebSocket(scheme + "://" + host + ":" + port + "/"); ws.binaryType = "arraybuffer"; }
    catch (e) { $("connectError").textContent = String(e); return; }
    ws.onopen = () => { $("connectError").textContent = "等待认证…"; };
    ws.onerror = () => { $("connectError").textContent = "连接失败，请检查 IP、端口、TLS 设置"; };
    ws.onclose = (ev) => { status("连接已断开"); banner(""); setConnectedUi(false); $("connectPanel").style.display = "flex"; $("connectError").textContent = ev.reason || "连接已断开"; };
    ws.onmessage = (ev) => {
      if (typeof ev.data === "string") { handleText(JSON.parse(ev.data)); return; }
      handleBinary(ev.data);
    };
  };
  const handleText = (msg) => {
    switch (msg.type) {
      case "challenge": {
        const auth = {
          type: "auth", role: "controller", mode: $("modeInput").value, name: "Web-" + (navigator.platform || "Browser"),
          fps: 60, codec: "jpeg", quality: $("quality").value, resolution: $("resolution").value,
          color_mode: "420", hardware: false, bitrate_kbps: 0, monitor: 0, audio: false, mic: false,
          app: "LanDesk", version: "2.0.0"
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
      case "hello_ok":
        info = msg; mode = msg.mode || "view";
        $("connectPanel").style.display = "none";
        $("hostInfo").textContent = (msg.host_name || "远端") + " · " + (mode === "control" ? "控制模式" : "仅观看模式");
        if (msg.monitors && msg.monitors.length) {
          const sel = $("monitor"); sel.innerHTML = "";
          msg.monitors.forEach((m, i) => { const o = document.createElement("option"); o.value = String(i); o.textContent = "显示器 " + (i + 1) + (m.primary ? "（主）" : ""); sel.appendChild(o); });
          sel.value = String(msg.monitor || 0);
        }
        if (msg.quality_preset) $("quality").value = msg.quality_preset;
        if (msg.resolution) $("resolution").value = msg.resolution;
        banner(mode === "control" ? "" : (msg.mode_reason ? "已降为仅观看：" + msg.mode_reason : "仅观看模式：不会向远端发送鼠标或键盘操作"));
        setConnectedUi(true); status("已连接"); canvas.focus();
        break;
      case "error":
        $("connectError").textContent = msg.message || "连接被拒绝";
        if (ws) ws.close();
        break;
      case "stats":
        status((msg.fps || 0).toFixed(0) + " fps · " + (msg.kbps || 0).toFixed(0) + " KB/s · " + (msg.clients || 0) + " 连接");
        break;
      case "toast": status(msg.text || ""); break;
      case "clipboard": $("textInput").value = msg.text || ""; break;
      case "chat": log($("log"), (msg.from || "远端") + ": " + (msg.text || "")); break;
      case "terminal_result":
        log($("termLog"), "> " + (msg.command || "") + "\n" + (msg.output || msg.error || ""));
        break;
      case "power_result": status("电源操作 " + (msg.action || "") + (msg.ok ? " 成功" : " 失败")); break;
      case "wol_result": status("WOL " + (msg.ok ? "已发送" : "失败")); break;
      case "video_changed":
        if (msg.quality) $("quality").value = msg.quality;
        if (msg.resolution) $("resolution").value = msg.resolution;
        status("画质已切换：" + (msg.codec || "") + " / " + (msg.quality || "") + " / " + (msg.resolution || ""));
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
        banner(mode === "control" ? "" : (msg.reason ? "已降为仅观看：" + msg.reason : "仅观看模式"));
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
  const formatSize = (n) => { const u = ["B","KB","MB","GB"]; let v = n, i = 0; while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; } return i ? v.toFixed(1) + " " + u[i] : v + " B"; };
  const downloadFile = (path) => { send({ type: "file_download_request", transfer_id: transferId++, path: path, offset: 0 }); status("正在请求下载…"); };
  const acceptDownload = (msg) => {
    downloads.set(msg.transfer_id, { name: msg.name || "download.bin", chunks: [] });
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
  canvas.addEventListener("mousemove", (ev) => { if (!canControl()) return; const [x, y] = norm(ev); send({ type: "mouse", action: "move", x, y }); });
  canvas.addEventListener("mousedown", (ev) => { if (!canControl()) return; canvas.focus(); const [x, y] = norm(ev); const button = ev.button === 2 ? "right" : ev.button === 1 ? "middle" : "left"; send({ type: "mouse", action: "down", button, x, y }); ev.preventDefault(); });
  canvas.addEventListener("mouseup", (ev) => { if (!canControl()) return; const [x, y] = norm(ev); const button = ev.button === 2 ? "right" : ev.button === 1 ? "middle" : "left"; send({ type: "mouse", action: "up", button, x, y }); });
  canvas.addEventListener("contextmenu", (ev) => ev.preventDefault());
  canvas.addEventListener("wheel", (ev) => { if (!canControl()) return; send({ type: "wheel", delta: ev.deltaY < 0 ? 120 : -120 }); ev.preventDefault(); }, { passive: false });
  const keyMap = { Enter: "enter", Backspace: "backspace", Tab: "tab", Escape: "esc", Delete: "delete", ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Home: "home", End: "end", PageUp: "pageup", PageDown: "pagedown", " ": "space", Control: "lctrl", Shift: "lshift", Alt: "lalt", Meta: "lwin" };
  canvas.addEventListener("keydown", (ev) => {
    if (!canControl()) return;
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
  $("disconnectBtn").onclick = () => { if (ws) ws.close(); };
  $("fullscreenBtn").onclick = () => { const el = $("stage"); if (document.fullscreenElement) document.exitFullscreen(); else el.requestFullscreen && el.requestFullscreen(); };
  $("quality").onchange = () => send({ type: "set_video", quality: $("quality").value });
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
  const power = (action) => { if ((action === "shutdown" || action === "reboot") && !confirm("确定要" + (action === "shutdown" ? "关闭" : "重启") + "远端电脑吗？")) return; send({ type: "power", action }); };
  $("lockBtn").onclick = () => power("lock"); $("sleepBtn").onclick = () => power("sleep"); $("logoffBtn").onclick = () => power("logoff");
  $("rebootBtn").onclick = () => power("reboot"); $("shutdownBtn").onclick = () => power("shutdown");
  $("hostInput").value = location.hostname || "";
  $("tlsInput").checked = location.protocol === "https:";
  $("connectPanel").style.display = "flex";
  setConnectedUi(false);
})();
</script>
</body>
</html>
"""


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


class WebClientServer:
    def __init__(self, port: int = WEB_PORT, bind_host: str = "0.0.0.0", ssl_context: Optional[ssl.SSLContext] = None):
        self.port = int(port)
        self.bind_host = bind_host or "0.0.0.0"
        self.ssl_context = ssl_context
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    def start(self) -> None:
        if self._httpd is not None:
            return
        httpd = ThreadingHTTPServer((self.bind_host, self.port), _Handler)
        httpd.daemon_threads = True
        if self.ssl_context is not None:
            httpd.socket = self.ssl_context.wrap_socket(httpd.socket, server_side=True)
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, name="LanDeskWeb", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        thread = self._thread
        self._thread = None
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="LanDesk Web 控制端静态服务")
    parser.add_argument("--port", type=int, default=WEB_PORT)
    parser.add_argument("--bind", default="0.0.0.0")
    args = parser.parse_args()
    server = WebClientServer(port=args.port, bind_host=args.bind)
    server.start()
    print(f"LanDesk Web 控制端: http://127.0.0.1:{args.port}/")
    try:
        while True:
            import time

            time.sleep(1)
    except KeyboardInterrupt:
        server.stop()
