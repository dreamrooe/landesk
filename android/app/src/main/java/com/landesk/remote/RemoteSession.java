package com.landesk.remote;

import android.content.ContentResolver;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.MediaCodec;
import android.media.MediaFormat;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Surface;
import android.provider.OpenableColumns;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.InputStream;
import java.nio.ByteBuffer;
import java.net.ConnectException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.security.cert.X509Certificate;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.WebSocket;
import okhttp3.WebSocketListener;
import okio.ByteString;

/** Single WebSocket session to a LanDesk Windows host. All listener callbacks run on the main thread. */
public final class RemoteSession {
    private static final String TAG = "LanDesk";
    private static final RemoteSession INSTANCE = new RemoteSession();

    public enum State {IDLE, CONNECTING, AUTHENTICATING, CONNECTED, DISCONNECTED, ERROR}

    public interface Listener {
        void onStateChanged(State state, String message);

        void onAuthenticated(HelloInfo info);

        void onFrame(Bitmap bitmap, int seq);

        default void onVideoSize(int width, int height) {
        }

        void onStats(float fps, float kbps);

        void onClipboard(String text);

        void onToast(String text);

        void onModeChanged(String mode, String reason);

        void onFileStarted(String name, long size, int index, int total);

        void onFileProgress(String name, long sent, long total, int index, int totalFiles);

        void onFileDone(String name, int index, int total);

        void onFileError(String name, String message);

        void onFileBatchDone(int count, long totalSize);

        default void onCursorState(boolean visible, boolean relative) {
        }

        default void onGameModeChanged(boolean enabled, boolean gamepadAvailable) {
        }

        default void onNetworkStats(float fps, float kbps, int dropped, int targetFps, String quality) {
        }

        default void onLatency(float latencyMs) {
        }

        interface ConflictHandler {
            void choose(String choice);
        }

        default void onControlConflict(String currentController, ConflictHandler handler) {
            if (handler != null) {
                handler.choose("view");
            }
        }

        default void onTakenOver(String by, String message) {
        }
    }

    public static final class HelloInfo {
        public int clientId;
        public String hostName = "电脑";
        public String mode = "view";
        public String requestedMode = "view";
        public String modeReason = "";
        public int screenW;
        public int screenH;
        public int frameW;
        public int frameH;
        public int fps = Protocol.DEFAULT_FPS;
        public String codec = "jpeg";
        public boolean allowControl = true;
        public String version = "";
        public float cursorX = 0.5f;
        public float cursorY = 0.5f;
        public boolean cursorVisible = true;
        public boolean cursorRelative = false;
        public boolean gameMode = false;
        public boolean gamepadAvailable = false;
        public int targetFps = Protocol.DEFAULT_FPS;
        public String quality = "high";
        public String qualityPreset = "high";
        public String resolution = "native";
        public String colorMode = "420";
        public boolean hardware = true;
        public int bitrateKbps = 0;
        public int customCrf = 20;
        public int monitor = 0;
        public int monitorCount = 1;
        public String mac = "";
    }

    private static final class FrameData {
        final byte[] data;
        final Protocol.FrameHeader header;

        FrameData(byte[] data, Protocol.FrameHeader header) {
            this.data = data;
            this.header = header;
        }
    }

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final OkHttpClient httpClient = new OkHttpClient.Builder()
            .connectTimeout(5, java.util.concurrent.TimeUnit.SECONDS)
            .readTimeout(0, java.util.concurrent.TimeUnit.MILLISECONDS)
            .writeTimeout(10, java.util.concurrent.TimeUnit.SECONDS)
            .pingInterval(20, java.util.concurrent.TimeUnit.SECONDS)
            .retryOnConnectionFailure(false)
            .build();
    private volatile OkHttpClient tlsClient;
    private final ExecutorService decoder = Executors.newSingleThreadExecutor();
    private final ExecutorService videoExecutor = Executors.newSingleThreadExecutor();
    private final ExecutorService fileExecutor = Executors.newSingleThreadExecutor();
    private final Object videoLock = new Object();
    private final ArrayDeque<FrameData> videoQueue = new ArrayDeque<>();
    private boolean videoThreadRunning = false;
    private Surface videoSurface;
    private MediaCodec videoCodec;
    private int videoCodecWidth = 0;
    private int videoCodecHeight = 0;
    private int videoSurfaceGeneration = 0;
    private int videoCodecGeneration = -1;
    private boolean videoNeedKeyframe = true;
    private boolean videoFallbackRequested = false;
    private long lastKeyframeRequest = 0L;
    private int notifiedVideoWidth = 0;
    private int notifiedVideoHeight = 0;
    private static final boolean H264_SUPPORTED = detectH264Support();
    private final AtomicReference<FrameData> pendingFrame = new AtomicReference<>();
    private final AtomicBoolean decoding = new AtomicBoolean(false);
    private final AtomicBoolean fileSending = new AtomicBoolean(false);
    private final AtomicInteger nextTransferId = new AtomicInteger(1);
    private final Object fileLock = new Object();
    private int pendingTransferId = -1;
    private String pendingResult = null;
    private CountDownLatch pendingLatch = null;

    private volatile Listener listener;
    private volatile State state = State.IDLE;
    private volatile HelloInfo info;
    private volatile WebSocket webSocket;
    private volatile boolean manualClose = false;
    private volatile String requestedMode = "control";
    private volatile String clientName = "Android";
    private volatile int requestedFps = Protocol.DEFAULT_FPS;
    private volatile String requestedCodec = H264_SUPPORTED ? "h264" : "jpeg";
    private volatile String lastClipboard = "";
    private volatile boolean tlsFallbackTried = false;
    private volatile boolean usingTls = false;
    private volatile String targetHost = "";
    private volatile int targetPort = Protocol.DEFAULT_PORT;

    private int generation = 0;
    private boolean finished = true;

    private long statsStart = 0;
    private int statsFrames = 0;
    private long statsBytes = 0;

    private RemoteSession() {
    }

    public static RemoteSession getInstance() {
        return INSTANCE;
    }

    public State getState() {
        return state;
    }

