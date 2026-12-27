package com.landesk.remote;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.Dialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.text.style.UnderlineSpan;
import android.view.DisplayCutout;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.view.inputmethod.BaseInputConnection;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

import org.json.JSONObject;

/** Full-screen remote viewer with touch, D-pad, soft keyboard and remote tools. */
public class ViewerActivity extends Activity implements RemoteSession.Listener {
    private RemoteSession session;
    private RemoteView remoteView;
    private SurfaceView videoSurfaceView;
    private TextView tvHostTitle;
    private TextView tvViewerStats;
    private TextView tvModeBadge;
    private TextView tvHint;
    private LinearLayout topBar;
    private Button btnDisconnect;
    private Button btnKeyboard;
    private Button btnZoom;
    private Button btnTools;
    private Button btnCollapseBar;
    private Button btnExpandBar;
    private LinearLayout keyboardBar;
    private Button btnKbPhone;
    private Button btnKbPc;
    private Button btnKbClose;
    private LinearLayout keyboardShortcutRow;
    private boolean phoneKeyboardActive = false;
    private long phoneKeyboardRequestTime = 0L;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private Runnable hideHintRunnable;
    private Dialog toolsDialog;
    private Dialog textDialog;
    private Dialog pcKeyboardDialog;
    private boolean toolsDialogShowing = false;
    private boolean textDialogShowing = false;
    private boolean pcKeyboardShowing = false;
    private EditText keyboardSink;
    private boolean resettingKeyboardSink = false;
    private static final String KEYBOARD_SENTINEL = "\u200B";
    private int currentFps = Protocol.DEFAULT_FPS;
    private boolean finishing = false;
    private boolean hasTouchscreen = true;
    private String mode = "view";
    private static final int REQUEST_PICK_FILES = 1001;
    private ClipboardManager clipboardManager;
    private ClipboardManager.OnPrimaryClipChangedListener clipboardListener;
    private String lastClipboard = "";
    private boolean clipboardInitialized = false;
    private boolean clipboardListenerRegistered = false;
    private boolean filePickerOpen = false;
    private int rotationMode = 0;
    private int topBarInsetRight = 0;
    private boolean gameMode = false;
    private boolean gamepadAvailable = false;
    private boolean gamepadHintShown = false;
    private long lastGamepadSend = 0L;
    private final Set<String> gamepadButtons = new LinkedHashSet<>();
    private final Map<String, Float> gamepadAxes = new HashMap<>();
    private static final String[] GAMEPAD_BUTTONS = new String[]{
            "a", "b", "x", "y", "lb", "rb", "back", "start", "ls", "rs", "guide", "up", "down", "left", "right"
    };
    private LinearLayout netPanel;
    private TextView netText;
    private TextView netWarn;
    private Button netLowerBtn;
    private int netTopInset = 0;
    private float netLatency = 0f;
    private float netFps = 0f;
    private float netKbps = 0f;
    private int netDropped = 0;
    private int netTargetFps = 120;
    private String netQuality = "high";
    private int netUnstableCount = 0;
    private boolean netInitialShown = false;
    private final Runnable netHideRunnable = () -> {
        if (netPanel != null) {
            netPanel.setVisibility(View.GONE);
        }
    };
    private final Runnable pingRunnable = new Runnable() {
        @Override
        public void run() {
            if (session != null && session.getState() == RemoteSession.State.CONNECTED) {
                session.sendPing();
                handler.postDelayed(this, 1000);
            }
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        session = RemoteSession.getInstance();
        rotationMode = getSharedPreferences("landesk", MODE_PRIVATE).getInt("viewer_rotation_mode", 0);
        applyRotationMode();
        setContentView(R.layout.activity_viewer);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        remoteView = findViewById(R.id.remoteView);
        videoSurfaceView = findViewById(R.id.videoSurface);
        videoSurfaceView.getHolder().addCallback(new SurfaceHolder.Callback() {
            @Override
            public void surfaceCreated(SurfaceHolder holder) {
                session.setVideoSurface(holder.getSurface());
            }

            @Override
            public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {
                session.setVideoSurface(holder.getSurface());
            }

            @Override
            public void surfaceDestroyed(SurfaceHolder holder) {
                session.setVideoSurface(null);
            }
        });
        tvHostTitle = findViewById(R.id.tvHostTitle);
        tvViewerStats = findViewById(R.id.tvViewerStats);
        tvModeBadge = findViewById(R.id.tvModeBadge);
        tvHint = findViewById(R.id.tvHint);
        topBar = findViewById(R.id.topBar);
        topBar.setOnApplyWindowInsetsListener((v, insets) -> {
            int rightInset = 0;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                rightInset = insets.getInsets(WindowInsets.Type.navigationBars()).right;
            } else {
                rightInset = insets.getSystemWindowInsetRight();
            }
            topBarInsetRight = rightInset;
            applyOrientationLayout();
            return insets;
        });
        btnDisconnect = findViewById(R.id.btnDisconnect);
        btnDisconnect.bringToFront();
        btnKeyboard = findViewById(R.id.btnKeyboard);
        btnZoom = findViewById(R.id.btnZoom);
        btnTools = findViewById(R.id.btnTools);
        btnCollapseBar = findViewById(R.id.btnCollapseBar);
        btnExpandBar = findViewById(R.id.btnExpandBar);
        keyboardBar = findViewById(R.id.keyboardBar);
        btnKbPhone = findViewById(R.id.btnKbPhone);
        btnKbPc = findViewById(R.id.btnKbPc);
        btnKbClose = findViewById(R.id.btnKbClose);
        keyboardShortcutRow = findViewById(R.id.keyboardShortcutRow);
        keyboardSink = findViewById(R.id.keyboardSink);
        buildNetworkPanel();
        applyOrientationLayout();
        setupKeyboardSink();
        setupKeyboardBar();

        hasTouchscreen = getPackageManager().hasSystemFeature("android.hardware.touchscreen");
        tvHint.setMaxWidth((int) (getResources().getDisplayMetrics().widthPixels * 0.9f));
        hideHintRunnable = () -> tvHint.setVisibility(View.GONE);

        remoteView.setListener(new RemoteView.Listener() {
            @Override
            public void onOpenTools() {
                showToolsDialog();
            }

            @Override
            public void onModeBlocked() {
                showHint("当前为仅观看模式，无法操作电脑");
            }

            @Override
            public void onVideoRectChanged(Rect rect) {
                updateVideoSurfaceRect(rect);
            }
        });

        btnDisconnect.setOnClickListener(v -> disconnectAndFinish());
        btnKeyboard.setOnClickListener(v -> showKeyboardInput());
        btnZoom.setOnClickListener(v -> showZoomDialog());
        btnTools.setOnClickListener(v -> showToolsDialog());
        btnCollapseBar.setOnClickListener(v -> collapseTopBar());
        btnExpandBar.setOnClickListener(v -> expandTopBar());
        Button bottomTaskView = findViewById(R.id.btnBottomTaskView);
        Button bottomShowDesktop = findViewById(R.id.btnBottomShowDesktop);
        Button bottomKeyboard = findViewById(R.id.btnBottomKeyboard);
        Button bottomTools = findViewById(R.id.btnBottomTools);
        bottomTaskView.setOnClickListener(v -> {
            if ("control".equals(mode)) {
                session.sendCombo("win", "tab");
            } else {
                showHint("仅观看模式无法操作远端");
            }
        });
        bottomShowDesktop.setOnClickListener(v -> {
            if ("control".equals(mode)) {
                session.sendCombo("win", "d");
            } else {
                showHint("仅观看模式无法操作远端");
            }
        });
        bottomKeyboard.setOnClickListener(v -> showKeyboardInput());
        bottomTools.setOnClickListener(v -> showToolsDialog());
        remoteView.setOnTouchListener((v, event) -> {
            if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
                hideKeyboardInput();
            }
            return false;
        });

        clipboardManager = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        clipboardListener = () -> {
            if (finishing) {
                return;
            }
            String text = readClipboardText();
            if (text == null || text.isEmpty() || text.equals(lastClipboard)) {
                return;
            }
            lastClipboard = text;
            if ("control".equals(mode)) {
                session.sendClipboard(text);
                showHint("已同步本机剪贴板到电脑");
            }
        };

