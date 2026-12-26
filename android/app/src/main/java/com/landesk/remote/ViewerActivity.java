package com.landesk.remote;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.Dialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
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
import android.view.Gravity;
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

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        session = RemoteSession.getInstance();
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
            v.setPadding(dp(8), dp(6), dp(8) + rightInset, dp(6));
            return insets;
        });
        btnDisconnect = findViewById(R.id.btnDisconnect);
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
    }

    @Override
    protected void onPause() {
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
        session.setVideoSurface(null);
        remoteView.release();
        if (isFinishing() && !finishing) {
            finishing = true;
            session.disconnect();
        }
        super.onDestroy();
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
        tvViewerStats.setText(String.format(Locale.US, "%.0f fps · %.0f KB/s", fps, kbps));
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
                cm.setPrimaryClip(ClipData.newPlainText("LanDesk", text));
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
        remoteView.setFullscreen(true);
        enterImmersiveMode();
    }

    private void expandTopBar() {
        topBar.setVisibility(View.VISIBLE);
        btnExpandBar.setVisibility(View.GONE);
        topBar.bringToFront();
        remoteView.setFullscreen(false);
        enterImmersiveMode();
    }

    private void setupKeyboardBar() {
        btnKbPhone.setOnClickListener(v -> showKeyboardInput());
        btnKbPc.setOnClickListener(v -> showPcKeyboardDialog());
        btnKbClose.setOnClickListener(v -> hideKeyboardInput());
        addShortcutButton("Esc", () -> sendShortcutKey("esc"));
        addShortcutButton("Tab", () -> sendShortcutKey("tab"));
        addShortcutButton("Ctrl+C", () -> sendShortcutCombo("ctrl", "c"));
        addShortcutButton("Ctrl+V", () -> sendShortcutCombo("ctrl", "v"));
        addShortcutButton("Ctrl+Z", () -> sendShortcutCombo("ctrl", "z"));
        addShortcutButton("←", () -> sendShortcutKey("left"));
        addShortcutButton("↑", () -> sendShortcutKey("up"));
        addShortcutButton("↓", () -> sendShortcutKey("down"));
        addShortcutButton("→", () -> sendShortcutKey("right"));
        addShortcutButton("Win", () -> sendShortcutKey("win"));
        addShortcutButton("Alt+Tab", () -> sendShortcutCombo("alt", "tab"));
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

    private void showFpsDialog() {
        final int[] options = Protocol.FPS_OPTIONS;
        final String[] labels = new String[options.length];
        int checked = 0;
        for (int i = 0; i < options.length; i++) {
            labels[i] = options[i] + " fps";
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
                        showHint("已请求 " + fps + " fps");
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
            return "Ctrl";
        }
        if ("alt".equals(key)) {
            return "Alt";
        }
        if ("shift".equals(key)) {
            return "Shift";
        }
        if ("win".equals(key)) {
            return "Win";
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
        subtitle.setText("点击按键发送到电脑；先点 Ctrl / Alt / Shift / Win 再点按键可发送组合键。");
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
        addPcKeyRow(root, new String[]{"Ctrl", "Alt", "Shift", "Win"}, new String[]{"ctrl", "alt", "shift", "win"}, true, activeModifiers, modifierButtons, status);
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
        scroll.setBackgroundResource(R.drawable.bg_dialog);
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
        addToolButton(root, "刷新率（当前 " + currentFps + " fps）", true, this::showFpsDialog);
        addToolButton(root, "复制 (Ctrl+C)", canControl, () -> session.sendCombo("ctrl", "c"));
        addToolButton(root, "粘贴 (Ctrl+V)", canControl, () -> session.sendCombo("ctrl", "v"));
        addToolButton(root, "剪切 (Ctrl+X)", canControl, () -> session.sendCombo("ctrl", "x"));
        addToolButton(root, "撤销 (Ctrl+Z)", canControl, () -> session.sendCombo("ctrl", "z"));
        addToolButton(root, "全选 (Ctrl+A)", canControl, () -> session.sendCombo("ctrl", "a"));
        addToolButton(root, "保存 (Ctrl+S)", canControl, () -> session.sendCombo("ctrl", "s"));
        addToolButton(root, "显示桌面 (Win+D)", canControl, () -> session.sendCombo("win", "d"));
        addToolButton(root, "文件资源管理器 (Win+E)", canControl, () -> session.sendCombo("win", "e"));
        addToolButton(root, "运行 (Win+R)", canControl, () -> session.sendCombo("win", "r"));
        addToolButton(root, "锁定电脑 (Win+L)", canControl, () -> session.sendCombo("win", "l"));
        addToolButton(root, "切换输入法 (Win+Space)", canControl, () -> session.sendCombo("win", "space"));
        addToolButton(root, "关闭窗口 (Alt+F4)", canControl, () -> session.sendCombo("alt", "f4"));
        addToolButton(root, "截图 (PrintScreen)", canControl, () -> session.sendKeyTap("printscreen"));
        addToolButton(root, "任务管理器 (Ctrl+Shift+Esc)", canControl, () -> session.sendCombo("ctrl", "shift", "esc"));
        addToolButton(root, "Alt + Tab 切换窗口", canControl, () -> session.sendCombo("alt", "tab"));
        addToolButton(root, "发送 Win 键", canControl, () -> {
            session.sendKeyTap("win");
            showHint("已发送 Win 键");
        });
        addToolButton(root, "Esc", canControl, () -> session.sendKeyTap("esc"));
        addToolButton(root, "Tab", canControl, () -> session.sendKeyTap("tab"));
        addToolButton(root, "回车", canControl, () -> session.sendKeyTap("enter"));
        addToolButton(root, "退格", canControl, () -> session.sendKeyTap("backspace"));

        addToolSection(root, "鼠标与画面");
        addToolButton(root, "右键单击", canControl, () -> session.sendMouseButton("click", "right", remoteView.getCursorX(), remoteView.getCursorY()));
        addToolButton(root, "画面缩放", true, this::showZoomDialog);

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
            int width = Math.min((int) (getResources().getDisplayMetrics().widthPixels * 0.92f), dp(560));
            int height = (int) (getResources().getDisplayMetrics().heightPixels * 0.86f);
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