    public HelloInfo getInfo() {
        return info;
    }

    public String getLastClipboard() {
        return lastClipboard;
    }

    public void setListener(Listener newListener) {
        this.listener = newListener;
    }

    public void clearListener(Listener oldListener) {
        if (this.listener == oldListener) {
            this.listener = null;
        }
    }

    public void connect(String host, int port, String mode, String name) {
        connect(host, port, mode, name, Protocol.DEFAULT_FPS);
    }

    public void connect(String host, int port, String mode, String name, int fps) {
        WebSocket old = webSocket;
        if (old != null) {
            try {
                old.close(1000, "reconnect");
            } catch (Exception ignored) {
            }
        }
        final int gen;
        synchronized (this) {
            gen = ++generation;
            finished = false;
            manualClose = false;
            state = State.CONNECTING;
            info = null;
            webSocket = null;
        }
        this.requestedMode = "control".equals(mode) ? "control" : "view";
        this.clientName = name == null ? "Android" : name;
        this.requestedFps = Protocol.isValidFps(fps) ? fps : Protocol.DEFAULT_FPS;
        this.requestedCodec = H264_SUPPORTED ? "h264" : "jpeg";
        this.lastClipboard = "";
        this.tlsFallbackTried = false;
        this.usingTls = false;
        pendingFrame.set(null);
        synchronized (videoLock) {
            videoQueue.clear();
            videoNeedKeyframe = true;
            videoFallbackRequested = false;
            notifiedVideoWidth = 0;
            notifiedVideoHeight = 0;
        }
        videoExecutor.execute(this::releaseVideoCodecLocked);
        statsStart = SystemClock.uptimeMillis();
        statsFrames = 0;
        statsBytes = 0;
        postState(State.CONNECTING, "正在连接…");
        try {
            String cleanHost = host == null ? "" : host.trim();
            if (cleanHost.startsWith("[") && cleanHost.endsWith("]")) {
                cleanHost = cleanHost.substring(1, cleanHost.length() - 1);
            }
            targetHost = cleanHost;
            targetPort = port;
            startSocket(gen, false);
        } catch (Exception e) {
            finish(gen, State.ERROR, "地址格式不正确，请检查网络地址和端口");
        }
    }

    private OkHttpClient getTlsClient() {
        OkHttpClient existing = tlsClient;
        if (existing != null) {
            return existing;
        }
        synchronized (this) {
            if (tlsClient != null) {
                return tlsClient;
            }
            try {
                final X509TrustManager trustAll = new X509TrustManager() {
                    @Override
                    public void checkClientTrusted(X509Certificate[] chain, String authType) {
                    }

                    @Override
                    public void checkServerTrusted(X509Certificate[] chain, String authType) {
                    }

                    @Override
                    public X509Certificate[] getAcceptedIssuers() {
                        return new X509Certificate[0];
                    }
                };
                SSLContext sslContext = SSLContext.getInstance("TLS");
                sslContext.init(null, new TrustManager[]{trustAll}, new java.security.SecureRandom());
                tlsClient = new OkHttpClient.Builder()
                        .sslSocketFactory(sslContext.getSocketFactory(), trustAll)
                        .hostnameVerifier((hostname, session) -> true)
                        .connectTimeout(5, java.util.concurrent.TimeUnit.SECONDS)
                        .readTimeout(0, java.util.concurrent.TimeUnit.MILLISECONDS)
                        .writeTimeout(10, java.util.concurrent.TimeUnit.SECONDS)
                        .pingInterval(20, java.util.concurrent.TimeUnit.SECONDS)
                        .retryOnConnectionFailure(false)
                        .build();
            } catch (Exception e) {
                tlsClient = httpClient;
            }
            return tlsClient;
        }
    }

    private void startSocket(int gen, boolean tls) {
        String cleanHost = targetHost == null ? "" : targetHost;
        String hostPart = cleanHost.contains(":") ? "[" + cleanHost + "]" : cleanHost;
        String scheme = tls ? "wss://" : "ws://";
        Request request = new Request.Builder().url(scheme + hostPart + ":" + targetPort + "/").build();
        OkHttpClient client = tls ? getTlsClient() : httpClient;
        WebSocket ws = client.newWebSocket(request, new SocketListener(gen));
        webSocket = ws;
    }

    public void disconnect() {
        WebSocket ws;
        synchronized (this) {
            generation++;
            manualClose = true;
            ws = webSocket;
            webSocket = null;
            finished = true;
            state = State.DISCONNECTED;
        }
        pendingFrame.set(null);
        synchronized (videoLock) {
            videoQueue.clear();
            videoNeedKeyframe = true;
        }
        videoExecutor.execute(this::releaseVideoCodecLocked);
        failPendingTransfer("连接已断开");
        if (ws != null) {
            try {
                ws.close(1000, "bye");
            } catch (Exception ignored) {
            }
        }
        postState(State.DISCONNECTED, "已断开连接");
    }

    private void finish(int gen, State newState, String message) {
        synchronized (this) {
            if (gen != generation || finished) {
                return;
            }
            finished = true;
            state = newState;
        }
        failPendingTransfer("连接已断开");
        postState(newState, message);
    }

    private void postState(final State newState, final String message) {
        mainHandler.post(() -> {
            Listener l = listener;
            if (l != null) {
                l.onStateChanged(newState, message);
            }
        });
    }

    private void postAuthenticated(final HelloInfo hello) {
        mainHandler.post(() -> {
            Listener l = listener;
            if (l != null) {
                l.onAuthenticated(hello);
            }
        });
    }

