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
import android.content.pm.PackageInfo;
import android.content.res.ColorStateList;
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
import android.text.TextUtils;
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
import android.widget.CompoundButton;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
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
    private LinearLayout mouseButtonsBar;
    private boolean pointerMode = true;
    private boolean mouseButtonsVisible = false;
    private boolean clipboardSyncEnabled = true;
    private String currentQuality = "high";
    private String currentResolution = "native";
    private String currentCodec = "h264";
    private String currentColorMode = "420";
    private int currentMonitor = 0;
    private int monitorCount = 1;
    private LinearLayout controlSheetContent;
    private LinearLayout controlHeader;
    private String controlPage = "root";
    private boolean hardwareEncoding = true;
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
    private boolean pendingOpenFiles = false;
    private int rotationMode = 0;
    private int topBarInsetRight = 0;
    private LinearLayout bottomBar;
    private Button btnBottomCollapse;
    private Button btnBottomExpand;
    private int bottomHandleDownX;
    private int bottomHandleDownY;
    private int bottomHandleStartLeft;
    private int bottomHandleStartTop;
    private boolean bottomHandleMoved;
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

        pendingOpenFiles = getIntent().getBooleanExtra("open_files", false);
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
        bottomBar = findViewById(R.id.bottomBar);
        btnBottomCollapse = findViewById(R.id.btnBottomCollapse);
        btnBottomExpand = findViewById(R.id.btnBottomExpand);
        keyboardBar = findViewById(R.id.keyboardBar);
        btnKbPhone = findViewById(R.id.btnKbPhone);
        btnKbPc = findViewById(R.id.btnKbPc);
        btnKbClose = findViewById(R.id.btnKbClose);
        keyboardShortcutRow = findViewById(R.id.keyboardShortcutRow);
        keyboardSink = findViewById(R.id.keyboardSink);
        mouseButtonsBar = findViewById(R.id.mouseButtonsBar);
        Button mouseLeft = findViewById(R.id.btnMouseLeft);
        Button mouseRight = findViewById(R.id.btnMouseRight);
        Button mouseMiddle = findViewById(R.id.btnMouseMiddle);
        mouseLeft.setOnClickListener(v -> sendMouseClick("left"));
        mouseRight.setOnClickListener(v -> sendMouseClick("right"));
        mouseMiddle.setOnClickListener(v -> sendMouseClick("middle"));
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
        btnBottomCollapse.setOnClickListener(v -> collapseBottomBar());
        btnBottomExpand.setOnClickListener(v -> expandBottomBar());
        btnBottomExpand.setOnTouchListener((v, event) -> {
            switch (event.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    bottomHandleDownX = (int) event.getRawX();
                    bottomHandleDownY = (int) event.getRawY();
                    bottomHandleMoved = false;
                    FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) v.getLayoutParams();
                    bottomHandleStartLeft = lp.leftMargin;
                    bottomHandleStartTop = lp.topMargin;
                    return true;
                case MotionEvent.ACTION_MOVE:
                    int dx = (int) event.getRawX() - bottomHandleDownX;
                    int dy = (int) event.getRawY() - bottomHandleDownY;
                    if (!bottomHandleMoved && Math.hypot(dx, dy) > dp(6)) {
                        bottomHandleMoved = true;
                    }
                    if (bottomHandleMoved) {
                        placeBottomHandle(bottomHandleStartLeft + dx, bottomHandleStartTop + dy);
                    }
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    if (bottomHandleMoved) {
                        FrameLayout.LayoutParams up = (FrameLayout.LayoutParams) v.getLayoutParams();
                        getSharedPreferences("viewer", MODE_PRIVATE).edit()
                                .putInt("tool_handle_x", up.leftMargin)
                                .putInt("tool_handle_y", up.topMargin)
                                .apply();
                    } else if (event.getActionMasked() == MotionEvent.ACTION_UP) {
                        v.performClick();
                    }
                    return true;
                default:
                    return false;
            }
        });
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
            if (finishing || !clipboardSyncEnabled) {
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

    private void sendMouseClick(String button) {
        if (!"control".equals(mode)) {
            showHint("仅观看模式无法操作远端");
            return;
        }
        session.sendMouseButton("click", button, remoteView.getCursorX(), remoteView.getCursorY());
    }

    private void applyInfo(RemoteSession.HelloInfo info) {
        mode = "control".equals(info.mode) ? "control" : "view";
        currentFps = Protocol.isValidFps(info.fps) ? info.fps : Protocol.DEFAULT_FPS;
        currentQuality = info.qualityPreset != null && !info.qualityPreset.isEmpty() ? info.qualityPreset : "high";
        currentResolution = info.resolution != null && !info.resolution.isEmpty() ? info.resolution : "native";
        currentCodec = "jpeg".equals(info.codec) ? "jpeg" : "h264";
        currentColorMode = "444".equals(info.colorMode) ? "444" : "420";
        hardwareEncoding = info.hardware;
        currentMonitor = Math.max(0, info.monitor);
        monitorCount = Math.max(1, info.monitorCount);
        tvHostTitle.setText(info.hostName);
        remoteView.setControlMode("control".equals(mode));
        remoteView.setPointerMode(pointerMode);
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
            tvModeBadge.setBackgroundResource(R.drawable.bg_badge_green_dark);
            tvModeBadge.setTextColor(0xFFFFFFFF);
        } else {
            tvModeBadge.setText("仅观看模式");
            tvModeBadge.setBackgroundResource(R.drawable.bg_badge_blue_dark);
            tvModeBadge.setTextColor(0xFFFFFFFF);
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
        if (pendingOpenFiles) {
            pendingOpenFiles = false;
            handler.postDelayed(this::pickFilesToSend, 900);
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
    public void onControlConflict(String current, RemoteSession.Listener.ConflictHandler handler) {
        new AlertDialog.Builder(this)
                .setTitle("已有控制端在操作")
                .setMessage("当前已有控制端“" + (current == null || current.isEmpty() ? "其他控制端" : current) + "”正在操作。\n\n选择“接管控制”会断开对方；选择“仅观看”则只查看画面。")
                .setPositiveButton("接管控制", (dialog, which) -> handler.choose("takeover"))
                .setNegativeButton("仅观看", (dialog, which) -> handler.choose("view"))
                .setCancelable(false)
                .show();
    }

    @Override
    public void onTakenOver(String by, String message) {
        if (isFinishing()) {
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("连接已被接管")
                .setMessage(message == null || message.isEmpty() ? "你已被其他控制端接管" : message)
                .setPositiveButton("知道了", (dialog, which) -> {
                })
                .show();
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
        refreshControlPage();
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
        refreshControlPage();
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

    private void collapseBottomBar() {
        if (bottomBar == null || btnBottomExpand == null) {
            return;
        }
        bottomBar.setVisibility(View.GONE);
        btnBottomExpand.setVisibility(View.VISIBLE);
        btnBottomExpand.bringToFront();
        View parent = (View) btnBottomExpand.getParent();
        int parentW = parent == null ? getResources().getDisplayMetrics().widthPixels : parent.getWidth();
        int parentH = parent == null ? getResources().getDisplayMetrics().heightPixels : parent.getHeight();
        int handleW = btnBottomExpand.getWidth() > 0 ? btnBottomExpand.getWidth() : dp(44);
        int handleH = btnBottomExpand.getHeight() > 0 ? btnBottomExpand.getHeight() : dp(44);
        SharedPreferences prefs = getSharedPreferences("viewer", MODE_PRIVATE);
        int x = prefs.contains("tool_handle_x") ? prefs.getInt("tool_handle_x", 0) : Math.max(0, parentW - handleW - dp(8));
        int y = prefs.contains("tool_handle_y") ? prefs.getInt("tool_handle_y", 0) : Math.max(0, (parentH - handleH) / 2);
        btnBottomExpand.post(() -> placeBottomHandle(x, y));
    }

    private void expandBottomBar() {
        if (bottomBar == null || btnBottomExpand == null) {
            return;
        }
        btnBottomExpand.setVisibility(View.GONE);
        bottomBar.setVisibility(View.VISIBLE);
        bottomBar.bringToFront();
    }

    private void placeBottomHandle(int x, int y) {
        if (btnBottomExpand == null) {
            return;
        }
        View parent = (View) btnBottomExpand.getParent();
        if (parent == null) {
            return;
        }
        int handleW = btnBottomExpand.getWidth() > 0 ? btnBottomExpand.getWidth() : dp(44);
        int handleH = btnBottomExpand.getHeight() > 0 ? btnBottomExpand.getHeight() : dp(44);
        int maxX = Math.max(0, parent.getWidth() - handleW);
        int maxY = Math.max(0, parent.getHeight() - handleH);
        int left = Math.max(0, Math.min(maxX, x));
        int top = Math.max(0, Math.min(maxY, y));
        FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) btnBottomExpand.getLayoutParams();
        lp.gravity = Gravity.TOP | Gravity.START;
        lp.leftMargin = left;
        lp.topMargin = top;
        btnBottomExpand.setLayoutParams(lp);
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
                updateMouseButtonsVisibility();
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

    private void updateMouseButtonsVisibility() {
        if (mouseButtonsBar == null) {
            return;
        }
        boolean show = mouseButtonsVisible && (keyboardBar == null || keyboardBar.getVisibility() != View.VISIBLE);
        mouseButtonsBar.setVisibility(show ? View.VISIBLE : View.GONE);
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
        updateMouseButtonsVisibility();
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
        updateMouseButtonsVisibility();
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
        button.setTextColor(Color.WHITE);
        button.setBackgroundResource(R.drawable.bg_pill_dark);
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
        button.setTextColor(Color.WHITE);
        button.setBackgroundResource(R.drawable.bg_key_dark);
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
            button.setBackgroundResource(active ? R.drawable.bg_button_primary : R.drawable.bg_tool_button_dark);
            button.setTextColor(Color.WHITE);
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
        scroll.setBackgroundResource(R.drawable.bg_sheet_dark);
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
        title.setTextColor(Color.WHITE);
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
        subtitle.setTextColor(0xFFB3B3B8);
        subtitle.setTextSize(12);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        subLp.topMargin = dp(3);
        root.addView(subtitle, subLp);

        final TextView status = new TextView(this);
        status.setText("未选择修饰键");
        status.setTextColor(0xFF4DA3FF);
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
        root.setBackgroundResource(R.drawable.bg_dialog_dark);
        int pad = dp(20);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("发送文字到电脑");
        title.setTextColor(Color.WHITE);
        title.setTextSize(18);
        title.setTypeface(null, Typeface.BOLD);
        root.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("支持中文、英文和换行，将直接输入到电脑当前焦点窗口。");
        subtitle.setTextColor(0xFFB3B3B8);
        subtitle.setTextSize(12);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        subLp.topMargin = dp(4);
        root.addView(subtitle, subLp);

        final EditText edit = new EditText(this);
        edit.setBackgroundResource(R.drawable.bg_input_dark);
        edit.setTextColor(Color.WHITE);
        edit.setHintTextColor(0xFF8E8E93);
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

        Button cancel = makeDialogButton("取消", R.drawable.bg_button_secondary_dark, R.color.white);
        Button send = makeDialogButton("发送", R.drawable.bg_button_primary, R.color.white);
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
        if (!toolsDialogShowing) {
            showToolsDialog();
        }
        if (toolsDialogShowing && controlHeader != null) {
            renderControlPage(controlHeader, "screen");
        }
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

    private interface IntCallback {
        void run(int index);
    }

    private interface StringCallback {
        void run(String value);
    }

    private void dismissTools() {
        Dialog d = toolsDialog;
        if (d != null) {
            d.dismiss();
        }
    }

    private void refreshControlPage() {
        if (toolsDialogShowing && controlHeader != null) {
            renderControlPage(controlHeader, controlPage);
        }
    }

    private void showToolsDialog() {
        if (toolsDialogShowing) {
            return;
        }
        final Dialog dialog = new Dialog(this);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundResource(R.drawable.bg_sheet_dark);
        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        root.addView(column, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        View handle = new View(this);
        handle.setBackgroundResource(R.drawable.bg_sheet_handle);
        LinearLayout.LayoutParams handleLp = new LinearLayout.LayoutParams(dp(38), dp(4));
        handleLp.gravity = Gravity.CENTER_HORIZONTAL;
        handleLp.topMargin = dp(10);
        handleLp.bottomMargin = dp(4);
        column.addView(handle, handleLp);

        controlHeader = new LinearLayout(this);
        controlHeader.setOrientation(LinearLayout.HORIZONTAL);
        controlHeader.setGravity(Gravity.CENTER_VERTICAL);
        controlHeader.setPadding(dp(12), dp(2), dp(8), dp(6));
        column.addView(controlHeader, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(48)));

        controlSheetContent = new LinearLayout(this);
        controlSheetContent.setOrientation(LinearLayout.VERTICAL);
        column.addView(controlSheetContent, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        controlPage = "root";
        renderControlPage(controlHeader, "root");

        dialog.setContentView(root);
        dialog.setOnDismissListener(d -> {
            toolsDialogShowing = false;
            toolsDialog = null;
            controlHeader = null;
            controlSheetContent = null;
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
            window.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);
            window.setDimAmount(0.45f);
            window.setWindowAnimations(R.style.SheetAnimation);
            int width = getResources().getDisplayMetrics().widthPixels;
            int height = (int) (getResources().getDisplayMetrics().heightPixels * 0.86f);
            window.setLayout(width, height);
        }
    }

    private String pageTitle(String page) {
        switch (page) {
            case "quality": return "画质";
            case "screen": return "屏幕";
            case "peripheral": return "外设";
            case "security": return "安全";
            case "tools": return "工具";
            case "power": return "电源操作";
            case "more": return "更多";
            default: return "操作";
        }
    }

    private void renderControlPage(LinearLayout header, String page) {
        controlHeader = header;
        controlPage = page;
        header.removeAllViews();
        controlSheetContent.removeAllViews();

        if (!"root".equals(page)) {
            TextView back = new TextView(this);
            back.setText("‹");
            back.setTextColor(Color.WHITE);
            back.setTextSize(28);
            back.setGravity(Gravity.CENTER);
            back.setClickable(true);
            back.setOnClickListener(v -> renderControlPage(header, "root"));
            header.addView(back, new LinearLayout.LayoutParams(dp(44), dp(44)));
        } else {
            View spacer = new View(this);
            header.addView(spacer, new LinearLayout.LayoutParams(dp(44), dp(44)));
        }

        TextView title = new TextView(this);
        title.setText(pageTitle(page));
        title.setTextColor(Color.WHITE);
        title.setTextSize(18);
        title.setTypeface(null, Typeface.BOLD);
        title.setGravity("root".equals(page) ? Gravity.START : Gravity.CENTER);
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        header.addView(title, titleLp);

        TextView close = new TextView(this);
        close.setText("×");
        close.setTextColor(0xFFB3B3B8);
        close.setTextSize(22);
        close.setGravity(Gravity.CENTER);
        close.setClickable(true);
        close.setOnClickListener(v -> dismissTools());
        header.addView(close, new LinearLayout.LayoutParams(dp(44), dp(44)));

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setVerticalScrollBarEnabled(false);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(dp(16), 0, dp(16), dp(28));
        scroll.addView(body, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        controlSheetContent.addView(scroll, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        switch (page) {
            case "quality": buildQualityPage(body); break;
            case "screen": buildScreenPage(body); break;
            case "peripheral": buildPeripheralPage(body); break;
            case "security": buildSecurityPage(body); break;
            case "tools": buildToolsPage(body); break;
            case "power": buildPowerPage(body); break;
            case "more": buildMorePage(body); break;
            default: buildRootPage(body); break;
        }
    }

    private void buildRootPage(LinearLayout body) {
        HorizontalScrollView hscroll = new HorizontalScrollView(this);
        hscroll.setHorizontalScrollBarEnabled(false);
        LinearLayout cards = new LinearLayout(this);
        cards.setOrientation(LinearLayout.HORIZONTAL);
        cards.setPadding(dp(2), dp(4), dp(2), dp(6));
        cards.addView(makeActionCard(R.drawable.ic_power, "退出远控", false, true, this::disconnectAndFinish));
        cards.addView(makeActionCard(R.drawable.ic_rotate_screen, "旋转屏幕", false, false, () -> renderControlPage(controlHeader, "screen")));
        cards.addView(makeActionCard(R.drawable.ic_keyboard, "键盘", false, false, () -> { dismissTools(); showKeyboardInput(); }));
        cards.addView(makeActionCard(R.drawable.ic_zoom, "缩放", false, false, () -> renderControlPage(controlHeader, "screen")));
        cards.addView(makeActionCard(R.drawable.ic_gamepad, "游戏模式", gameMode, false, this::toggleGameMode));
        cards.addView(makeActionCard(R.drawable.ic_file, "发送文件", false, false, this::pickFilesToSend));
        cards.addView(makeActionCard(R.drawable.ic_desktop, "显示桌面", false, false, () -> sendComboIfControl("win", "d")));
        cards.addView(makeActionCard(R.drawable.ic_switch, "切换窗口", false, false, () -> sendComboIfControl("alt", "tab")));
        cards.addView(makeActionCard(R.drawable.ic_taskmgr, "任务管理器", false, false, () -> sendComboIfControl("ctrl", "shift", "esc")));
        cards.addView(makeActionCard(R.drawable.ic_camera, "截图", false, false, () -> sendKeyIfControl("printscreen")));
        cards.addView(makeActionCard(R.drawable.ic_lock, "锁定电脑", false, false, () -> sendComboIfControl("win", "l")));
        cards.addView(makeActionCard(R.drawable.ic_power, "电源操作", false, false, () -> renderControlPage(controlHeader, "power")));
        hscroll.addView(cards);
        body.addView(hscroll, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        body.addView(makeSectionLabel("操作"));
        LinearLayout group = makeGroup();
        addSettingRow(group, R.drawable.ic_gamepad, "游戏模式", "低延迟 + 全画质 + 手柄输入",
                makeSwitch(gameMode, (buttonView, checked) -> {
                    if (checked != gameMode) toggleGameMode();
                }), null);
        addSettingRow(group, pointerMode ? R.drawable.ic_mouse : R.drawable.ic_touch, "触控方式",
                pointerMode ? "拖动移动指针，点击执行左键" : "点哪里就点哪里，直接触控屏幕",
                makeSegmented(new String[]{"屏幕触控", "鼠标指针"}, pointerMode ? 1 : 0, index -> {
                    pointerMode = index == 1;
                    remoteView.setPointerMode(pointerMode);
                    refreshControlPage();
                    showHint(pointerMode ? "鼠标指针模式" : "屏幕触控模式");
                }), null);
        addSettingRow(group, R.drawable.ic_mouse, "显示鼠标按键", "在画面右下角显示左键 / 右键 / 中键",
                makeSwitch(mouseButtonsVisible, (buttonView, checked) -> {
                    mouseButtonsVisible = checked;
                    updateMouseButtonsVisibility();
                }), null);
        body.addView(group);

        body.addView(makeSectionLabel("更多"));
        LinearLayout more = makeGroup();
        addSettingRow(more, R.drawable.ic_quality, "画质", qualitySummary(), null, () -> renderControlPage(controlHeader, "quality"));
        addSettingRow(more, R.drawable.ic_screen, "屏幕", screenSummary(), null, () -> renderControlPage(controlHeader, "screen"));
        addSettingRow(more, R.drawable.ic_gamepad, "外设", peripheralSummary(), null, () -> renderControlPage(controlHeader, "peripheral"));
        addSettingRow(more, R.drawable.ic_security, "安全", "锁定、剪贴板与系统快捷键", null, () -> renderControlPage(controlHeader, "security"));
        addSettingRow(more, R.drawable.ic_tools, "工具", "文件、键盘与快捷操作", null, () -> renderControlPage(controlHeader, "tools"));
        addSettingRow(more, R.drawable.ic_more, "更多", "关于与断开连接", null, () -> renderControlPage(controlHeader, "more"));
        body.addView(more);
    }

    private void buildQualityPage(LinearLayout body) {
        body.addView(makeSectionLabel("帧率与画面"));
        final String[] fpsLabels = new String[]{"60 帧", "90 帧", "120 帧", "144 帧", "165 帧", "180 帧", "240 帧"};
        final String[] fpsValues = new String[]{"60", "90", "120", "144", "165", "180", "240"};
        body.addView(makeChipRow(fpsLabels, fpsValues, String.valueOf(currentFps), value -> {
            int fps = Integer.parseInt(value);
            if (session.setFps(fps)) {
                currentFps = fps;
                refreshControlPage();
                showHint("已切换 " + fps + " FPS");
            }
        }));

        body.addView(makeSectionLabel("预设画质"));
        final String[] qualityLabels = new String[]{"流畅 2M", "均衡 4M", "高清 8M", "超清 14M", "原画 30M"};
        final String[] qualityValues = new String[]{"low", "medium", "high", "ultra", "original"};
        body.addView(makeChipRow(qualityLabels, qualityValues, currentQuality, value -> {
            currentQuality = value;
            session.setVideoQuality(value);
            refreshControlPage();
            showHint("画质：" + qualityLabel(value));
        }));

        body.addView(makeSectionLabel("色彩模式"));
        body.addView(makeSegmented(new String[]{"常规 4:2:0", "真彩 4:4:4"}, "444".equals(currentColorMode) ? 1 : 0, index -> {
            currentColorMode = index == 1 ? "444" : "420";
            session.setVideo("color_mode", currentColorMode);
            refreshControlPage();
            showHint("色彩：" + (index == 1 ? "真彩 4:4:4" : "常规 4:2:0"));
        }));

        body.addView(makeSectionLabel("分辨率"));
        final String[] resLabels = new String[]{"原始", "4K", "2K", "1080p", "720p", "540p"};
        final String[] resValues = new String[]{"native", "4k", "1440p", "1080p", "720p", "540p"};
        body.addView(makeChipRow(resLabels, resValues, currentResolution, value -> {
            currentResolution = value;
            session.setVideo("resolution", value);
            refreshControlPage();
            showHint("分辨率：" + resolutionLabel(value));
        }));

        body.addView(makeSectionLabel("视频编码"));
        body.addView(makeSegmented(new String[]{"标准 H.264", "图片 JPEG"}, "jpeg".equals(currentCodec) ? 1 : 0, index -> {
            currentCodec = index == 0 ? "h264" : "jpeg";
            session.setVideo("codec", currentCodec);
            refreshControlPage();
            showHint("编码：" + (index == 0 ? "H.264" : "JPEG"));
        }));

        LinearLayout group = makeGroup();
        addSettingRow(group, R.drawable.ic_quality, "硬件编码", "优先使用显卡编码，失败时自动回退软件编码",
                makeSwitch(hardwareEncoding, (buttonView, checked) -> {
                    hardwareEncoding = checked;
                    session.setVideo("hardware", checked);
                    showHint(checked ? "已开启硬件编码" : "已关闭硬件编码");
                }), null);
        addGroup(body, group);
    }

    private void buildScreenPage(LinearLayout body) {
        body.addView(makeSectionLabel("显示"));
        final String[] resLabels = new String[]{"原始", "4K", "2K", "1080p", "720p", "540p"};
        final String[] resValues = new String[]{"native", "4k", "1440p", "1080p", "720p", "540p"};
        body.addView(makeChipRow(resLabels, resValues, currentResolution, value -> {
            currentResolution = value;
            session.setVideo("resolution", value);
            refreshControlPage();
            showHint("分辨率：" + resolutionLabel(value));
        }));

        LinearLayout zoomGroup = makeGroup();
        addSettingRow(zoomGroup, R.drawable.ic_zoom, "画面缩放", "当前 " + Math.round(remoteView.getZoom() * 100) + "%",
                makeStepper(Math.round(remoteView.getZoom() * 100) + "%", () -> {
                    remoteView.zoomOut();
                    refreshControlPage();
                }, () -> {
                    remoteView.zoomIn();
                    refreshControlPage();
                }), null);
        addGroup(body, zoomGroup);

        body.addView(makeSectionLabel("旋转"));
        body.addView(makeSegmented(new String[]{"跟随系统", "锁定横屏", "锁定竖屏"}, rotationMode, index -> {
            rotationMode = index;
            getSharedPreferences("landesk", MODE_PRIVATE).edit().putInt("viewer_rotation_mode", rotationMode).apply();
            applyRotationMode();
            refreshControlPage();
            showHint("屏幕方向：" + rotationModeLabel());
        }));

        body.addView(makeSectionLabel("多显示屏"));
        if (monitorCount > 1) {
            String[] monitorLabels = new String[monitorCount];
            String[] monitorValues = new String[monitorCount];
            for (int i = 0; i < monitorCount; i++) {
                monitorLabels[i] = "显示屏 " + (i + 1);
                monitorValues[i] = String.valueOf(i);
            }
            body.addView(makeChipRow(monitorLabels, monitorValues, String.valueOf(currentMonitor), value -> {
                currentMonitor = Integer.parseInt(value);
                session.setMonitor(currentMonitor);
                refreshControlPage();
                showHint("已切换显示屏 " + (currentMonitor + 1));
            }));
        } else {
            LinearLayout group = makeGroup();
            addSettingRow(group, R.drawable.ic_monitor, "显示屏 1", "当前只有 1 个显示屏", null, null);
            body.addView(group);
        }

        body.addView(makeSectionLabel("刷新率"));
        final String[] fpsLabels = new String[]{"60 帧", "90 帧", "120 帧", "144 帧", "165 帧", "180 帧", "240 帧"};
        final String[] fpsValues = new String[]{"60", "90", "120", "144", "165", "180", "240"};
        body.addView(makeChipRow(fpsLabels, fpsValues, String.valueOf(currentFps), value -> {
            int fps = Integer.parseInt(value);
            if (session.setFps(fps)) {
                currentFps = fps;
                refreshControlPage();
                showHint("已切换 " + fps + " FPS");
            }
        }));
    }

    private void buildPeripheralPage(LinearLayout body) {
        body.addView(makeSectionLabel("输入设备"));
        LinearLayout group = makeGroup();
        addSettingRow(group, R.drawable.ic_keyboard, "键盘", "打开手机键盘或电脑键盘", null, () -> {
            dismissTools();
            showKeyboardInput();
        });
        addSettingRow(group, pointerMode ? R.drawable.ic_mouse : R.drawable.ic_touch, "触控方式",
                pointerMode ? "拖动移动指针，点击执行左键" : "点哪里就点哪里，直接触控屏幕",
                makeSegmented(new String[]{"屏幕触控", "鼠标指针"}, pointerMode ? 1 : 0, index -> {
                    pointerMode = index == 1;
                    remoteView.setPointerMode(pointerMode);
                    refreshControlPage();
                    showHint(pointerMode ? "鼠标指针模式" : "屏幕触控模式");
                }), null);
        addSettingRow(group, R.drawable.ic_mouse, "显示鼠标按键", "在画面右下角显示左键 / 右键 / 中键",
                makeSwitch(mouseButtonsVisible, (buttonView, checked) -> {
                    mouseButtonsVisible = checked;
                    updateMouseButtonsVisibility();
                }), null);
        body.addView(group);

        body.addView(makeSectionLabel("游戏与手柄"));
        LinearLayout gameGroup = makeGroup();
        addSettingRow(gameGroup, R.drawable.ic_gamepad, "游戏模式", "低延迟 + 全画质 + 手柄输入",
                makeSwitch(gameMode, (buttonView, checked) -> {
                    if (checked != gameMode) toggleGameMode();
                }), null);
        addSettingRow(gameGroup, R.drawable.ic_play, "手柄状态", gamepadAvailable ? "已检测到手柄，可直接使用" : "未检测到手柄", null, null);
        body.addView(gameGroup);
    }

    private void buildSecurityPage(LinearLayout body) {
        body.addView(makeSectionLabel("安全"));
        LinearLayout group = makeGroup();
        addSettingRow(group, R.drawable.ic_lock, "锁定电脑", "立即锁定远端 Windows 桌面", null, () -> sendComboIfControl("win", "l"));
        addSettingRow(group, R.drawable.ic_taskmgr, "任务管理器", "打开远端任务管理器", null, () -> sendComboIfControl("ctrl", "shift", "esc"));
        addSettingRow(group, R.drawable.ic_window, "关闭窗口", "向当前窗口发送 Alt+F4", null, () -> sendComboIfControl("alt", "f4"));
        addSettingRow(group, R.drawable.ic_clipboard, "同步剪贴板", "本机与电脑复制粘贴自动同步",
                makeSwitch(clipboardSyncEnabled, (buttonView, checked) -> {
                    clipboardSyncEnabled = checked;
                    showHint(checked ? "已开启剪贴板同步" : "已关闭剪贴板同步");
                }), null);
        body.addView(group);

        body.addView(makeSectionLabel("系统快捷操作"));
        LinearLayout keys = makeGroup();
        addSettingRow(keys, R.drawable.ic_keyboard_map, "发送开始键", "Win", null, () -> sendKeyIfControl("win"));
        addSettingRow(keys, R.drawable.ic_keyboard, "退出键", "Esc", null, () -> sendKeyIfControl("esc"));
        addSettingRow(keys, R.drawable.ic_keyboard, "制表键", "Tab", null, () -> sendKeyIfControl("tab"));
        addSettingRow(keys, R.drawable.ic_keyboard, "回车", "Enter", null, () -> sendKeyIfControl("enter"));
        addSettingRow(keys, R.drawable.ic_keyboard, "退格", "Backspace", null, () -> sendKeyIfControl("backspace"));
        addSettingRow(keys, R.drawable.ic_camera, "截图", "Print Screen", null, () -> sendKeyIfControl("printscreen"));
        addSettingRow(keys, R.drawable.ic_keyboard, "切换输入法", "Win + Space", null, () -> sendComboIfControl("win", "space"));
        addSettingRow(keys, R.drawable.ic_play, "运行", "Win + R", null, () -> sendComboIfControl("win", "r"));
        addSettingRow(keys, R.drawable.ic_folder, "文件资源管理器", "Win + E", null, () -> sendComboIfControl("win", "e"));
        addSettingRow(keys, R.drawable.ic_desktop, "显示桌面", "Win + D", null, () -> sendComboIfControl("win", "d"));
        addSettingRow(keys, R.drawable.ic_switch, "切换窗口", "Alt + Tab", null, () -> sendComboIfControl("alt", "tab"));
        body.addView(keys);
    }

    private void buildToolsPage(LinearLayout body) {
        body.addView(makeSectionLabel("文件与剪贴板"));
        LinearLayout files = makeGroup();
        addSettingRow(files, R.drawable.ic_upload, "发送文件到电脑", "选择本机文件并传输到远端", null, () -> {
            dismissTools();
            pickFilesToSend();
        });
        addSettingRow(files, R.drawable.ic_clipboard, "复制", "Ctrl + C", null, () -> sendComboIfControl("ctrl", "c"));
        addSettingRow(files, R.drawable.ic_clipboard, "粘贴", "Ctrl + V", null, () -> sendComboIfControl("ctrl", "v"));
        addSettingRow(files, R.drawable.ic_clipboard, "剪切", "Ctrl + X", null, () -> sendComboIfControl("ctrl", "x"));
        addSettingRow(files, R.drawable.ic_clipboard, "撤销", "Ctrl + Z", null, () -> sendComboIfControl("ctrl", "z"));
        addSettingRow(files, R.drawable.ic_clipboard, "全选", "Ctrl + A", null, () -> sendComboIfControl("ctrl", "a"));
        addSettingRow(files, R.drawable.ic_clipboard, "保存", "Ctrl + S", null, () -> sendComboIfControl("ctrl", "s"));
        body.addView(files);

        body.addView(makeSectionLabel("画面与键盘"));
        LinearLayout view = makeGroup();
        addSettingRow(view, R.drawable.ic_zoom, "画面缩放", "放大、缩小或还原画面", null, () -> renderControlPage(controlHeader, "screen"));
        addSettingRow(view, R.drawable.ic_keyboard, "键盘", "打开手机键盘或电脑键盘", null, () -> {
            dismissTools();
            showKeyboardInput();
        });
        addSettingRow(view, R.drawable.ic_quality, "画质与帧率", qualitySummary(), null, () -> renderControlPage(controlHeader, "quality"));
        body.addView(view);
    }

    private void buildPowerPage(LinearLayout body) {
        body.addView(makeSectionLabel("电源操作"));
        LinearLayout power = makeGroup();
        addSettingRow(power, R.drawable.ic_lock, "锁定", "立即锁定远端 Windows 桌面", null, () -> sendPowerAction("lock"));
        addSettingRow(power, R.drawable.ic_power, "睡眠", "让远端电脑进入睡眠", null, () -> sendPowerAction("sleep"));
        addSettingRow(power, R.drawable.ic_back, "注销", "注销远端当前用户", null, () -> sendPowerAction("logoff"));
        addSettingRow(power, R.drawable.ic_rotate_screen, "重启", "5 秒倒计时后重启远端电脑", null, () -> confirmCriticalPower("reboot"));
        addSettingRow(power, R.drawable.ic_power, "关机", "5 秒倒计时后关闭远端电脑", null, () -> confirmCriticalPower("shutdown"));
        addSettingRow(power, R.drawable.ic_play, "远程开机(WOL)", "向远端网卡发送网络唤醒包", null, this::sendWakeOnLan);
        body.addView(power);
        body.addView(makeSectionLabel("提示"));
        LinearLayout tip = makeGroup();
        addSettingRow(tip, R.drawable.ic_info, "仅观看模式", "仅观看连接无法执行电源操作", null, null);
        body.addView(tip);
    }

    private void confirmCriticalPower(String action) {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法操作电脑");
            return;
        }
        String label = "shutdown".equals(action) ? "关闭" : "重启";
        new AlertDialog.Builder(this)
                .setTitle("确认" + label + "电脑")
                .setMessage("将在 5 秒后" + label + "远端电脑，请确认已保存全部工作。\n\n确定继续吗？")
                .setPositiveButton("确定" + label, (dialog, which) -> doSendPower(action, 5))
                .setNegativeButton("取消", null)
                .show();
    }

    private void sendPowerAction(String action) {
        if (!"control".equals(mode)) {
            showHint("当前为仅观看模式，无法操作电脑");
            return;
        }
        doSendPower(action, 0);
    }

    private void doSendPower(String action, int delay) {
        if (session == null) {
            return;
        }
        session.sendPower(action, delay);
        showHint("正在执行电源操作…");
    }

    private void sendWakeOnLan() {
        RemoteSession.HelloInfo current = session == null ? null : session.getInfo();
        String mac = current == null ? "" : current.mac;
        if (mac == null || mac.isEmpty()) {
            showHint("未获取到远端网卡地址，无法发送远程开机包");
            return;
        }
        session.sendWol(mac);
        showHint("正在发送远程开机包…");
    }

    private void buildMorePage(LinearLayout body) {
        body.addView(makeSectionLabel("关于"));
        LinearLayout about = makeGroup();
        addSettingRow(about, R.drawable.ic_info, "蓝桌 LanDesk", "版本 " + appVersion(), null, null);
        addSettingRow(about, R.drawable.ic_security, "安全连接", "支持 TLS 加密与本地密码验证", null, null);
        body.addView(about);

        body.addView(makeSectionLabel("连接"));
        LinearLayout conn = makeGroup();
        addSettingRow(conn, R.drawable.ic_back, "返回操作面板", "回到快捷操作", null, () -> renderControlPage(controlHeader, "root"));
        addSettingRow(conn, R.drawable.ic_power, "断开连接", "退出远控并返回设备列表", null, this::disconnectAndFinish);
        body.addView(conn);
    }

    private TextView makeSectionLabel(String text) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextColor(0xFF8E8E93);
        label.setTextSize(12);
        label.setTypeface(null, Typeface.BOLD);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(18);
        lp.bottomMargin = dp(8);
        lp.leftMargin = dp(2);
        label.setLayoutParams(lp);
        return label;
    }

    private void addGroup(LinearLayout body, LinearLayout group) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(10);
        body.addView(group, lp);
    }

    private LinearLayout makeGroup() {
        LinearLayout group = new LinearLayout(this);
        group.setOrientation(LinearLayout.VERTICAL);
        group.setBackgroundResource(R.drawable.bg_group_dark);
        group.setClipToOutline(true);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        group.setLayoutParams(lp);
        return group;
    }

    private View makeActionCard(int iconRes, String label, boolean active, boolean danger, Runnable action) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER);
        card.setClickable(true);
        card.setFocusable(true);
        card.setBackgroundResource(danger ? R.drawable.bg_card_dark_danger : (active ? R.drawable.bg_card_dark_active : R.drawable.bg_card_dark));
        card.setPadding(dp(8), dp(12), dp(8), dp(10));
        card.setElevation(dp(2));
        ImageView icon = new ImageView(this);
        icon.setImageResource(iconRes);
        icon.setColorFilter(Color.WHITE);
        card.addView(icon, new LinearLayout.LayoutParams(dp(28), dp(28)));
        TextView tv = new TextView(this);
        tv.setText(label);
        tv.setTextColor(Color.WHITE);
        tv.setTextSize(12);
        tv.setGravity(Gravity.CENTER);
        tv.setSingleLine(true);
        tv.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tlp.topMargin = dp(8);
        card.addView(tv, tlp);
        card.setOnClickListener(v -> {
            if (action != null) {
                action.run();
            }
        });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(104), dp(108));
        lp.rightMargin = dp(10);
        card.setLayoutParams(lp);
        return card;
    }

    private LinearLayout addSettingRow(LinearLayout group, int iconRes, String title, String subtitle, View rightView, Runnable action) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(14), dp(12), dp(14), dp(12));
        row.setBackgroundResource(R.drawable.bg_row_dark);
        row.setClickable(action != null);
        if (action != null) {
            row.setOnClickListener(v -> action.run());
        }
        if (iconRes != 0) {
            ImageView icon = new ImageView(this);
            icon.setImageResource(iconRes);
            icon.setColorFilter(0xFFB3B3B8);
            LinearLayout.LayoutParams ilp = new LinearLayout.LayoutParams(dp(22), dp(22));
            ilp.rightMargin = dp(12);
            row.addView(icon, ilp);
        }
        LinearLayout texts = new LinearLayout(this);
        texts.setOrientation(LinearLayout.VERTICAL);
        texts.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        TextView tvTitle = new TextView(this);
        tvTitle.setText(title);
        tvTitle.setTextColor(Color.WHITE);
        tvTitle.setTextSize(15);
        tvTitle.setSingleLine(true);
        tvTitle.setEllipsize(TextUtils.TruncateAt.END);
        texts.addView(tvTitle);
        if (subtitle != null && !subtitle.isEmpty()) {
            TextView tvSub = new TextView(this);
            tvSub.setText(subtitle);
            tvSub.setTextColor(0xFF8E8E93);
            tvSub.setTextSize(12);
            tvSub.setMaxLines(2);
            tvSub.setLineSpacing(0, 1.1f);
            LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            slp.topMargin = dp(2);
            texts.addView(tvSub, slp);
        }
        row.addView(texts);
        if (rightView != null) {
            LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            rlp.leftMargin = dp(10);
            row.addView(rightView, rlp);
        } else if (action != null) {
            ImageView chev = new ImageView(this);
            chev.setImageResource(R.drawable.ic_chevron);
            chev.setColorFilter(0xFF636366);
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(dp(18), dp(18));
            clp.leftMargin = dp(6);
            row.addView(chev, clp);
        }
        group.addView(row, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        if (group.getChildCount() > 1) {
            View divider = new View(this);
            divider.setBackgroundColor(0xFF3A3A3C);
            LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(1));
            dlp.leftMargin = dp(48);
            group.addView(divider, dlp);
        }
        return row;
    }

    private Switch makeSwitch(boolean checked, CompoundButton.OnCheckedChangeListener listener) {
        Switch sw = new Switch(this);
        sw.setChecked(checked);
        sw.setShowText(false);
        sw.setSwitchMinWidth(dp(46));
        sw.setThumbTintList(ColorStateList.valueOf(Color.WHITE));
        sw.setTrackTintList(new ColorStateList(
                new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}},
                new int[]{0xFF0A84FF, 0xFF48484A}));
        sw.setPadding(0, 0, 0, 0);
        sw.setOnCheckedChangeListener(listener);
        return sw;
    }

    private LinearLayout makeSegmented(String[] labels, int selected, IntCallback callback) {
        LinearLayout seg = new LinearLayout(this);
        seg.setOrientation(LinearLayout.HORIZONTAL);
        seg.setBackgroundResource(R.drawable.bg_segment_dark);
        seg.setPadding(dp(3), dp(3), dp(3), dp(3));
        for (int i = 0; i < labels.length; i++) {
            final int index = i;
            TextView tv = new TextView(this);
            tv.setText(labels[i]);
            tv.setTextSize(13);
            tv.setGravity(Gravity.CENTER);
            tv.setPadding(dp(10), dp(7), dp(10), dp(7));
            tv.setTextColor(i == selected ? Color.WHITE : 0xFFB3B3B8);
            tv.setBackgroundResource(i == selected ? R.drawable.bg_segment_dark_selected : android.R.color.transparent);
            tv.setClickable(true);
            tv.setOnClickListener(v -> {
                if (callback != null) {
                    callback.run(index);
                }
            });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.leftMargin = i == 0 ? 0 : dp(2);
            lp.rightMargin = i == labels.length - 1 ? 0 : dp(2);
            seg.addView(tv, lp);
        }
        return seg;
    }

    private HorizontalScrollView makeChipRow(String[] labels, String[] values, String selected, StringCallback callback) {
        HorizontalScrollView scroll = new HorizontalScrollView(this);
        scroll.setHorizontalScrollBarEnabled(false);
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(dp(2), dp(2), dp(2), dp(2));
        for (int i = 0; i < labels.length; i++) {
            final String value = values[i];
            boolean isSelected = value.equals(selected);
            TextView chip = new TextView(this);
            chip.setText(labels[i]);
            chip.setTextSize(13);
            chip.setGravity(Gravity.CENTER);
            chip.setPadding(dp(14), dp(8), dp(14), dp(8));
            chip.setSelected(isSelected);
            chip.setBackgroundResource(R.drawable.bg_chip_dark);
            chip.setTextColor(isSelected ? Color.WHITE : 0xFFD1D1D6);
            chip.setClickable(true);
            chip.setOnClickListener(v -> {
                if (callback != null) {
                    callback.run(value);
                }
            });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.rightMargin = dp(8);
            row.addView(chip, lp);
        }
        scroll.addView(row);
        return scroll;
    }

    private LinearLayout makeStepper(String value, Runnable onMinus, Runnable onPlus) {
        LinearLayout stepper = new LinearLayout(this);
        stepper.setOrientation(LinearLayout.HORIZONTAL);
        stepper.setGravity(Gravity.CENTER_VERTICAL);
        stepper.setBackgroundResource(R.drawable.bg_segment_dark);
        stepper.setPadding(dp(3), dp(3), dp(3), dp(3));
        TextView minus = new TextView(this);
        minus.setText("−");
        minus.setTextColor(Color.WHITE);
        minus.setTextSize(18);
        minus.setGravity(Gravity.CENTER);
        minus.setPadding(dp(10), dp(2), dp(10), dp(4));
        minus.setOnClickListener(v -> {
            if (onMinus != null) onMinus.run();
        });
        stepper.addView(minus);
        TextView valueView = new TextView(this);
        valueView.setText(value);
        valueView.setTextColor(Color.WHITE);
        valueView.setTextSize(13);
        valueView.setGravity(Gravity.CENTER);
        valueView.setMinWidth(dp(48));
        stepper.addView(valueView);
        TextView plus = new TextView(this);
        plus.setText("+");
        plus.setTextColor(Color.WHITE);
        plus.setTextSize(18);
        plus.setGravity(Gravity.CENTER);
        plus.setPadding(dp(10), dp(2), dp(10), dp(4));
        plus.setOnClickListener(v -> {
            if (onPlus != null) onPlus.run();
        });
        stepper.addView(plus);
        return stepper;
    }

    private void sendComboIfControl(String... keys) {
        if (!"control".equals(mode)) {
            showHint("仅观看模式无法操作远端");
            return;
        }
        session.sendCombo(keys);
    }

    private void sendKeyIfControl(String key) {
        if (!"control".equals(mode)) {
            showHint("仅观看模式无法操作远端");
            return;
        }
        session.sendKeyTap(key);
    }

    private String resolutionLabel(String resolution) {
        switch (resolution == null ? "" : resolution) {
            case "4k": return "4K";
            case "1440p": return "2K";
            case "1080p": return "1080p";
            case "720p": return "720p";
            case "540p": return "540p";
            default: return "原始";
        }
    }

    private String qualitySummary() {
        return qualityLabel(currentQuality) + " · " + currentFps + " 帧";
    }

    private String screenSummary() {
        return resolutionLabel(currentResolution) + " · " + rotationModeLabel();
    }

    private String peripheralSummary() {
        return "游戏模式" + (gameMode ? "开" : "关") + " · " + (pointerMode ? "鼠标指针" : "屏幕触控");
    }

    private String appVersion() {
        try {
            PackageInfo info = getPackageManager().getPackageInfo(getPackageName(), 0);
            return info.versionName == null ? "2.5.9" : info.versionName;
        } catch (Exception ignored) {
            return "2.5.9";
        }
    }
}