        enterImmersiveMode();
        remoteView.requestFocus();
        session.setListener(this);
        showHint(hasTouchscreen
                ? "单指拖动移动指针 · 单指点击=左键 · 双指点击=右键 · 单指长按=左键长按 · 双指长按=右键长按 · 三指滑动=滚轮 · 双指捏合=缩放"
                : "方向键移动鼠标 · OK 左键 · 返回/菜单打开工具 · 剪贴板自动同步");
        RemoteSession.HelloInfo info = session.getInfo();
        if (info != null) {
            applyInfo(info);
        }
    }

    @Override
    public boolean dispatchGenericMotionEvent(MotionEvent event) {
        int source = event.getSource();
        if ((source & InputDevice.SOURCE_JOYSTICK) == InputDevice.SOURCE_JOYSTICK
                || (source & InputDevice.SOURCE_GAMEPAD) == InputDevice.SOURCE_GAMEPAD) {
            if (handleGamepadMotion(event)) {
                return true;
            }
        }
        return super.dispatchGenericMotionEvent(event);
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        String name = gamepadButtonName(event.getKeyCode());
        if (name != null) {
            if (!gameMode) {
                if (event.getAction() == KeyEvent.ACTION_DOWN && !gamepadHintShown) {
                    gamepadHintShown = true;
                    showHint("请先在“工具 → 游戏模式”中开启游戏模式再使用手柄");
                }
                return super.dispatchKeyEvent(event);
            }
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                gamepadButtons.add(name);
                sendGamepadState(true);
                return true;
            }
            if (event.getAction() == KeyEvent.ACTION_UP) {
                gamepadButtons.remove(name);
                sendGamepadState(true);
                return true;
            }
        }
        return super.dispatchKeyEvent(event);
    }

    private static String gamepadButtonName(int keyCode) {
        switch (keyCode) {
            case KeyEvent.KEYCODE_BUTTON_A: return "a";
            case KeyEvent.KEYCODE_BUTTON_B: return "b";
            case KeyEvent.KEYCODE_BUTTON_X: return "x";
            case KeyEvent.KEYCODE_BUTTON_Y: return "y";
            case KeyEvent.KEYCODE_BUTTON_L1: return "lb";
            case KeyEvent.KEYCODE_BUTTON_R1: return "rb";
            case KeyEvent.KEYCODE_BUTTON_L2: return "lt";
            case KeyEvent.KEYCODE_BUTTON_R2: return "rt";
            case KeyEvent.KEYCODE_BUTTON_SELECT: return "back";
            case KeyEvent.KEYCODE_BUTTON_START: return "start";
            case KeyEvent.KEYCODE_BUTTON_THUMBL: return "ls";
            case KeyEvent.KEYCODE_BUTTON_THUMBR: return "rs";
            case KeyEvent.KEYCODE_BUTTON_MODE: return "guide";
            case KeyEvent.KEYCODE_DPAD_UP: return "up";
            case KeyEvent.KEYCODE_DPAD_DOWN: return "down";
            case KeyEvent.KEYCODE_DPAD_LEFT: return "left";
            case KeyEvent.KEYCODE_DPAD_RIGHT: return "right";
            default: return null;
        }
    }

    private boolean handleGamepadMotion(MotionEvent event) {
        if (!gameMode) {
            return false;
        }
        float lx = deadzone(event.getAxisValue(MotionEvent.AXIS_X));
        float ly = deadzone(event.getAxisValue(MotionEvent.AXIS_Y));
        float rx = deadzone(event.getAxisValue(MotionEvent.AXIS_Z));
        float ry = deadzone(event.getAxisValue(MotionEvent.AXIS_RZ));
        float hatX = event.getAxisValue(MotionEvent.AXIS_HAT_X);
        float hatY = event.getAxisValue(MotionEvent.AXIS_HAT_Y);
        float lt = Math.max(event.getAxisValue(MotionEvent.AXIS_LTRIGGER), event.getAxisValue(MotionEvent.AXIS_BRAKE));
        float rt = Math.max(event.getAxisValue(MotionEvent.AXIS_RTRIGGER), event.getAxisValue(MotionEvent.AXIS_GAS));
        gamepadAxes.put("lx", lx);
        gamepadAxes.put("ly", -ly);
        gamepadAxes.put("rx", rx);
        gamepadAxes.put("ry", -ry);
        gamepadAxes.put("lt", clamp01(lt));
        gamepadAxes.put("rt", clamp01(rt));
        if (hatX < -0.5f) gamepadButtons.add("left"); else gamepadButtons.remove("left");
        if (hatX > 0.5f) gamepadButtons.add("right"); else gamepadButtons.remove("right");
        if (hatY < -0.5f) gamepadButtons.add("up"); else gamepadButtons.remove("up");
        if (hatY > 0.5f) gamepadButtons.add("down"); else gamepadButtons.remove("down");
        sendGamepadState(false);
        return true;
    }

    private static float deadzone(float value) {
        if (Float.isNaN(value) || Math.abs(value) < 0.08f) {
            return 0f;
        }
        return Math.max(-1f, Math.min(1f, value));
    }

    private static float clamp01(float value) {
        return Math.max(0f, Math.min(1f, value));
    }

    private void sendGamepadState(boolean force) {
        long now = SystemClock.uptimeMillis();
        if (!force && now - lastGamepadSend < 12L) {
            return;
        }
        lastGamepadSend = now;
        try {
            JSONObject buttons = new JSONObject();
            for (String name : GAMEPAD_BUTTONS) {
                buttons.put(name, gamepadButtons.contains(name));
            }
            JSONObject axes = new JSONObject();
            for (String name : new String[]{"lx", "ly", "rx", "ry", "lt", "rt"}) {
                Float value = gamepadAxes.get(name);
                axes.put(name, value == null ? 0.0 : value.doubleValue());
            }
            session.sendGamepad(buttons, axes);
        } catch (Exception ignored) {
        }
    }

    private void toggleGameMode() {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法开启游戏模式");
            return;
        }
        gameMode = !gameMode;
        session.setGameMode(gameMode);
        if (gameMode) {
            showHint("正在开启游戏模式：低延迟 + 全画质 + 手柄输入");
        } else {
            gamepadButtons.clear();
            gamepadAxes.clear();
            showHint("游戏模式已关闭");
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (session.getState() != RemoteSession.State.CONNECTED) {
            if (!finishing) {
                finishing = true;
                finish();
            }
            return;
        }
        session.setListener(this);
        RemoteSession.HelloInfo info = session.getInfo();
        if (info != null) {
            applyInfo(info);
        }
        if (clipboardManager != null && !clipboardListenerRegistered) {
            clipboardManager.addPrimaryClipChangedListener(clipboardListener);
            clipboardListenerRegistered = true;
        }
        if (!clipboardInitialized) {
            clipboardInitialized = true;
            String remote = session.getLastClipboard();
            if (remote != null && !remote.isEmpty()) {
                applyRemoteClipboard(remote);
            }
        }
        remoteView.requestFocus();
        enterImmersiveMode();
        handler.removeCallbacks(pingRunnable);
        handler.postDelayed(pingRunnable, 1000);
    }

    @Override
    protected void onPause() {
        handler.removeCallbacks(pingRunnable);
        hideKeyboardInput();
        session.clearListener(this);
        handler.removeCallbacks(hideHintRunnable);
        if (clipboardManager != null && clipboardListenerRegistered) {
            clipboardManager.removePrimaryClipChangedListener(clipboardListener);
            clipboardListenerRegistered = false;
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        session.clearListener(this);
        handler.removeCallbacksAndMessages(null);
        if (toolsDialog != null && toolsDialog.isShowing()) {
            toolsDialog.dismiss();
        }
        if (textDialog != null && textDialog.isShowing()) {
            textDialog.dismiss();
        }
        if (pcKeyboardDialog != null && pcKeyboardDialog.isShowing()) {
            pcKeyboardDialog.dismiss();
        }
        hideKeyboardInput();
        handler.removeCallbacks(netHideRunnable);
        handler.removeCallbacks(pingRunnable);
        session.setVideoSurface(null);
        remoteView.release();
        if (isFinishing() && !finishing) {
            finishing = true;
            session.disconnect();
        }
        super.onDestroy();
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        applyOrientationLayout();
        if (tvHint != null) {
            tvHint.setMaxWidth((int) (getResources().getDisplayMetrics().widthPixels * 0.9f));
        }
        if (remoteView != null) {
            remoteView.requestLayout();
        }
        updateNetPanelMargins();
        enterImmersiveMode();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            enterImmersiveMode();
            if (!toolsDialogShowing && !textDialogShowing && !pcKeyboardShowing && !keyboardSink.hasFocus()) {
                remoteView.requestFocus();
            }
        }
    }

    @Override
    public void onBackPressed() {
        showToolsDialog();
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MENU) {
            showToolsDialog();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    private void updateVideoSurfaceRect(Rect rect) {
        if (videoSurfaceView == null || rect == null) {
            return;
        }
        ViewGroup.LayoutParams params = videoSurfaceView.getLayoutParams();
        if (!(params instanceof FrameLayout.LayoutParams)) {
            return;
        }
        FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) params;
        int width = Math.max(1, rect.width());
        int height = Math.max(1, rect.height());
        if (lp.width == width && lp.height == height && lp.leftMargin == rect.left && lp.topMargin == rect.top) {
            return;
        }
        lp.width = width;
        lp.height = height;
        lp.leftMargin = rect.left;
        lp.topMargin = rect.top;
        videoSurfaceView.setLayoutParams(lp);
    }

    private void buildNetworkPanel() {
        FrameLayout content = findViewById(android.R.id.content);
        netPanel = new LinearLayout(this);
        netPanel.setOrientation(LinearLayout.VERTICAL);
        netPanel.setBackgroundColor(android.graphics.Color.TRANSPARENT);
        netPanel.setPadding(0, 0, 0, 0);
        netText = new TextView(this);
        netText.setTextColor(android.graphics.Color.WHITE);
        netText.setTextSize(12);
        netText.setShadowLayer(3f, 0f, 1f, android.graphics.Color.BLACK);
        netText.setMaxWidth((int) (getResources().getDisplayMetrics().widthPixels * 0.86f));
        netPanel.addView(netText);
        netWarn = new TextView(this);
        netWarn.setTextColor(0xFFFFD60A);
        netWarn.setTextSize(12);
        netWarn.setTypeface(null, Typeface.BOLD);
        netWarn.setShadowLayer(3f, 0f, 1f, android.graphics.Color.BLACK);
        netWarn.setVisibility(View.GONE);
        LinearLayout.LayoutParams warnLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        warnLp.topMargin = dp(4);
        netPanel.addView(netWarn, warnLp);
        netLowerBtn = new Button(this);
        netLowerBtn.setText("降低画质");
        netLowerBtn.setAllCaps(false);
        netLowerBtn.setTextSize(12);
        netLowerBtn.setTextColor(0xFF7DD3FC);
        netLowerBtn.setBackgroundColor(android.graphics.Color.TRANSPARENT);
        netLowerBtn.setMinWidth(0);
        netLowerBtn.setMinHeight(0);
        netLowerBtn.setPadding(0, 0, 0, 0);
        netLowerBtn.setStateListAnimator(null);
        netLowerBtn.setVisibility(View.GONE);
        netLowerBtn.setOnClickListener(v -> lowerQualityFromPanel());
        LinearLayout.LayoutParams btnLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(30));
        btnLp.topMargin = dp(4);
        netPanel.addView(netLowerBtn, btnLp);
        netPanel.setVisibility(View.GONE);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        lp.topMargin = dp(8);
        content.addView(netPanel, lp);
        content.setOnApplyWindowInsetsListener((v, insets) -> {
            int top = 0;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                top = insets.getInsets(WindowInsets.Type.displayCutout() | WindowInsets.Type.statusBars()).top;
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                DisplayCutout cutout = insets.getDisplayCutout();
                if (cutout != null) {
                    top = cutout.getSafeInsetTop();
                }
                top = Math.max(top, insets.getSystemWindowInsetTop());
            } else {
                top = insets.getSystemWindowInsetTop();
            }
            netTopInset = top;
            updateNetPanelMargins();
            return insets;
        });
        content.requestApplyInsets();
    }

    private void updateNetPanelMargins() {
        if (netPanel == null) {
            return;
        }
        ViewGroup.LayoutParams raw = netPanel.getLayoutParams();
        if (raw instanceof FrameLayout.LayoutParams) {
            FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) raw;
            boolean portrait = getResources().getConfiguration().orientation == Configuration.ORIENTATION_PORTRAIT;
            int extra;
            if (topBar != null && topBar.getVisibility() == View.VISIBLE) {
                extra = portrait ? dp(108) : dp(56);
            } else {
                extra = dp(56);
            }
            lp.topMargin = netTopInset + extra;
            netPanel.setLayoutParams(lp);
        }
        if (netText != null) {
            netText.setMaxWidth((int) (getResources().getDisplayMetrics().widthPixels * 0.86f));
        }
    }

    private String qualityLabel(String quality) {
        if ("original".equals(quality)) return "原画";
        if ("ultra".equals(quality)) return "超清";
        if ("high".equals(quality)) return "清晰";
        if ("medium".equals(quality)) return "均衡";
        if ("low".equals(quality)) return "流畅";
        if ("custom".equals(quality)) return "自定义";
        return quality == null ? "" : quality;
    }

    private String netPanelText() {
        return String.format(Locale.US, "延迟 %.0f ms · %.0f FPS · %.0f KB/s · %.1f Mbps · 丢帧 %d · 画质 %s",
                netLatency, netFps, netKbps, netKbps * 8.0 / 1024.0, netDropped, qualityLabel(netQuality));
    }

    private void showNetPanel(long durationMs) {
        if (netPanel == null) {
            return;
        }
        updateNetPanelMargins();
        netText.setText(netPanelText());
        netPanel.setVisibility(View.VISIBLE);
        netPanel.bringToFront();
        handler.removeCallbacks(netHideRunnable);
        if (durationMs > 0) {
            handler.postDelayed(netHideRunnable, durationMs);
        }
    }

    private void updateNetStatus() {
        if (netPanel == null) {
            return;
        }
        boolean unstable = netLatency > 120f
                || (netTargetFps > 0 && netFps > 0 && netFps < netTargetFps * 0.55f)
                || netDropped >= 3;
        boolean wasUnstable = netUnstableCount > 0;
        if (unstable) {
            netUnstableCount++;
            netWarn.setText(netUnstableCount >= 3 ? "网络持续卡顿，建议降低画质" : "网络不稳定，建议降低画质");
            netWarn.setVisibility(View.VISIBLE);
            netLowerBtn.setVisibility(netUnstableCount >= 3 ? View.VISIBLE : View.GONE);
            if (!wasUnstable || netUnstableCount == 3) {
                showNetPanel(5000);
            }
        } else {
            netUnstableCount = 0;
            netWarn.setVisibility(View.GONE);
            netLowerBtn.setVisibility(View.GONE);
            if (netPanel.getVisibility() == View.VISIBLE) {
                showNetPanel(5000);
            }
        }
    }

    private void lowerQualityFromPanel() {
        String[] order = new String[]{"original", "ultra", "high", "medium", "low"};
        int index = 1;
        for (int i = 0; i < order.length; i++) {
            if (order[i].equals(netQuality)) {
                index = i;
                break;
            }
        }
        String target = order[Math.min(order.length - 1, index + 1)];
        netQuality = target;
        session.setVideoQuality(target);
        showHint("已降低画质：" + qualityLabel(target));
        showNetPanel(5000);
    }

    private void applyRotationMode() {
        if (rotationMode < 0 || rotationMode > 2) {
            rotationMode = 0;
        }
        if (rotationMode == 1) {
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
        } else if (rotationMode == 2) {
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
        } else {
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_USER);
        }
    }

    private String rotationModeLabel() {
        if (rotationMode == 1) {
            return "锁定横屏";
        }
        if (rotationMode == 2) {
            return "锁定竖屏";
        }
        return "跟随系统";
    }

    private void applyOrientationLayout() {
        if (topBar == null) {
            return;
        }
        boolean portrait = getResources().getConfiguration().orientation == Configuration.ORIENTATION_PORTRAIT;
        ViewGroup.LayoutParams raw = topBar.getLayoutParams();
        if (raw instanceof ViewGroup.MarginLayoutParams) {
            ViewGroup.MarginLayoutParams lp = (ViewGroup.MarginLayoutParams) raw;
            int desiredTop = portrait ? dp(50) : 0;
            if (lp.topMargin != desiredTop) {
                lp.topMargin = desiredTop;
                topBar.setLayoutParams(lp);
            }
        }
        topBar.setPadding(dp(portrait ? 8 : 104), dp(6), dp(8) + topBarInsetRight, dp(6));
    }

    private void enterImmersiveMode() {
        Window window = getWindow();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            WindowInsetsController controller = window.getInsetsController();
            if (controller != null) {
                controller.hide(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
                controller.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            }
        } else {
            window.getDecorView().setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                            | View.SYSTEM_UI_FLAG_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        }
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void applyInfo(RemoteSession.HelloInfo info) {
        mode = "control".equals(info.mode) ? "control" : "view";
        currentFps = Protocol.isValidFps(info.fps) ? info.fps : Protocol.DEFAULT_FPS;
        tvHostTitle.setText(info.hostName);
        remoteView.setControlMode("control".equals(mode));
        if ("h264".equals(info.codec) && info.frameW > 0 && info.frameH > 0) {
            remoteView.setVideoActive(info.frameW, info.frameH);
        } else if (!"h264".equals(info.codec)) {
            remoteView.setVideoActive(0, 0);
        }
        remoteView.setCursor(info.cursorX, info.cursorY);
        remoteView.setCursorState(info.cursorVisible, info.cursorRelative);
        gameMode = info.gameMode;
        gamepadAvailable = info.gamepadAvailable;
        netTargetFps = info.targetFps > 0 ? info.targetFps : info.fps;
        if (info.quality != null && !info.quality.isEmpty()) {
            netQuality = info.quality;
        }
        if (!netInitialShown) {
            netInitialShown = true;
            showNetPanel(5000);
        }
        updateModeBadge();
        if ("view".equals(mode)) {
            if ("control".equals(info.requestedMode) && info.modeReason != null && !info.modeReason.isEmpty()) {
                showHint("已降为仅观看：" + info.modeReason, 5000);
            } else {
                showHint("仅观看模式：不会向电脑发送任何操作", 5000);
            }
        }
    }

    private void updateModeBadge() {
        if ("control".equals(mode)) {
            tvModeBadge.setText("控制模式");
            tvModeBadge.setBackgroundResource(R.drawable.bg_badge_green);
            tvModeBadge.setTextColor(getColor(R.color.green_dark));
        } else {
            tvModeBadge.setText("仅观看模式");
            tvModeBadge.setBackgroundResource(R.drawable.bg_badge_blue);
            tvModeBadge.setTextColor(getColor(R.color.blue_dark));
        }
    }

    private void showHint(String text) {
        showHint(text, 4000);
    }

    private void showHint(String text, long durationMs) {
        if (tvHint == null) {
            return;
        }
        tvHint.setText(text);
        tvHint.setVisibility(View.VISIBLE);
        handler.removeCallbacks(hideHintRunnable);
        handler.postDelayed(hideHintRunnable, durationMs);
    }

    private void disconnectAndFinish() {
        if (finishing) {
            return;
        }
        finishing = true;
        session.clearListener(this);
        session.disconnect();
        finish();
    }

    private void showDisconnectedDialog(String message) {
        String text = message == null || message.isEmpty() ? "与电脑的连接已断开" : message;
        new AlertDialog.Builder(this)
                .setTitle("连接已断开")
                .setMessage(text)
                .setCancelable(false)
                .setPositiveButton("返回", (dialog, which) -> finish())
                .show();
    }

    // ------------------------------------------------------------ session events
    @Override
    public void onStateChanged(RemoteSession.State state, String message) {
        if (state == RemoteSession.State.DISCONNECTED || state == RemoteSession.State.ERROR) {
            if (!finishing) {
                finishing = true;
                showDisconnectedDialog(message);
            }
        }
    }

    @Override
    public void onAuthenticated(RemoteSession.HelloInfo info) {
        if (info != null) {
            applyInfo(info);
        }
    }

    @Override
    public void onFrame(Bitmap bitmap, int seq) {
        remoteView.setFrame(bitmap);
    }

    @Override
    public void onVideoSize(int width, int height) {
        remoteView.setVideoActive(width, height);
    }

    @Override
    public void onStats(float fps, float kbps) {
        tvViewerStats.setText(String.format(Locale.US, "%.0f FPS · %.0f KB/s", fps, kbps));
    }

    @Override
    public void onClipboard(String text) {
        applyRemoteClipboard(text);
    }

    private void applyRemoteClipboard(String text) {
        if (text == null || text.isEmpty() || text.equals(lastClipboard)) {
            return;
        }
        lastClipboard = text;
        try {
            ClipboardManager cm = clipboardManager != null
                    ? clipboardManager
                    : (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null) {
                cm.setPrimaryClip(ClipData.newPlainText("蓝桌", text));
                showHint("已同步电脑剪贴板，可在本机粘贴");
            }
        } catch (Exception e) {
            showHint("收到电脑剪贴板，但写入本机剪贴板失败");
        }
    }

    @Override
    public void onToast(String text) {
        if (text != null && !text.isEmpty()) {
            Toast.makeText(this, text, Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    public void onModeChanged(String newMode, String reason) {
        mode = "control".equals(newMode) ? "control" : "view";
        remoteView.setControlMode("control".equals(mode));
        updateModeBadge();
        if ("view".equals(mode)) {
            hideKeyboardInput();
            if (pcKeyboardDialog != null && pcKeyboardDialog.isShowing()) {
                pcKeyboardDialog.dismiss();
            }
            showHint("已切换为仅观看：" + (reason == null || reason.isEmpty() ? "被控端限制" : reason), 5000);
        } else {
            showHint("已切换为控制模式");
        }
    }

    @Override
    public void onFileStarted(String name, long size, int index, int total) {
        showHint(String.format(Locale.US, "正在发送 %d/%d：%s", index, total, name), 60000);
    }

    @Override
    public void onFileProgress(String name, long sent, long total, int index, int totalFiles) {
        int percent = total > 0 ? (int) Math.min(100, sent * 100 / total) : 0;
        showHint(String.format(Locale.US, "正在发送 %d/%d：%s · %d%%", index, totalFiles, name, percent), 60000);
    }

    @Override
    public void onFileDone(String name, int index, int total) {
        showHint(String.format(Locale.US, "已发送 %d/%d：%s", index, total, name), 3000);
    }

    @Override
    public void onFileError(String name, String message) {
        String text = name == null || name.isEmpty() ? "文件发送失败" : "文件发送失败：" + name;
        if (message != null && !message.isEmpty()) {
            text += " · " + message;
        }
        showHint(text, 5000);
    }

    @Override
    public void onCursorState(boolean visible, boolean relative) {
        remoteView.setCursorState(visible, relative);
    }

    @Override
    public void onGameModeChanged(boolean enabled, boolean gamepadAvailable) {
        gameMode = enabled;
        this.gamepadAvailable = gamepadAvailable;
        if (!enabled) {
            gamepadButtons.clear();
            gamepadAxes.clear();
        }
        showHint(enabled ? "游戏模式已开启：低延迟 + 全画质 + 手柄输入" : "游戏模式已关闭");
    }

    @Override
    public void onNetworkStats(float fps, float kbps, int dropped, int targetFps, String quality) {
        netFps = fps;
        netKbps = kbps;
        netDropped = dropped;
        netTargetFps = targetFps;
        if (quality != null && !quality.isEmpty()) {
            netQuality = quality;
        }
        updateNetStatus();
    }

    @Override
    public void onLatency(float latencyMs) {
        netLatency = latencyMs;
        updateNetStatus();
    }

    @Override
    public void onFileBatchDone(int count, long totalSize) {
        if (count > 0) {
            showHint(String.format(Locale.US, "已发送 %d 个文件到电脑（%s）", count, formatSize(totalSize)), 4000);
        }
    }

    private static String formatSize(long size) {
        double value = Math.max(0, size);
        String[] units = new String[]{"B", "KB", "MB", "GB"};
        int unit = 0;
        while (value >= 1024.0 && unit < units.length - 1) {
            value /= 1024.0;
            unit++;
        }
        if (unit == 0) {
            return String.format(Locale.US, "%d B", (long) value);
        }
        return String.format(Locale.US, "%.1f %s", value, units[unit]);
    }

    private void pickFilesToSend() {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法发送文件");
            return;
        }
        if (filePickerOpen) {
            return;
        }
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");
        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        try {
            startActivityForResult(intent, REQUEST_PICK_FILES);
            filePickerOpen = true;
        } catch (Exception e) {
            showHint("无法打开文件选择器");
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQUEST_PICK_FILES) {
            return;
        }
        filePickerOpen = false;
        if (resultCode != RESULT_OK || data == null) {
            return;
        }
        List<Uri> uris = new ArrayList<>();
        ClipData clip = data.getClipData();
        if (clip != null) {
            for (int i = 0; i < clip.getItemCount(); i++) {
                Uri uri = clip.getItemAt(i).getUri();
                if (uri != null) {
                    uris.add(uri);
                }
            }
        } else if (data.getData() != null) {
            uris.add(data.getData());
        }
        if (uris.isEmpty()) {
            return;
        }
        session.sendFiles(uris, getContentResolver());
    }

    // ---------------------------------------------------------------- dialogs
    private Button makeDialogButton(String text, int backgroundRes, int textColorRes) {
        Button button = new Button(this);
        button.setText(text);
        button.setAllCaps(false);
        button.setTextSize(14);
        button.setTypeface(null, Typeface.BOLD);
        button.setTextColor(getColor(textColorRes));
        button.setBackgroundResource(backgroundRes);
        button.setMinWidth(0);
        button.setMinHeight(0);
        button.setPadding(dp(18), 0, dp(18), 0);
        button.setStateListAnimator(null);
        button.setFocusable(true);
        button.setClickable(true);
        return button;
    }

    private Button makeToolButton(String text, boolean enabled) {
        Button button = new Button(this);
        button.setText(text);
        button.setAllCaps(false);
        button.setTextSize(15);
        button.setTextColor(getColor(R.color.btn_tool_text));
        button.setBackgroundResource(R.drawable.bg_tool_button);
        button.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
        button.setPadding(dp(14), 0, dp(14), 0);
        button.setMinWidth(0);
        button.setMinHeight(0);
        button.setStateListAnimator(null);
        button.setEnabled(enabled);
        button.setAlpha(enabled ? 1f : 0.45f);
        button.setFocusable(enabled);
        button.setFocusableInTouchMode(false);
        button.setClickable(true);
        return button;
    }

    private String readClipboardText() {
        try {
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm == null || !cm.hasPrimaryClip()) {
                return "";
            }
            ClipData clip = cm.getPrimaryClip();
            if (clip == null || clip.getItemCount() == 0) {
                return "";
            }
            CharSequence text = clip.getItemAt(0).coerceToText(this);
            return text == null ? "" : text.toString();
        } catch (Exception e) {
            return "";
        }
    }

    private void collapseTopBar() {
        topBar.setVisibility(View.GONE);
        btnExpandBar.setVisibility(View.VISIBLE);
        btnExpandBar.bringToFront();
        btnDisconnect.bringToFront();
        updateNetPanelMargins();
        if (netPanel != null && netPanel.getVisibility() == View.VISIBLE) {
            netPanel.bringToFront();
        }
        enterImmersiveMode();
    }

    private void expandTopBar() {
        topBar.setVisibility(View.VISIBLE);
        btnExpandBar.setVisibility(View.GONE);
        topBar.bringToFront();
        btnDisconnect.bringToFront();
        updateNetPanelMargins();
        if (netPanel != null && netPanel.getVisibility() == View.VISIBLE) {
            netPanel.bringToFront();
        }
        enterImmersiveMode();
    }

    private void setupKeyboardBar() {
        btnKbPhone.setOnClickListener(v -> showKeyboardInput());
        btnKbPc.setOnClickListener(v -> showPcKeyboardDialog());
        btnKbClose.setOnClickListener(v -> hideKeyboardInput());
        addShortcutButton("退出键", () -> sendShortcutKey("esc"));
        addShortcutButton("制表键", () -> sendShortcutKey("tab"));
        addShortcutButton("复制", () -> sendShortcutCombo("ctrl", "c"));
        addShortcutButton("粘贴", () -> sendShortcutCombo("ctrl", "v"));
        addShortcutButton("撤销", () -> sendShortcutCombo("ctrl", "z"));
        addShortcutButton("←", () -> sendShortcutKey("left"));
        addShortcutButton("↑", () -> sendShortcutKey("up"));
        addShortcutButton("↓", () -> sendShortcutKey("down"));
        addShortcutButton("→", () -> sendShortcutKey("right"));
        addShortcutButton("开始键", () -> sendShortcutKey("win"));
        addShortcutButton("切换窗口", () -> sendShortcutCombo("alt", "tab"));
        View content = findViewById(android.R.id.content);
        content.getViewTreeObserver().addOnGlobalLayoutListener(() -> {
            if (!phoneKeyboardActive || pcKeyboardShowing) {
                return;
            }
            if (SystemClock.uptimeMillis() - phoneKeyboardRequestTime < 600) {
                return;
            }
            Rect visible = new Rect();
            content.getWindowVisibleDisplayFrame(visible);
            int keyboardHeight = content.getRootView().getHeight() - visible.bottom;
            if (keyboardHeight <= dp(120) && keyboardBar.getVisibility() == View.VISIBLE) {
                phoneKeyboardActive = false;
                keyboardBar.setVisibility(View.GONE);
            }
        });
    }

    private void addShortcutButton(String label, Runnable action) {
        Button button = makePcKeyButton(label, false);
        button.setTextSize(11);
        button.setPadding(dp(10), 0, dp(10), 0);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(34));
        lp.setMargins(dp(2), 0, dp(2), 0);
        button.setOnClickListener(v -> action.run());
        keyboardShortcutRow.addView(button, lp);
    }

    private void sendShortcutKey(String key) {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法操作电脑");
            return;
        }
        session.sendKeyTap(key);
    }

    private void sendShortcutCombo(String... keys) {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法操作电脑");
            return;
        }
        session.sendCombo(keys);
    }

    private void updateKeyboardModeButtons(boolean phoneMode) {
        btnKbPhone.setBackgroundResource(phoneMode ? R.drawable.bg_button_primary : R.drawable.bg_button_secondary);
        btnKbPhone.setTextColor(getColor(phoneMode ? R.color.btn_primary_text : R.color.btn_secondary_text));
        btnKbPc.setBackgroundResource(phoneMode ? R.drawable.bg_button_secondary : R.drawable.bg_button_primary);
        btnKbPc.setTextColor(getColor(phoneMode ? R.color.btn_secondary_text : R.color.btn_primary_text));
    }

    private void setupKeyboardSink() {
        if (keyboardSink == null) {
            return;
        }
        resetKeyboardSink();
        keyboardSink.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {
            }

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) {
            }

            @Override
            public void afterTextChanged(Editable s) {
                if (resettingKeyboardSink) {
                    return;
                }
                if (hasComposingText(s)) {
                    return;
                }
                String text = s.toString();
                if (text.isEmpty()) {
                    resetKeyboardSink();
                    sendBackspaceKey();
                    return;
                }
                if (text.startsWith(KEYBOARD_SENTINEL)) {
                    String added = text.substring(KEYBOARD_SENTINEL.length());
                    if (!added.isEmpty()) {
                        resetKeyboardSink();
                        sendKeyboardText(added);
                    }
                } else {
                    resetKeyboardSink();
                    sendKeyboardText(text);
                }
            }
        });
        keyboardSink.setOnEditorActionListener((v, actionId, event) -> {
            boolean enter = event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER && event.getAction() == KeyEvent.ACTION_DOWN;
            if (actionId == EditorInfo.IME_ACTION_DONE || actionId == EditorInfo.IME_ACTION_SEND
                    || actionId == EditorInfo.IME_ACTION_GO || actionId == EditorInfo.IME_ACTION_NEXT || enter) {
                sendEnterKey();
                return true;
            }
            return false;
        });
        keyboardSink.setOnKeyListener((v, keyCode, event) -> {
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                if (keyCode == KeyEvent.KEYCODE_DEL) {
                    sendBackspaceKey();
                    return true;
                }
                if (keyCode == KeyEvent.KEYCODE_ENTER || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER) {
                    sendEnterKey();
                    return true;
                }
            }
            return false;
        });
    }

    private boolean hasComposingText(Editable s) {
        return BaseInputConnection.getComposingSpanStart(s) >= 0
                || s.getSpans(0, s.length(), UnderlineSpan.class).length > 0;
    }

    private void resetKeyboardSink() {
        if (keyboardSink == null) {
            return;
        }
        resettingKeyboardSink = true;
        keyboardSink.setText(KEYBOARD_SENTINEL);
        keyboardSink.setSelection(keyboardSink.getText().length());
        resettingKeyboardSink = false;
    }

    private void sendKeyboardText(String text) {
        if (text == null || text.isEmpty()) {
            return;
        }
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法发送文字");
            return;
        }
        session.sendText(text);
    }

    private void sendBackspaceKey() {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法操作电脑");
            return;
        }
        session.sendKeyTap("backspace");
    }

    private void sendEnterKey() {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法操作电脑");
            return;
        }
        session.sendKeyTap("enter");
    }

    private void showKeyboardInput() {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法发送文字");
            return;
        }
        if (!hasTouchscreen) {
            showPcKeyboardDialog();
            return;
        }
        keyboardBar.setVisibility(View.VISIBLE);
        updateKeyboardModeButtons(true);
        phoneKeyboardActive = true;
        phoneKeyboardRequestTime = SystemClock.uptimeMillis();
        resetKeyboardSink();
        keyboardSink.requestFocus();
        keyboardSink.postDelayed(() -> {
            if (keyboardSink == null) {
                return;
            }
            keyboardSink.requestFocus();
            InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
            if (imm != null) {
                imm.showSoftInput(keyboardSink, InputMethodManager.SHOW_FORCED);
            }
        }, 80);
        showHint("直接输入即可发送到电脑，点画面可收起键盘", 2500);
    }

    private void hideKeyboardInput() {
        phoneKeyboardActive = false;
        if (keyboardBar != null) {
            keyboardBar.setVisibility(View.GONE);
        }
        if (keyboardSink == null) {
            return;
        }
        InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
        if (imm != null) {
            imm.hideSoftInputFromWindow(keyboardSink.getWindowToken(), 0);
        }
        if (keyboardSink.hasFocus()) {
            keyboardSink.clearFocus();
        }
        if (!toolsDialogShowing && !textDialogShowing && !pcKeyboardShowing && remoteView != null) {
            remoteView.requestFocus();
        }
    }

    private void showRotationDialog() {
        final String[] items = new String[]{"跟随系统旋转", "锁定横屏", "锁定竖屏"};
        new AlertDialog.Builder(this)
                .setTitle("屏幕旋转（当前：" + rotationModeLabel() + "）")
                .setSingleChoiceItems(items, rotationMode, (dialog, which) -> {
                    rotationMode = which;
                    getSharedPreferences("landesk", MODE_PRIVATE).edit().putInt("viewer_rotation_mode", rotationMode).apply();
                    applyRotationMode();
                    showHint("屏幕旋转：" + rotationModeLabel());
                    dialog.dismiss();
                })
                .setNegativeButton("取消", null)
                .show();
    }

    private void showFpsDialog() {
        final int[] options = Protocol.FPS_OPTIONS;
        final String[] labels = new String[options.length];
        int checked = 0;
        for (int i = 0; i < options.length; i++) {
            labels[i] = options[i] + " FPS";
            if (options[i] == currentFps) {
                checked = i;
            }
        }
        new AlertDialog.Builder(this)
                .setTitle("刷新率（由控制端选择）")
                .setSingleChoiceItems(labels, checked, (dialog, which) -> {
                    int fps = options[which];
                    if (session.setFps(fps)) {
                        currentFps = fps;
                        SharedPreferences prefs = getSharedPreferences("landesk", MODE_PRIVATE);
                        prefs.edit().putInt("last_fps", fps).apply();
                        showHint("已请求 " + fps + " FPS");
                    } else {
                        showHint("无法设置刷新率");
                    }
                    dialog.dismiss();
                })
                .setNegativeButton("取消", null)
                .show();
    }

    private Button makePcTopButton(String text) {
        Button button = new Button(this);
        button.setText(text);
        button.setAllCaps(false);
        button.setTextSize(12);
        button.setTextColor(getColor(R.color.btn_secondary_text));
        button.setBackgroundResource(R.drawable.bg_button_secondary);
        button.setMinWidth(0);
        button.setMinHeight(0);
        button.setPadding(dp(12), 0, dp(12), 0);
        button.setStateListAnimator(null);
        button.setFocusable(true);
        button.setClickable(true);
        return button;
    }

    private Button makePcKeyButton(String label, boolean modifier) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextSize(modifier ? 13 : 11);
        button.setTextColor(getColor(R.color.btn_tool_text));
        button.setBackgroundResource(R.drawable.bg_tool_button);
        button.setGravity(Gravity.CENTER);
        button.setPadding(0, 0, 0, 0);
        button.setMinWidth(0);
        button.setMinHeight(0);
        button.setStateListAnimator(null);
        button.setFocusable(true);
        button.setClickable(true);
        return button;
    }

    private static String modifierLabel(String key) {
        if ("ctrl".equals(key)) {
            return "控制键";
        }
        if ("alt".equals(key)) {
            return "切换键";
        }
        if ("shift".equals(key)) {
            return "上档键";
        }
        if ("win".equals(key)) {
            return "开始键";
        }
        return key;
    }

    private static String joinWithPlus(List<String> parts) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < parts.size(); i++) {
            if (i > 0) {
                sb.append(" + ");
            }
            sb.append(parts.get(i));
        }
        return sb.toString();
    }

    private String modifierLabels(Set<String> activeModifiers) {
        List<String> parts = new ArrayList<>();
        for (String mod : new String[]{"ctrl", "alt", "shift", "win"}) {
            if (activeModifiers.contains(mod)) {
                parts.add(modifierLabel(mod));
            }
        }
        return joinWithPlus(parts);
    }

    private void updateModifierButtons(Map<String, Button> modifierButtons, Set<String> activeModifiers) {
        for (Map.Entry<String, Button> entry : modifierButtons.entrySet()) {
            boolean active = activeModifiers.contains(entry.getKey());
            Button button = entry.getValue();
            button.setBackgroundResource(active ? R.drawable.bg_button_primary : R.drawable.bg_tool_button);
            button.setTextColor(getColor(active ? R.color.btn_primary_text : R.color.btn_tool_text));
        }
    }

    private void addPcKeyRow(LinearLayout parent, String[] labels, String[] keys, boolean modifierRow,
                             final Set<String> activeModifiers, final Map<String, Button> modifierButtons,
                             final TextView status) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rowLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(42));
        rowLp.topMargin = dp(5);
        parent.addView(row, rowLp);
        for (int i = 0; i < labels.length; i++) {
            final String label = labels[i];
            final String key = keys[i];
            final Button button = makePcKeyButton(label, modifierRow);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f);
            lp.setMargins(dp(2), 0, dp(2), 0);
            row.addView(button, lp);
            if (modifierRow) {
                modifierButtons.put(key, button);
                button.setOnClickListener(v -> {
                    if (activeModifiers.contains(key)) {
                        activeModifiers.remove(key);
                    } else {
                        activeModifiers.add(key);
                    }
                    updateModifierButtons(modifierButtons, activeModifiers);
                    status.setText(activeModifiers.isEmpty() ? "未选择修饰键" : "修饰键：" + modifierLabels(activeModifiers));
                });
            } else {
                button.setOnClickListener(v -> {
                    if (!"control".equals(mode)) {
                        showHint("当前为仅观看模式，无法操作电脑");
                        return;
                    }
                    List<String> combo = new ArrayList<>();
                    List<String> display = new ArrayList<>();
                    for (String mod : new String[]{"ctrl", "alt", "shift", "win"}) {
                        if (activeModifiers.contains(mod)) {
                            combo.add(mod);
                            display.add(modifierLabel(mod));
                        }
                    }
                    if (combo.isEmpty()) {
                        session.sendKeyTap(key);
                        status.setText("已发送：" + label);
                    } else {
                        combo.add(key);
                        session.sendCombo(combo.toArray(new String[0]));
                        status.setText("已发送：" + joinWithPlus(display) + " + " + label);
                    }
                    activeModifiers.clear();
                    updateModifierButtons(modifierButtons, activeModifiers);
                });
            }
        }
    }

    private void showPcKeyboardDialog() {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法操作电脑");
            return;
        }
        if (pcKeyboardShowing) {
            return;
        }
        hideKeyboardInput();
        final Dialog dialog = new Dialog(this);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundResource(R.drawable.bg_bottom_panel);
        scroll.setFillViewport(true);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(16);
        root.setPadding(pad, pad, pad, pad);
        scroll.addView(root, new ScrollView.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        LinearLayout topRow = new LinearLayout(this);
        topRow.setOrientation(LinearLayout.HORIZONTAL);
        topRow.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = new TextView(this);
        title.setText("电脑键盘");
        title.setTextColor(getColor(R.color.text));
        title.setTextSize(18);
        title.setTypeface(null, Typeface.BOLD);
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        topRow.addView(title, titleLp);
        if (hasTouchscreen) {
            Button phoneBtn = makePcTopButton("手机键盘");
            phoneBtn.setOnClickListener(v -> {
                dialog.dismiss();
                showKeyboardInput();
            });
            LinearLayout.LayoutParams phoneLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(34));
            phoneLp.leftMargin = dp(6);
            topRow.addView(phoneBtn, phoneLp);
        }
        Button closeBtn = makePcTopButton("收起");
        closeBtn.setOnClickListener(v -> dialog.dismiss());
        LinearLayout.LayoutParams closeLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(34));
        closeLp.leftMargin = dp(6);
        topRow.addView(closeBtn, closeLp);
        root.addView(topRow);

        TextView subtitle = new TextView(this);
        subtitle.setText("点击按键发送到电脑；先点控制键 / 切换键 / 上档键 / 开始键再点按键可发送组合键。");
        subtitle.setTextColor(getColor(R.color.muted));
        subtitle.setTextSize(12);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        subLp.topMargin = dp(3);
        root.addView(subtitle, subLp);

        final TextView status = new TextView(this);
        status.setText("未选择修饰键");
        status.setTextColor(getColor(R.color.accent));
        status.setTextSize(12);
        LinearLayout.LayoutParams statusLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        statusLp.topMargin = dp(6);
        statusLp.bottomMargin = dp(2);
        root.addView(status, statusLp);

        final Set<String> activeModifiers = new LinkedHashSet<>();
        final Map<String, Button> modifierButtons = new HashMap<>();
        addPcKeyRow(root, new String[]{"控制键", "切换键", "上档键", "开始键"}, new String[]{"ctrl", "alt", "shift", "win"}, true, activeModifiers, modifierButtons, status);
        addPcKeyRow(root, new String[]{"Esc", "F1", "F2", "F3", "F4", "F5", "F6"}, new String[]{"esc", "f1", "f2", "f3", "f4", "f5", "f6"}, false, activeModifiers, modifierButtons, status);
        addPcKeyRow(root, new String[]{"F7", "F8", "F9", "F10", "F11", "F12", "PrtSc"}, new String[]{"f7", "f8", "f9", "f10", "f11", "f12", "printscreen"}, false, activeModifiers, modifierButtons, status);
        addPcKeyRow(root, new String[]{"1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "="}, new String[]{"1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "minus", "equals"}, false, activeModifiers, modifierButtons, status);
        addPcKeyRow(root, new String[]{"Tab", "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "[", "]"}, new String[]{"tab", "q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "bracketleft", "bracketright"}, false, activeModifiers, modifierButtons, status);
        addPcKeyRow(root, new String[]{"Caps", "A", "S", "D", "F", "G", "H", "J", "K", "L", ";", "'", "Enter"}, new String[]{"caps", "a", "s", "d", "f", "g", "h", "j", "k", "l", "semicolon", "quote", "enter"}, false, activeModifiers, modifierButtons, status);
        addPcKeyRow(root, new String[]{"Z", "X", "C", "V", "B", "N", "M", ",", ".", "/", "\\", "⌫"}, new String[]{"z", "x", "c", "v", "b", "n", "m", "comma", "period", "slash", "backslash", "backspace"}, false, activeModifiers, modifierButtons, status);
        addPcKeyRow(root, new String[]{"Space", "Del", "Ins", "Home", "End", "PgUp", "PgDn", "Pause"}, new String[]{"space", "delete", "insert", "home", "end", "pageup", "pagedown", "pause"}, false, activeModifiers, modifierButtons, status);
        addPcKeyRow(root, new String[]{"←", "↑", "↓", "→"}, new String[]{"left", "up", "down", "right"}, false, activeModifiers, modifierButtons, status);

        dialog.setContentView(scroll);
        dialog.setOnDismissListener(d -> {
            pcKeyboardShowing = false;
            pcKeyboardDialog = null;
            if (!toolsDialogShowing && !textDialogShowing && !keyboardSink.hasFocus()) {
                remoteView.requestFocus();
            }
        });
        pcKeyboardShowing = true;
        pcKeyboardDialog = dialog;
        dialog.show();
        Window window = dialog.getWindow();
        if (window != null) {
            window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            window.setGravity(Gravity.BOTTOM);
            window.setDimAmount(0.15f);
            int width = WindowManager.LayoutParams.MATCH_PARENT;
            int height = (int) (getResources().getDisplayMetrics().heightPixels * 0.55f);
            window.setLayout(width, height);
        }
        for (int i = 0; i < root.getChildCount(); i++) {
            View child = root.getChildAt(i);
            if (child instanceof ViewGroup && ((ViewGroup) child).getChildCount() > 0) {
                View first = ((ViewGroup) child).getChildAt(0);
                if (first instanceof Button && first.isEnabled()) {
                    first.requestFocus();
                    break;
                }
            }
        }
    }

    private void showTextDialog() {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法发送文字");
            return;
        }
        if (textDialogShowing) {
            return;
        }
        final Dialog dialog = new Dialog(this);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundResource(R.drawable.bg_dialog);
        int pad = dp(20);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("发送文字到电脑");
        title.setTextColor(getColor(R.color.text));
        title.setTextSize(18);
        title.setTypeface(null, Typeface.BOLD);
        root.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("支持中文、英文和换行，将直接输入到电脑当前焦点窗口。");
        subtitle.setTextColor(getColor(R.color.muted));
        subtitle.setTextSize(12);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        subLp.topMargin = dp(4);
        root.addView(subtitle, subLp);

        final EditText edit = new EditText(this);
        edit.setBackgroundResource(R.drawable.bg_input);
        edit.setTextColor(getColor(R.color.text));
        edit.setHintTextColor(0xFF64748B);
        edit.setHint("输入要发送的文字");
        edit.setTextSize(15);
        edit.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        edit.setMinLines(2);
        edit.setMaxLines(5);
        edit.setGravity(Gravity.TOP | Gravity.START);
        edit.setPadding(dp(12), dp(12), dp(12), dp(12));
        LinearLayout.LayoutParams editLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        editLp.topMargin = dp(12);
        root.addView(edit, editLp);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.END);
        LinearLayout.LayoutParams rowLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        rowLp.topMargin = dp(14);
        root.addView(row, rowLp);

        Button cancel = makeDialogButton("取消", R.drawable.bg_button_secondary, R.color.btn_secondary_text);
        Button send = makeDialogButton("发送", R.drawable.bg_button_primary, R.color.btn_primary_text);
        LinearLayout.LayoutParams btnLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(44));
        btnLp.leftMargin = dp(10);
        row.addView(cancel, btnLp);
        row.addView(send, btnLp);

        cancel.setOnClickListener(v -> dialog.dismiss());
        send.setOnClickListener(v -> {
            String text = edit.getText().toString();
            if (!text.isEmpty()) {
                session.sendText(text);
                showHint("已发送文字到电脑");
            }
            dialog.dismiss();
        });

        dialog.setContentView(root);
        dialog.setOnDismissListener(d -> {
            textDialogShowing = false;
            textDialog = null;
            remoteView.requestFocus();
        });
        textDialogShowing = true;
        textDialog = dialog;
        dialog.show();
        Window window = dialog.getWindow();
        if (window != null) {
            window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
            int width = Math.min((int) (getResources().getDisplayMetrics().widthPixels * 0.92f), dp(560));
            window.setLayout(width, ViewGroup.LayoutParams.WRAP_CONTENT);
        }
        edit.requestFocus();
        edit.postDelayed(() -> {
            InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
            if (imm != null) {
                imm.showSoftInput(edit, InputMethodManager.SHOW_IMPLICIT);
            }
        }, 150);
    }

    private void showZoomDialog() {
        final String[] items = new String[]{"放大 (+25%)", "缩小 (-25%)", "还原 100%"};
        new AlertDialog.Builder(this)
                .setTitle(String.format(Locale.US, "画面缩放 · 当前 %d%%", Math.round(remoteView.getZoom() * 100)))
                .setItems(items, (dialog, which) -> {
                    if (which == 0) {
                        remoteView.zoomIn();
                    } else if (which == 1) {
                        remoteView.zoomOut();
                    } else {
                        remoteView.resetZoom();
                    }
                    showHint(String.format(Locale.US, "画面缩放 %d%%", Math.round(remoteView.getZoom() * 100)));
                })
                .show();
    }

    private void addToolSection(LinearLayout parent, String text) {
        TextView section = new TextView(this);
        section.setText(text);
        section.setTextColor(getColor(R.color.accent));
        section.setTextSize(12);
        section.setTypeface(null, Typeface.BOLD);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);
        parent.addView(section, lp);
    }

    private void showToolsDialog() {
        if (toolsDialogShowing) {
            return;
        }
        final Dialog dialog = new Dialog(this);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundResource(R.drawable.bg_bottom_panel);
        scroll.setFillViewport(false);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(18);
        root.setPadding(pad, pad, pad, pad);
        scroll.addView(root, new ScrollView.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView title = new TextView(this);
        title.setText("远程工具");
        title.setTextColor(getColor(R.color.text));
        title.setTextSize(18);
        title.setTypeface(null, Typeface.BOLD);
        root.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("选择要执行的操作");
        subtitle.setTextColor(getColor(R.color.muted));
        subtitle.setTextSize(12);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        subLp.topMargin = dp(2);
        subLp.bottomMargin = dp(4);
        root.addView(subtitle, subLp);

        final boolean canControl = "control".equals(mode);

        addToolSection(root, "键盘与快捷键");
        addToolButton(root, "键盘", canControl, this::showKeyboardInput);
        addToolButton(root, "刷新率（当前 " + currentFps + " FPS）", true, this::showFpsDialog);
        addToolButton(root, "复制", canControl, () -> session.sendCombo("ctrl", "c"));
        addToolButton(root, "粘贴", canControl, () -> session.sendCombo("ctrl", "v"));
        addToolButton(root, "剪切", canControl, () -> session.sendCombo("ctrl", "x"));
        addToolButton(root, "撤销", canControl, () -> session.sendCombo("ctrl", "z"));
        addToolButton(root, "全选", canControl, () -> session.sendCombo("ctrl", "a"));
        addToolButton(root, "保存", canControl, () -> session.sendCombo("ctrl", "s"));
        addToolButton(root, "显示桌面", canControl, () -> session.sendCombo("win", "d"));
        addToolButton(root, "文件资源管理器", canControl, () -> session.sendCombo("win", "e"));
        addToolButton(root, "运行", canControl, () -> session.sendCombo("win", "r"));
        addToolButton(root, "锁定电脑", canControl, () -> session.sendCombo("win", "l"));
        addToolButton(root, "切换输入法", canControl, () -> session.sendCombo("win", "space"));
        addToolButton(root, "关闭窗口", canControl, () -> session.sendCombo("alt", "f4"));
        addToolButton(root, "截图", canControl, () -> session.sendKeyTap("printscreen"));
        addToolButton(root, "任务管理器", canControl, () -> session.sendCombo("ctrl", "shift", "esc"));
        addToolButton(root, "切换窗口", canControl, () -> session.sendCombo("alt", "tab"));
        addToolButton(root, "发送开始键", canControl, () -> {
            session.sendKeyTap("win");
            showHint("已发送开始键");
        });
        addToolButton(root, "退出键", canControl, () -> session.sendKeyTap("esc"));
        addToolButton(root, "制表键", canControl, () -> session.sendKeyTap("tab"));
        addToolButton(root, "回车", canControl, () -> session.sendKeyTap("enter"));
        addToolButton(root, "退格", canControl, () -> session.sendKeyTap("backspace"));

        addToolSection(root, "鼠标与画面");
        addToolButton(root, "右键单击", canControl, () -> session.sendMouseButton("click", "right", remoteView.getCursorX(), remoteView.getCursorY()));
        addToolButton(root, "画面缩放", true, this::showZoomDialog);

        addToolSection(root, "屏幕与旋转");
        addToolButton(root, "屏幕旋转（当前：" + rotationModeLabel() + "）", true, this::showRotationDialog);

        addToolSection(root, "游戏与手柄");
        addToolButton(root, "游戏模式：" + (gameMode ? "开" : "关"), true, this::toggleGameMode);

        addToolSection(root, "文件与连接");
        addToolButton(root, "发送文件到电脑", canControl, this::pickFilesToSend);
        addToolButton(root, "手动发送本机剪贴板", canControl, () -> {
            String text = readClipboardText();
            if (text.isEmpty()) {
                showHint("本机剪贴板为空");
            } else {
                session.sendClipboard(text);
                showHint("已发送剪贴板到电脑");
            }
        });
        addToolButton(root, "断开连接", true, this::disconnectAndFinish);

        dialog.setContentView(scroll);
        dialog.setOnDismissListener(d -> {
            toolsDialogShowing = false;
            toolsDialog = null;
            if (!keyboardSink.hasFocus() && !pcKeyboardShowing && !textDialogShowing) {
                remoteView.requestFocus();
            }
        });
        toolsDialogShowing = true;
        toolsDialog = dialog;
        dialog.show();
        Window window = dialog.getWindow();
        if (window != null) {
            window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            window.setGravity(Gravity.BOTTOM);
            int width = getResources().getDisplayMetrics().widthPixels;
            int height = (int) (getResources().getDisplayMetrics().heightPixels * 0.62f);
            window.setLayout(width, height);
        }
        for (int i = 0; i < root.getChildCount(); i++) {
            View child = root.getChildAt(i);
            if (child instanceof Button && child.isEnabled()) {
                child.requestFocus();
                break;
            }
        }
    }

    private Button addToolButton(LinearLayout parent, String text, boolean enabled, Runnable action) {
        Button button = makeToolButton(text, enabled);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(48));
        lp.topMargin = dp(8);
        button.setOnClickListener(v -> {
            Dialog d = toolsDialog;
            if (d != null) {
                d.dismiss();
            }
            action.run();
        });
        parent.addView(button, lp);
        return button;
    }
}