    private String friendlyError(Throwable t) {
        Throwable cause = t;
        for (int i = 0; i < 5 && cause != null; i++) {
            if (cause instanceof ConnectException) {
                return "连接被拒绝：请确认电脑已开启被控，且网络地址和端口正确";
            }
            if (cause instanceof SocketTimeoutException) {
                return "连接超时：请检查手机/电视与电脑是否在同一局域网，以及电脑防火墙是否放行";
            }
            if (cause instanceof UnknownHostException) {
                return "无法解析地址，请检查网络地址是否正确";
            }
            String msg = cause.getMessage();
            if (msg != null) {
                String lower = msg.toLowerCase();
                if (lower.contains("econnrefused") || lower.contains("connection refused")) {
                    return "连接被拒绝：请确认电脑已开启被控，且网络地址和端口正确";
                }
                if (lower.contains("timeout") || lower.contains("timed out")) {
                    return "连接超时：请检查手机/电视与电脑是否在同一局域网，以及电脑防火墙是否放行";
                }
            }
            cause = cause.getCause();
        }
        String msg = t.getMessage();
        if (tlsFallbackTried) {
            return "网络不可用或连接已断开：请确认电脑已开启被控、手机与电脑在同一网络；若被控端开启了 TLS 加密，请确认手机端已更新到最新版";
        }
        return "连接失败：" + (msg == null || msg.isEmpty() ? "未知错误" : msg);
    }

    private void handleText(WebSocket ws, int gen, String text) {
        if (gen != generation) {
            return;
        }
        JSONObject message;
        try {
            message = new JSONObject(text);
        } catch (JSONException e) {
            return;
        }
        String type = message.optString("type", "");
        switch (type) {
            case "challenge": {
                try {
                    JSONObject auth = new JSONObject();
                    auth.put("type", "auth");
                    auth.put("role", "controller");
                    auth.put("mode", requestedMode);
                    auth.put("name", clientName);
                    auth.put("fps", requestedFps);
                    auth.put("codec", requestedCodec);
                    auth.put("app", Protocol.APP_NAME);
                    auth.put("version", Protocol.VERSION);
                    auth.put("conflict_choice", true);
                    ws.send(auth.toString());
                } catch (JSONException e) {
                    finish(gen, State.ERROR, "连接失败：无法构造连接请求");
                }
                break;
            }
            case "error": {
                String msg = message.optString("message", "连接被拒绝");
                finish(gen, State.ERROR, msg);
                try {
                    ws.close(4001, "error");
                } catch (Exception ignored) {
                }
                break;
            }
            case "control_conflict": {
                final String current = message.optString("current_controller", "其他控制端");
                mainHandler.post(() -> {
                    Listener l = listener;
                    Listener.ConflictHandler handler = choice -> {
                        String picked = "takeover".equals(choice) ? "takeover" : "view";
                        try {
                            JSONObject reply = new JSONObject();
                            reply.put("type", "conflict_choice");
                            reply.put("choice", picked);
                            ws.send(reply.toString());
                        } catch (JSONException ignored) {
                        }
                    };
                    if (l != null) {
                        l.onControlConflict(current, handler);
                    } else {
                        handler.choose("view");
                    }
                });
                break;
            }
            case "taken_over": {
                final String by = message.optString("by", "");
                final String takenMessage = message.optString("message", "你已被其他控制端接管");
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onTakenOver(by, takenMessage);
                    }
                });
                break;
            }
            case "hello_ok": {
                HelloInfo hello = parseHello(message);
                synchronized (this) {
                    if (gen != generation || finished) {
                        return;
                    }
                    info = hello;
                    state = State.CONNECTED;
                    requestedCodec = "h264".equals(hello.codec) ? "h264" : "jpeg";
                }
                postAuthenticated(hello);
                postState(State.CONNECTED, "已连接");
                break;
            }
            case "clipboard": {
                String clip = message.optString("text", "");
                lastClipboard = clip;
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onClipboard(clip);
                    }
                });
                break;
            }
            case "toast": {
                String toast = message.optString("text", "");
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onToast(toast);
                    }
                });
                break;
            }
            case "fps_changed": {
                int fps = message.optInt("fps", requestedFps);
                if (Protocol.isValidFps(fps)) {
                    requestedFps = fps;
                    HelloInfo current = info;
                    if (current != null) {
                        current.fps = fps;
                    }
                }
                break;
            }
            case "codec_changed": {
                String codec = "h264".equals(message.optString("codec", "")) ? "h264" : "jpeg";
                requestedCodec = codec;
                HelloInfo current = info;
                if (current != null) {
                    current.codec = codec;
                }
                if ("jpeg".equals(codec)) {
                    synchronized (videoLock) {
                        videoQueue.clear();
                        videoNeedKeyframe = true;
                    }
                    videoExecutor.execute(this::releaseVideoCodecLocked);
                    notifyVideoSize(0, 0);
                } else {
                    synchronized (videoLock) {
                        videoNeedKeyframe = true;
                    }
                    requestKeyframe();
                }
                break;
            }
            case "video_changed": {
                HelloInfo current = info;
                if (current != null) {
                    current.qualityPreset = message.optString("quality", current.qualityPreset);
                    current.resolution = message.optString("resolution", current.resolution);
                    current.colorMode = message.optString("color_mode", current.colorMode);
                    current.hardware = message.optBoolean("hardware", current.hardware);
                    current.bitrateKbps = message.optInt("bitrate_kbps", current.bitrateKbps);
                    current.customCrf = message.optInt("custom_crf", current.customCrf);
                    String codec = message.optString("codec", current.codec);
                    if ("h264".equals(codec) || "jpeg".equals(codec)) {
                        current.codec = codec;
                    }
                }
                break;
            }
            case "monitor_changed": {
                HelloInfo current = info;
                if (current != null) {
                    current.monitor = message.optInt("monitor", current.monitor);
                }
                break;
            }
            case "mode_changed": {
                final String mode = "control".equals(message.optString("mode", "")) ? "control" : "view";
                final String reason = message.optString("reason", "");
                HelloInfo current = info;
                if (current != null) {
                    current.mode = mode;
                    current.modeReason = reason;
                }
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onModeChanged(mode, reason);
                    }
                });
                break;
            }
            case "file_accept":
                completeTransfer(message.optInt("transfer_id", -1), "accept");
                break;
            case "file_received":
                completeTransfer(message.optInt("transfer_id", -1), "received");
                break;
            case "file_error": {
                String msg = message.optString("message", "文件传输失败");
                completeTransfer(message.optInt("transfer_id", -1), "error:" + msg);
                break;
            }
            case "file_batch_done": {
                final int count = message.optInt("count", 0);
                final long totalSize = message.optLong("total_size", 0);
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onFileBatchDone(count, totalSize);
                    }
                });
                break;
            }
            case "stats": {
                final float fps = (float) message.optDouble("fps", 0.0);
                final float kbps = (float) message.optDouble("kbps", 0.0);
                final int dropped = message.optInt("dropped", 0);
                final int targetFps = message.optInt("target_fps", requestedFps);
                final String quality = message.optString("quality", "high");
                HelloInfo current = info;
                if (current != null) {
                    current.targetFps = targetFps;
                    current.quality = quality;
                }
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onNetworkStats(fps, kbps, dropped, targetFps, quality);
                    }
                });
                break;
            }
            case "pong": {
                double sent = message.optDouble("t", 0.0);
                if (sent > 0.0) {
                    final float latency = (float) Math.max(0.0, (System.currentTimeMillis() / 1000.0 - sent) * 1000.0);
                    mainHandler.post(() -> {
                        Listener l = listener;
                        if (l != null) {
                            l.onLatency(latency);
                        }
                    });
                }
                break;
            }
            case "cursor_state": {
                final boolean visible = message.optBoolean("visible", true);
                final boolean relative = message.optBoolean("relative", !visible);
                HelloInfo current = info;
                if (current != null) {
                    current.cursorVisible = visible;
                    current.cursorRelative = relative;
                }
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onCursorState(visible, relative);
                    }
                });
                break;
            }
            case "game_mode_changed": {
                final boolean enabled = message.optBoolean("enabled", false);
                final boolean gamepadAvailable = message.optBoolean("gamepad_available", false);
                HelloInfo current = info;
                if (current != null) {
                    current.gameMode = enabled;
                    current.gamepadAvailable = gamepadAvailable;
                }
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onGameModeChanged(enabled, gamepadAvailable);
                    }
                });
                break;
            }
            default:
                break;
        }
    }

    private void completeTransfer(int transferId, String result) {
        synchronized (fileLock) {
            if (transferId == pendingTransferId && pendingLatch != null) {
                pendingResult = result;
                pendingLatch.countDown();
            }
        }
    }

    private void failPendingTransfer(String message) {
        synchronized (fileLock) {
            if (pendingLatch != null) {
                pendingResult = "error:" + message;
                pendingLatch.countDown();
            }
        }
    }

    private String waitForTransfer(int transferId, long timeoutMs) {
        CountDownLatch latch;
        synchronized (fileLock) {
            if (transferId != pendingTransferId || pendingLatch == null) {
                return "error:连接已断开";
            }
            latch = pendingLatch;
        }
        try {
            if (!latch.await(timeoutMs, TimeUnit.MILLISECONDS)) {
                return "error:等待电脑响应超时";
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return "error:已取消";
        }
        synchronized (fileLock) {
            return pendingResult == null ? "error:未知错误" : pendingResult;
        }
    }

    private void clearPendingTransfer(int transferId) {
        synchronized (fileLock) {
            if (transferId == pendingTransferId) {
                pendingTransferId = -1;
                pendingResult = null;
                pendingLatch = null;
            }
        }
    }

    private HelloInfo parseHello(JSONObject message) {
        HelloInfo hello = new HelloInfo();
        hello.clientId = message.optInt("client_id", 0);
        hello.hostName = message.optString("host_name", "电脑");
        hello.mode = "control".equals(message.optString("mode", "")) ? "control" : "view";
        hello.requestedMode = "control".equals(message.optString("requested_mode", requestedMode)) ? "control" : "view";
        hello.modeReason = message.optString("mode_reason", "");
        hello.screenW = message.optInt("screen_w", 0);
        hello.screenH = message.optInt("screen_h", 0);
        hello.frameW = message.optInt("frame_w", 0);
        hello.frameH = message.optInt("frame_h", 0);
        int fps = message.optInt("fps", Protocol.DEFAULT_FPS);
        hello.fps = Protocol.isValidFps(fps) ? fps : Protocol.DEFAULT_FPS;
        hello.codec = "h264".equals(message.optString("codec", "")) ? "h264" : "jpeg";
        hello.allowControl = message.optBoolean("allow_control", true);
        hello.version = message.optString("version", "");
        hello.cursorX = (float) message.optDouble("cursor_x", 0.5);
        hello.cursorY = (float) message.optDouble("cursor_y", 0.5);
        hello.cursorVisible = message.optBoolean("cursor_visible", true);
        hello.cursorRelative = message.optBoolean("cursor_relative", false);
        hello.gameMode = message.optBoolean("game_mode", false);
        hello.gamepadAvailable = message.optBoolean("gamepad_available", false);
        hello.targetFps = message.optInt("target_fps", hello.fps);
        hello.quality = message.optString("quality", "high");
        hello.qualityPreset = message.optString("quality_preset", "high");
        hello.resolution = message.optString("resolution", "native");
        hello.colorMode = message.optString("color_mode", "420");
        hello.hardware = message.optBoolean("hardware", true);
        hello.bitrateKbps = message.optInt("bitrate_kbps", 0);
        hello.customCrf = message.optInt("custom_crf", 20);
        hello.monitor = message.optInt("monitor", 0);
        org.json.JSONArray monitors = message.optJSONArray("monitors");
        hello.monitorCount = monitors != null ? Math.max(1, monitors.length()) : 1;
        hello.mac = message.optString("mac", "");
        return hello;
    }

    private void handleBinary(int gen, ByteString bytes) {
        if (gen != generation) {
            return;
        }
        byte[] data = bytes.toByteArray();
        Protocol.FrameHeader header = Protocol.parseVideoFrame(data);
        if (header == null) {
            return;
        }
        statsFrames++;
        statsBytes += data.length;
        long now = SystemClock.uptimeMillis();
        long elapsed = now - statsStart;
        if (elapsed >= 1000) {
            final float fps = statsFrames * 1000f / elapsed;
            final float kbps = statsBytes * 1000f / elapsed / 1024f;
            statsFrames = 0;
            statsBytes = 0;
            statsStart = now;
            mainHandler.post(() -> {
                Listener l = listener;
                if (l != null) {
                    l.onStats(fps, kbps);
                }
            });
        }
        if ("h264".equals(header.codec)) {
            enqueueH264Frame(data, header);
            return;
        }
        pendingFrame.set(new FrameData(data, header));
        if (decoding.compareAndSet(false, true)) {
            decoder.execute(this::decodeLoop);
        }
    }

    private static boolean detectH264Support() {
        try {
            MediaCodec codec = MediaCodec.createDecoderByType("video/avc");
            codec.release();
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    private void enqueueH264Frame(byte[] data, Protocol.FrameHeader header) {
        boolean keyframe = isKeyframe(data, header.jpegOffset, header.jpegLength);
        synchronized (videoLock) {
            if (videoFallbackRequested) {
                return;
            }
            if (videoNeedKeyframe) {
                if (!keyframe) {
                    requestKeyframeLocked();
                    return;
                }
                videoNeedKeyframe = false;
            }
            if (videoQueue.size() >= 12) {
                videoQueue.clear();
                videoNeedKeyframe = true;
                requestKeyframeLocked();
                if (!keyframe) {
                    return;
                }
                videoNeedKeyframe = false;
            }
            videoQueue.add(new FrameData(data, header));
            if (!videoThreadRunning) {
                videoThreadRunning = true;
                videoExecutor.execute(this::videoLoop);
            }
        }
        if (header.width != notifiedVideoWidth || header.height != notifiedVideoHeight) {
            notifiedVideoWidth = header.width;
            notifiedVideoHeight = header.height;
            notifyVideoSize(header.width, header.height);
        }
    }

    private void notifyVideoSize(final int width, final int height) {
        mainHandler.post(() -> {
            Listener l = listener;
            if (l != null) {
                l.onVideoSize(width, height);
            }
        });
    }

    private void requestKeyframe() {
        synchronized (videoLock) {
            requestKeyframeLocked();
        }
    }

    private void requestKeyframeLocked() {
        long now = SystemClock.uptimeMillis();
        if (now - lastKeyframeRequest < 150L) {
            return;
        }
        lastKeyframeRequest = now;
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "keyframe");
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    private static boolean isKeyframe(byte[] data, int offset, int length) {
        int end = Math.min(data.length, offset + length);
        int i = offset;
        while (i + 3 < end) {
            if (data[i] == 0 && data[i + 1] == 0) {
                int scLen = 0;
                if (data[i + 2] == 1) {
                    scLen = 3;
                } else if (i + 3 < end && data[i + 2] == 0 && data[i + 3] == 1) {
                    scLen = 4;
                }
                if (scLen > 0) {
                    int nalStart = i + scLen;
                    if (nalStart < end && (data[nalStart] & 0x1F) == 5) {
                        return true;
                    }
                    i = nalStart;
                    continue;
                }
            }
            i++;
        }
        return false;
    }

    private static byte[] extractNal(byte[] data, int offset, int length, int wantedType) {
        int end = Math.min(data.length, offset + length);
        int i = offset;
        while (i + 3 < end) {
            if (data[i] == 0 && data[i + 1] == 0) {
                int scLen = 0;
                if (data[i + 2] == 1) {
                    scLen = 3;
                } else if (i + 3 < end && data[i + 2] == 0 && data[i + 3] == 1) {
                    scLen = 4;
                }
                if (scLen > 0) {
                    int nalStart = i + scLen;
                    if (nalStart < end && (data[nalStart] & 0x1F) == wantedType) {
                        int next = end;
                        int j = nalStart + 1;
                        while (j + 2 < end) {
                            if (data[j] == 0 && data[j + 1] == 0 && (data[j + 2] == 1 || (j + 3 < end && data[j + 2] == 0 && data[j + 3] == 1))) {
                                next = j;
                                break;
                            }
                            j++;
                        }
                        return Arrays.copyOfRange(data, i, next);
                    }
                    i = nalStart;
                    continue;
                }
            }
            i++;
        }
        return null;
    }

    private void videoLoop() {
        while (true) {
            FrameData frame;
            synchronized (videoLock) {
                frame = videoQueue.poll();
                if (frame == null) {
                    videoThreadRunning = false;
                    return;
                }
            }
            try {
                decodeH264Frame(frame);
            } catch (Exception e) {
                Log.w(TAG, "H.264 decode failed", e);
                fallbackToJpeg();
                return;
            }
        }
    }

    private void decodeH264Frame(FrameData frame) throws Exception {
        Surface surface;
        int surfaceGeneration;
        synchronized (videoLock) {
            surface = videoSurface;
            surfaceGeneration = videoSurfaceGeneration;
        }
        if (surface == null || !surface.isValid()) {
            synchronized (videoLock) {
                videoNeedKeyframe = true;
            }
            return;
        }
        Protocol.FrameHeader header = frame.header;
        MediaCodec codec;
        synchronized (videoLock) {
            codec = videoCodec;
        }
        if (codec == null || videoCodecGeneration != surfaceGeneration || videoCodecWidth != header.width || videoCodecHeight != header.height) {
            releaseVideoCodecLocked();
            byte[] sps = extractNal(frame.data, header.jpegOffset, header.jpegLength, 7);
            byte[] pps = extractNal(frame.data, header.jpegOffset, header.jpegLength, 8);
            if (sps == null || pps == null) {
                synchronized (videoLock) {
                    videoNeedKeyframe = true;
                }
                requestKeyframe();
                return;
            }
            MediaFormat format = MediaFormat.createVideoFormat("video/avc", header.width, header.height);
            format.setByteBuffer("csd-0", ByteBuffer.wrap(sps));
            format.setByteBuffer("csd-1", ByteBuffer.wrap(pps));
            format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 2 * 1024 * 1024);
            codec = MediaCodec.createDecoderByType("video/avc");
            codec.configure(format, surface, null, 0);
            codec.start();
            synchronized (videoLock) {
                videoCodec = codec;
                videoCodecWidth = header.width;
                videoCodecHeight = header.height;
                videoCodecGeneration = surfaceGeneration;
            }
        }
        int inIndex = codec.dequeueInputBuffer(10000);
        if (inIndex < 0) {
            synchronized (videoLock) {
                videoQueue.clear();
                videoNeedKeyframe = true;
            }
            requestKeyframe();
            return;
        }
        ByteBuffer input = codec.getInputBuffer(inIndex);
        if (input == null) {
            return;
        }
        input.clear();
        int length = header.jpegLength;
        if (length > input.capacity()) {
            synchronized (videoLock) {
                videoQueue.clear();
                videoNeedKeyframe = true;
            }
            requestKeyframe();
            return;
        }
        input.put(frame.data, header.jpegOffset, length);
        codec.queueInputBuffer(inIndex, 0, length, System.nanoTime() / 1000L, 0);
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (true) {
            int outIndex = codec.dequeueOutputBuffer(info, 0);
            if (outIndex >= 0) {
                codec.releaseOutputBuffer(outIndex, true);
            } else if (outIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                MediaFormat outFormat = codec.getOutputFormat();
                int width = outFormat.containsKey(MediaFormat.KEY_WIDTH) ? outFormat.getInteger(MediaFormat.KEY_WIDTH) : header.width;
                int height = outFormat.containsKey(MediaFormat.KEY_HEIGHT) ? outFormat.getInteger(MediaFormat.KEY_HEIGHT) : header.height;
                if (width != notifiedVideoWidth || height != notifiedVideoHeight) {
                    notifiedVideoWidth = width;
                    notifiedVideoHeight = height;
                    notifyVideoSize(width, height);
                }
            } else {
                break;
            }
        }
    }

    private void fallbackToJpeg() {
        boolean shouldSend;
        synchronized (videoLock) {
            shouldSend = !videoFallbackRequested;
            videoFallbackRequested = true;
            videoQueue.clear();
            videoNeedKeyframe = true;
        }
        releaseVideoCodecLocked();
        if (!shouldSend) {
            return;
        }
        requestedCodec = "jpeg";
        HelloInfo current = info;
        if (current != null) {
            current.codec = "jpeg";
        }
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "set_codec");
            obj.put("codec", "jpeg");
            send(obj);
        } catch (JSONException ignored) {
        }
        notifyVideoSize(0, 0);
    }

    private void releaseVideoCodecLocked() {
        MediaCodec codec;
        synchronized (videoLock) {
            codec = videoCodec;
            videoCodec = null;
            videoCodecWidth = 0;
            videoCodecHeight = 0;
            videoCodecGeneration = -1;
        }
        if (codec != null) {
            try {
                codec.stop();
            } catch (Exception ignored) {
            }
            try {
                codec.release();
            } catch (Exception ignored) {
            }
        }
    }

    public void setVideoSurface(final Surface surface) {
        boolean changed;
        synchronized (videoLock) {
            changed = videoSurface != surface;
            if (changed) {
                videoSurface = surface;
                videoSurfaceGeneration++;
                videoQueue.clear();
                videoNeedKeyframe = true;
            }
        }
        if (!changed) {
            return;
        }
        videoExecutor.execute(() -> {
            releaseVideoCodecLocked();
            if (surface != null && surface.isValid() && "h264".equals(requestedCodec)) {
                requestKeyframe();
            }
        });
    }

    private void decodeLoop() {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inPreferredConfig = Bitmap.Config.RGB_565;
        while (true) {
            FrameData frame = pendingFrame.getAndSet(null);
            if (frame == null) {
                decoding.set(false);
                if (pendingFrame.get() == null || !decoding.compareAndSet(false, true)) {
                    break;
                }
                continue;
            }
            Bitmap bitmap = null;
            try {
                bitmap = BitmapFactory.decodeByteArray(frame.data, frame.header.jpegOffset, frame.header.jpegLength, options);
            } catch (OutOfMemoryError e) {
                Log.w(TAG, "frame decode OOM", e);
            } catch (Exception e) {
                Log.w(TAG, "frame decode failed", e);
            }
            if (bitmap != null) {
                final Bitmap decoded = bitmap;
                final int seq = frame.header.seq;
                mainHandler.post(() -> {
                    Listener l = listener;
                    if (l != null) {
                        l.onFrame(decoded, seq);
                    } else {
                        decoded.recycle();
                    }
                });
            }
        }
    }

    private void send(JSONObject payload) {
        WebSocket ws = webSocket;
        if (ws == null || state != State.CONNECTED) {
            return;
        }
        try {
            ws.send(payload.toString());
        } catch (Exception ignored) {
        }
    }

    private static double round5(float value) {
        return Math.round(value * 100000.0) / 100000.0;
    }

    public boolean setFps(int fps) {
        if (!Protocol.isValidFps(fps)) {
            return false;
        }
        requestedFps = fps;
        HelloInfo current = info;
        if (current != null) {
            current.fps = fps;
        }
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "set_fps");
            obj.put("fps", fps);
            send(obj);
        } catch (JSONException ignored) {
        }
        return true;
    }

    public void sendMouseMove(float nx, float ny) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "mouse");
            obj.put("action", "move");
            obj.put("x", round5(clamp01(nx)));
            obj.put("y", round5(clamp01(ny)));
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendMouseMoveRelative(float dx, float dy) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "mouse");
            obj.put("action", "move");
            obj.put("relative", true);
            obj.put("dx", round5(dx));
            obj.put("dy", round5(dy));
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendMouseButtonRelative(String action, String button) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "mouse");
            obj.put("action", action);
            obj.put("button", button);
            obj.put("relative", true);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendPower(String action, int delay) {
        WebSocket ws = webSocket;
        if (ws == null || state != State.CONNECTED) {
            return;
        }
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "power");
            obj.put("action", action);
            if (delay > 0) {
                obj.put("delay", delay);
            }
            ws.send(obj.toString());
        } catch (JSONException ignored) {
        }
    }

    public void sendWol(String mac) {
        WebSocket ws = webSocket;
        if (ws == null || state != State.CONNECTED) {
            return;
        }
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "wol");
            if (mac != null && !mac.isEmpty()) {
                obj.put("mac", mac);
            }
            ws.send(obj.toString());
        } catch (JSONException ignored) {
        }
    }

    public void sendPing() {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "ping");
            obj.put("t", System.currentTimeMillis() / 1000.0);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void setVideoQuality(String quality) {
        setVideo("quality", quality);
    }

    public void setVideo(String key, Object value) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "set_video");
            obj.put(key, value);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void setVideoSettings(String quality, String resolution, String codec, String colorMode, boolean hardware) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "set_video");
            if (quality != null) obj.put("quality", quality);
            if (resolution != null) obj.put("resolution", resolution);
            if (codec != null) obj.put("codec", codec);
            if (colorMode != null) obj.put("color_mode", colorMode);
            obj.put("hardware", hardware);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void setMonitor(int monitor) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "set_monitor");
            obj.put("monitor", Math.max(0, monitor));
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void setGameMode(boolean enabled) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "set_game_mode");
            obj.put("enabled", enabled);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendGamepad(JSONObject buttons, JSONObject axes) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "gamepad");
            obj.put("buttons", buttons);
            obj.put("axes", axes);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendMouseButton(String action, String button, float nx, float ny) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "mouse");
            obj.put("action", action);
            obj.put("button", button);
            obj.put("x", round5(clamp01(nx)));
            obj.put("y", round5(clamp01(ny)));
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendWheel(int delta) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "wheel");
            obj.put("delta", delta);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendKeyTap(String key) {
        sendKey("tap", key);
    }

    public void sendKey(String action, String key) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "key");
            obj.put("action", action);
            obj.put("key", key);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendCombo(String... keys) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "combo");
            JSONArray array = new JSONArray();
            for (String key : keys) {
                array.put(key);
            }
            obj.put("keys", array);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendText(String text) {
        if (text == null || text.isEmpty()) {
            return;
        }
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "text");
            obj.put("text", text.length() > 20000 ? text.substring(0, 20000) : text);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendClipboard(String text) {
        if (text == null || text.isEmpty()) {
            return;
        }
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "clipboard");
            obj.put("text", text.length() > 200000 ? text.substring(0, 200000) : text);
            send(obj);
        } catch (JSONException ignored) {
        }
    }

    public void sendFiles(final List<Uri> uris, final ContentResolver resolver) {
        if (state != State.CONNECTED) {
            postFileError("", "尚未连接电脑");
            return;
        }
        HelloInfo current = info;
        if (current != null && !"control".equals(current.mode)) {
            postFileError("", "当前为仅观看模式，无法发送文件");
            return;
        }
        if (uris == null || uris.isEmpty()) {
            postFileError("", "没有选择文件");
            return;
        }
        if (!fileSending.compareAndSet(false, true)) {
            postFileError("", "正在发送文件，请稍候");
            return;
        }
        final int gen = generation;
        fileExecutor.execute(() -> uploadFiles(gen, uris, resolver));
    }

    private boolean isConnected(int gen) {
        return gen == generation && state == State.CONNECTED;
    }

    private boolean sendJson(JSONObject payload) {
        WebSocket ws = webSocket;
        if (ws == null || state != State.CONNECTED) {
            return false;
        }
        try {
            return ws.send(payload.toString());
        } catch (Exception e) {
            return false;
        }
    }

    private boolean sendBytes(byte[] data) {
        WebSocket ws = webSocket;
        if (ws == null || state != State.CONNECTED) {
            return false;
        }
        try {
            return ws.send(ByteString.of(data));
        } catch (Exception e) {
            return false;
        }
    }

    private void sendCancel(int transferId) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("type", "file_cancel");
            obj.put("transfer_id", transferId);
            sendJson(obj);
        } catch (JSONException ignored) {
        }
    }

    private String queryDisplayName(ContentResolver resolver, Uri uri) {
        String name = null;
        Cursor cursor = null;
        try {
            cursor = resolver.query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null);
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    name = cursor.getString(idx);
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (cursor != null) {
                try {
                    cursor.close();
                } catch (Exception ignored) {
                }
            }
        }
        if (name == null || name.trim().isEmpty()) {
            name = uri.getLastPathSegment();
        }
        if (name == null || name.trim().isEmpty()) {
            name = "file";
        }
        return name;
    }

    private long querySize(ContentResolver resolver, Uri uri) {
        Cursor cursor = null;
        try {
            cursor = resolver.query(uri, new String[]{OpenableColumns.SIZE}, null, null, null);
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.SIZE);
                if (idx >= 0 && !cursor.isNull(idx)) {
                    return cursor.getLong(idx);
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (cursor != null) {
                try {
                    cursor.close();
                } catch (Exception ignored) {
                }
            }
        }
        return -1;
    }

    private void uploadFiles(int gen, List<Uri> uris, ContentResolver resolver) {
        try {
            String batchId = UUID.randomUUID().toString().replace("-", "").substring(0, 16);
            int total = uris.size();
            int sentCount = 0;
            for (int i = 0; i < total; i++) {
                if (!isConnected(gen)) {
                    break;
                }
                Uri uri = uris.get(i);
                String name = queryDisplayName(resolver, uri);
                long size = querySize(resolver, uri);
                int index = i + 1;
                postFileStarted(name, size, index, total);
                int transferId = nextTransferId.getAndIncrement() & 0x7FFFFFFF;
                if (transferId == 0) {
                    transferId = nextTransferId.getAndIncrement() & 0x7FFFFFFF;
                }
                synchronized (fileLock) {
                    pendingTransferId = transferId;
                    pendingResult = null;
                    pendingLatch = new CountDownLatch(1);
                }
                boolean accepted = false;
                try {
                    JSONObject offer = new JSONObject();
                    offer.put("type", "file_offer");
                    offer.put("transfer_id", transferId);
                    offer.put("name", name);
                    offer.put("size", size);
                    offer.put("batch_id", batchId);
                    if (!sendJson(offer)) {
                        throw new IllegalStateException("连接已断开");
                    }
                    String result = waitForTransfer(transferId, 15000);
                    if (!"accept".equals(result)) {
                        String msg = result.startsWith("error:") ? result.substring(6) : "电脑未接受文件";
                        postFileError(name, msg);
                        sendCancel(transferId);
                        if (!isConnected(gen)) {
                            break;
                        }
                        continue;
                    }
                    accepted = true;
                    InputStream input = resolver.openInputStream(uri);
                    if (input == null) {
                        throw new IllegalStateException("无法读取文件");
                    }
                    long sent = 0;
                    long lastEmit = 0;
                    byte[] buffer = new byte[Protocol.FILE_CHUNK_SIZE];
                    try {
                        while (true) {
                            if (!isConnected(gen)) {
                                throw new IllegalStateException("连接已断开");
                            }
                            int read = input.read(buffer);
                            if (read <= 0) {
                                break;
                            }
                            byte[] packed = Protocol.packFileChunk(transferId, buffer, 0, read);
                            if (!sendBytes(packed)) {
                                throw new IllegalStateException("连接已断开");
                            }
                            sent += read;
                            long now = SystemClock.uptimeMillis();
                            if (now - lastEmit >= 150) {
                                lastEmit = now;
                                postFileProgress(name, sent, size, index, total);
                            }
                        }
                    } finally {
                        try {
                            input.close();
                        } catch (Exception ignored) {
                        }
                    }
                    synchronized (fileLock) {
                        pendingTransferId = transferId;
                        pendingResult = null;
                        pendingLatch = new CountDownLatch(1);
                    }
                    JSONObject end = new JSONObject();
                    end.put("type", "file_end");
                    end.put("transfer_id", transferId);
                    if (!sendJson(end)) {
                        throw new IllegalStateException("连接已断开");
                    }
                    String endResult = waitForTransfer(transferId, 60000);
                    if (!"received".equals(endResult)) {
                        String msg = endResult.startsWith("error:") ? endResult.substring(6) : "电脑未确认接收";
                        postFileError(name, msg);
                        continue;
                    }
                    sentCount++;
                    postFileDone(name, index, total);
                } catch (Exception e) {
                    String msg = e.getMessage();
                    postFileError(name, msg == null || msg.isEmpty() ? "发送失败" : msg);
                    if (accepted) {
                        sendCancel(transferId);
                    }
                    if (!isConnected(gen)) {
                        break;
                    }
                } finally {
                    clearPendingTransfer(transferId);
                }
            }
            if (sentCount > 0 && isConnected(gen)) {
                try {
                    JSONObject end = new JSONObject();
                    end.put("type", "file_batch_end");
                    end.put("batch_id", batchId);
                    sendJson(end);
                } catch (JSONException ignored) {
                }
            }
        } finally {
            fileSending.set(false);
        }
    }

    private void postFileStarted(final String name, final long size, final int index, final int total) {
        mainHandler.post(() -> {
            Listener l = listener;
            if (l != null) {
                l.onFileStarted(name, size, index, total);
            }
        });
    }

    private void postFileProgress(final String name, final long sent, final long total, final int index, final int totalFiles) {
        mainHandler.post(() -> {
            Listener l = listener;
            if (l != null) {
                l.onFileProgress(name, sent, total, index, totalFiles);
            }
        });
    }

    private void postFileDone(final String name, final int index, final int total) {
        mainHandler.post(() -> {
            Listener l = listener;
            if (l != null) {
                l.onFileDone(name, index, total);
            }
        });
    }

    private void postFileError(final String name, final String message) {
        mainHandler.post(() -> {
            Listener l = listener;
            if (l != null) {
                l.onFileError(name, message);
            }
        });
    }

    private static float clamp01(float value) {
        if (Float.isNaN(value)) {
            return 0.5f;
        }
        return Math.max(0f, Math.min(1f, value));
    }

    private final class SocketListener extends WebSocketListener {
        private final int gen;

        SocketListener(int gen) {
            this.gen = gen;
        }

        @Override
        public void onOpen(WebSocket webSocket, Response response) {
            if (gen != generation || webSocket != RemoteSession.this.webSocket) {
                return;
            }
            synchronized (RemoteSession.this) {
                if (gen != generation || finished) {
                    return;
                }
                state = State.AUTHENTICATING;
            }
            postState(State.AUTHENTICATING, "正在连接…");
        }

        @Override
        public void onMessage(WebSocket webSocket, String text) {
            if (webSocket != RemoteSession.this.webSocket) {
                return;
            }
            handleText(webSocket, gen, text);
        }

        @Override
        public void onMessage(WebSocket webSocket, ByteString bytes) {
            if (webSocket != RemoteSession.this.webSocket) {
                return;
            }
            handleBinary(gen, bytes);
        }

        @Override
        public void onClosing(WebSocket webSocket, int code, String reason) {
            if (gen != generation) {
                return;
            }
            try {
                webSocket.close(1000, null);
            } catch (Exception ignored) {
            }
        }

        @Override
        public void onClosed(WebSocket webSocket, int code, String reason) {
            if (gen != generation || webSocket != RemoteSession.this.webSocket) {
                return;
            }
            if (manualClose) {
                finish(gen, State.DISCONNECTED, "已断开连接");
            } else {
                finish(gen, State.DISCONNECTED, "与电脑的连接已断开");
            }
        }

        @Override
        public void onFailure(WebSocket webSocket, Throwable t, Response response) {
            if (gen != generation || webSocket != RemoteSession.this.webSocket) {
                return;
            }
            if (manualClose) {
                finish(gen, State.DISCONNECTED, "已断开连接");
            } else if (!tlsFallbackTried && !(t instanceof UnknownHostException)) {
                tlsFallbackTried = true;
                usingTls = true;
                postState(State.CONNECTING, "正在尝试加密连接…");
                synchronized (RemoteSession.this) {
                    if (gen != generation || finished) {
                        return;
                    }
                    RemoteSession.this.webSocket = null;
                }
                startSocket(gen, true);
            } else {
                finish(gen, State.ERROR, friendlyError(t));
            }
        }
    }
}
