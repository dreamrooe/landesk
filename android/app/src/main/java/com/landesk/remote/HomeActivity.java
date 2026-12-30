package com.landesk.remote;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.KeyEvent;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.Spinner;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Home screen: discover hosts, enter IP/port, choose control or view-only mode. */
public class HomeActivity extends Activity implements RemoteSession.Listener {
    private RemoteSession session;
    private EditText etIp;
    private EditText etPort;
    private Spinner spFps;
    private RadioGroup rgMode;
    private RadioButton rbControl;
    private RadioButton rbView;
    private TextView tvModeDesc;
    private TextView tvConnectStatus;
    private TextView tvHostsEmpty;
    private TextView tvDiscoveryStatus;
    private TextView tvOfflineHeader;
    private TextView tvOfflineEmpty;
    private LinearLayout hostsContainer;
    private LinearLayout offlineContainer;
    private Button btnConnect;
    private Button btnRefresh;
    private Button btnAllDevices;
    private Button btnTabDevices;
    private Button btnTabAssist;
    private Button btnTabMe;
    private android.widget.ScrollView scrollHome;
    private View manualCard;
    private boolean showOffline = true;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private ExecutorService executor;
    private SharedPreferences prefs;
    private final List<Discovery.Host> discovered = new ArrayList<>();
    private boolean discovering = false;
    private boolean launchingViewer = false;
    private boolean resumed = false;
    private boolean hasTouchscreen = true;
    private int selectedFps = Protocol.DEFAULT_FPS;
    private boolean pendingOpenFiles = false;

    private final Runnable discoveryRunnable = new Runnable() {
        @Override
        public void run() {
            if (!resumed) {
                return;
            }
            refreshHosts();
            handler.postDelayed(this, 4500);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_home);
        session = RemoteSession.getInstance();
        prefs = getSharedPreferences("landesk", MODE_PRIVATE);
        executor = Executors.newSingleThreadExecutor();
        hasTouchscreen = getPackageManager().hasSystemFeature("android.hardware.touchscreen");

        etIp = findViewById(R.id.etIp);
        etPort = findViewById(R.id.etPort);
        spFps = findViewById(R.id.spFps);
        rgMode = findViewById(R.id.rgMode);
        rbControl = findViewById(R.id.rbControl);
        rbView = findViewById(R.id.rbView);
        tvModeDesc = findViewById(R.id.tvModeDesc);
        tvConnectStatus = findViewById(R.id.tvConnectStatus);
        tvHostsEmpty = findViewById(R.id.tvHostsEmpty);
        tvDiscoveryStatus = findViewById(R.id.tvDiscoveryStatus);
        tvOfflineHeader = findViewById(R.id.tvOfflineHeader);
        tvOfflineEmpty = findViewById(R.id.tvOfflineEmpty);
        hostsContainer = findViewById(R.id.hostsContainer);
        offlineContainer = findViewById(R.id.offlineContainer);
        btnConnect = findViewById(R.id.btnConnect);
        btnRefresh = findViewById(R.id.btnRefresh);
        btnAllDevices = findViewById(R.id.btnAllDevices);
        btnTabDevices = findViewById(R.id.btnTabDevices);
        btnTabAssist = findViewById(R.id.btnTabAssist);
        btnTabMe = findViewById(R.id.btnTabMe);
        scrollHome = findViewById(R.id.scrollHome);
        manualCard = findViewById(R.id.manualCard);

        etIp.setText(prefs.getString("last_ip", ""));
        etPort.setText(String.valueOf(prefs.getInt("last_port", Protocol.DEFAULT_PORT)));
        setupFpsSpinner();
        String lastMode = prefs.getString("last_mode", "control");
        rbControl.setChecked(!"view".equals(lastMode));
        rbView.setChecked("view".equals(lastMode));
        updateModeDesc();

        btnRefresh.setOnClickListener(v -> refreshHosts());
        btnConnect.setOnClickListener(v -> attemptConnect());
        btnAllDevices.setOnClickListener(v -> toggleOffline());
        btnTabDevices.setOnClickListener(v -> selectTab(0));
        btnTabAssist.setOnClickListener(v -> selectTab(1));
        btnTabMe.setOnClickListener(v -> selectTab(2));
        selectTab(0);
        renderOfflineHosts();
        rgMode.setOnCheckedChangeListener((group, checkedId) -> {
            updateModeDesc();
            prefs.edit().putString("last_mode", rbView.isChecked() ? "view" : "control").apply();
        });
        etIp.setOnEditorActionListener((v, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_NEXT) {
                etPort.requestFocus();
                return true;
            }
            return false;
        });
        etPort.setOnEditorActionListener((v, actionId, event) -> {
            boolean enter = event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER && event.getAction() == KeyEvent.ACTION_DOWN;
            if (actionId == EditorInfo.IME_ACTION_DONE || enter) {
                attemptConnect();
                return true;
            }
            return false;
        });
        UpdateChecker.autoCheckOnLaunch(this);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void setupFpsSpinner() {
        final String[] labels = new String[Protocol.FPS_OPTIONS.length];
        for (int i = 0; i < Protocol.FPS_OPTIONS.length; i++) {
            labels[i] = Protocol.FPS_OPTIONS[i] + " FPS";
        }
        ArrayAdapter<String> adapter = new ArrayAdapter<String>(this, android.R.layout.simple_spinner_item, labels) {
            @Override
            public View getView(int position, View convertView, ViewGroup parent) {
                TextView view = (TextView) super.getView(position, convertView, parent);
                view.setTextColor(getColor(R.color.text));
                view.setTextSize(14);
                view.setPadding(dp(8), 0, dp(8), 0);
                return view;
            }

            @Override
            public View getDropDownView(int position, View convertView, ViewGroup parent) {
                TextView view = (TextView) super.getDropDownView(position, convertView, parent);
                view.setTextColor(getColor(R.color.text));
                view.setTextSize(14);
                view.setBackgroundColor(getColor(R.color.card));
                view.setPadding(dp(12), dp(10), dp(12), dp(10));
                return view;
            }
        };
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spFps.setAdapter(adapter);
        int savedFps = prefs.getInt("last_fps", Protocol.DEFAULT_FPS);
        if (!Protocol.isValidFps(savedFps)) {
            savedFps = Protocol.DEFAULT_FPS;
        }
        selectedFps = savedFps;
        int selectedIndex = 0;
        for (int i = 0; i < Protocol.FPS_OPTIONS.length; i++) {
            if (Protocol.FPS_OPTIONS[i] == savedFps) {
                selectedIndex = i;
                break;
            }
        }
        spFps.setSelection(selectedIndex, false);
        spFps.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override
            public void onItemSelected(AdapterView<?> parent, View view, int position, long id) {
                if (position >= 0 && position < Protocol.FPS_OPTIONS.length) {
                    selectedFps = Protocol.FPS_OPTIONS[position];
                    prefs.edit().putInt("last_fps", selectedFps).apply();
                }
            }

            @Override
            public void onNothingSelected(AdapterView<?> parent) {
            }
        });
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (intent == null) return;
        String ip = intent.getStringExtra("connect_ip");
        if (ip == null || ip.trim().isEmpty()) return;
        etIp.setText(ip.trim());
        etPort.setText(String.valueOf(intent.getIntExtra("connect_port", Protocol.DEFAULT_PORT)));
        String mode = intent.getStringExtra("connect_mode");
        if ("view".equals(mode)) {
            rbView.setChecked(true);
        } else {
            rbControl.setChecked(true);
        }
        pendingOpenFiles = intent.getBooleanExtra("open_files", false);
        selectTab(0);
        handler.postDelayed(this::attemptConnect, 250);
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        if (launchingViewer) {
            launchingViewer = false;
            setConnectingUi(false);
            if (session.getState() == RemoteSession.State.CONNECTED) {
                session.disconnect();
            }
            tvConnectStatus.setText("已断开连接。");
            tvConnectStatus.setTextColor(getColor(R.color.muted));
        } else if (session.getState() == RemoteSession.State.CONNECTED) {
            session.disconnect();
        }
        session.setListener(this);
        handler.removeCallbacks(discoveryRunnable);
        handler.post(discoveryRunnable);
    }

    @Override
    protected void onPause() {
        resumed = false;
        handler.removeCallbacks(discoveryRunnable);
        session.clearListener(this);
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        session.clearListener(this);
        if (executor != null) {
            executor.shutdownNow();
        }
        if (isFinishing()) {
            RemoteSession.State state = session.getState();
            if (state == RemoteSession.State.CONNECTED || state == RemoteSession.State.CONNECTING || state == RemoteSession.State.AUTHENTICATING) {
                session.disconnect();
            }
        }
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        RemoteSession.State state = session.getState();
        if (state == RemoteSession.State.CONNECTING || state == RemoteSession.State.AUTHENTICATING) {
            session.disconnect();
        }
        super.onBackPressed();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus && !hasTouchscreen && getCurrentFocus() == null) {
            if (hostsContainer.getChildCount() > 0) {
                hostsContainer.getChildAt(0).requestFocus();
            } else {
                btnRefresh.requestFocus();
            }
        }
    }

    private void updateModeDesc() {
        if (rbView.isChecked()) {
            tvModeDesc.setText("只接收电脑画面和剪贴板，不向电脑发送任何鼠标、键盘、文件或剪贴板操作。");
        } else {
            tvModeDesc.setText("可操作电脑的鼠标键盘、发送文件，剪贴板自动双向同步；若已有其他控制端，会自动降为仅观看。");
        }
    }

    private void refreshHosts() {
        if (discovering) {
            return;
        }
        discovering = true;
        if (tvDiscoveryStatus != null) {
            tvDiscoveryStatus.setText("正在刷新…");
            tvDiscoveryStatus.setTextColor(getColor(R.color.accent));
        }
        if (discovered.isEmpty()) {
            tvHostsEmpty.setText("正在搜索局域网内的电脑…");
            tvHostsEmpty.setVisibility(View.VISIBLE);
        }
        executor.execute(() -> {
            final List<Discovery.Host> hosts = Discovery.discover(getApplicationContext(), 1400);
            runOnUiThread(() -> {
                discovering = false;
                if (isFinishing() || isDestroyed()) {
                    return;
                }
                updateHosts(hosts);
                if (tvDiscoveryStatus != null) {
                    tvDiscoveryStatus.setText(hosts.isEmpty() ? "未发现设备" : "发现 " + hosts.size() + " 台电脑");
                    tvDiscoveryStatus.setTextColor(getColor(R.color.muted));
                }
            });
        });
    }

    private boolean sameHosts(List<Discovery.Host> a, List<Discovery.Host> b) {
        if (a.size() != b.size()) {
            return false;
        }
        for (int i = 0; i < a.size(); i++) {
            Discovery.Host x = a.get(i);
            Discovery.Host y = b.get(i);
            if (!x.name.equals(y.name) || !x.ip.equals(y.ip) || x.port != y.port
                    || x.screenW != y.screenW || x.screenH != y.screenH || x.allowControl != y.allowControl) {
                return false;
            }
        }
        return true;
    }

    private void updateHosts(List<Discovery.Host> hosts) {
        if (sameHosts(discovered, hosts)) {
            if (hosts.isEmpty()) {
                tvHostsEmpty.setText("未发现电脑，可手动输入网络地址或点击刷新。");
                tvHostsEmpty.setVisibility(View.VISIBLE);
            } else {
                tvHostsEmpty.setVisibility(View.GONE);
            }
            renderOfflineHosts();
            return;
        }
        discovered.clear();
        discovered.addAll(hosts);
        rememberHosts(hosts);
        hostsContainer.removeAllViews();
        LayoutInflater inflater = LayoutInflater.from(this);
        for (final Discovery.Host host : hosts) {
            View row = inflater.inflate(R.layout.item_host, hostsContainer, false);
            bindHostRow(row, host, true);
            hostsContainer.addView(row);
        }
        if (hosts.isEmpty()) {
            tvHostsEmpty.setText("未发现电脑，可手动输入网络地址或点击刷新。");
            tvHostsEmpty.setVisibility(View.VISIBLE);
        } else {
            tvHostsEmpty.setVisibility(View.GONE);
            if (!hasTouchscreen && getCurrentFocus() == null) {
                hostsContainer.getChildAt(0).requestFocus();
            }
        }
        renderOfflineHosts();
    }

    private void rememberHosts(List<Discovery.Host> hosts) {
        Set<String> known = new LinkedHashSet<>(prefs.getStringSet("known_hosts", new HashSet<>()));
        for (Discovery.Host host : hosts) {
            known.removeIf(item -> item.endsWith("|" + host.ip + "|" + host.port));
            known.add(host.name + "|" + host.ip + "|" + host.port);
        }
        if (known.size() > 24) {
            List<String> list = new ArrayList<>(known);
            known = new LinkedHashSet<>(list.subList(list.size() - 24, list.size()));
        }
        prefs.edit().putStringSet("known_hosts", known).apply();
    }

    private void renderOfflineHosts() {
        if (offlineContainer == null) {
            return;
        }
        offlineContainer.removeAllViews();
        Set<String> online = new HashSet<>();
        for (Discovery.Host host : discovered) {
            online.add(host.ip + "|" + host.port);
        }
        Set<String> known = prefs.getStringSet("known_hosts", new HashSet<>());
        List<Discovery.Host> offline = new ArrayList<>();
        for (String item : known) {
            String[] parts = item.split("\\|");
            if (parts.length < 3) {
                continue;
            }
            String ip = parts[1];
            int port;
            try {
                port = Integer.parseInt(parts[2]);
            } catch (NumberFormatException e) {
                continue;
            }
            if (online.contains(ip + "|" + port)) {
                continue;
            }
            Discovery.Host host = new Discovery.Host();
            host.name = parts[0];
            host.ip = ip;
            host.port = port;
            offline.add(host);
        }
        LayoutInflater inflater = LayoutInflater.from(this);
        for (final Discovery.Host host : offline) {
            View row = inflater.inflate(R.layout.item_host, offlineContainer, false);
            bindHostRow(row, host, false);
            row.setAlpha(0.72f);
            offlineContainer.addView(row);
        }
        tvOfflineEmpty.setVisibility(offline.isEmpty() ? View.VISIBLE : View.GONE);
        offlineContainer.setVisibility(offline.isEmpty() ? View.GONE : View.VISIBLE);
        applyOfflineVisibility();
    }

    private void toggleOffline() {
        showOffline = !showOffline;
        btnAllDevices.setText(showOffline ? "全部设备" : "仅在线");
        applyOfflineVisibility();
    }

    private void applyOfflineVisibility() {
        int visibility = showOffline ? View.VISIBLE : View.GONE;
        tvOfflineHeader.setVisibility(visibility);
        offlineContainer.setVisibility(showOffline && offlineContainer.getChildCount() > 0 ? View.VISIBLE : View.GONE);
        tvOfflineEmpty.setVisibility(showOffline && offlineContainer.getChildCount() == 0 ? View.VISIBLE : View.GONE);
    }

    private void selectTab(int index) {
        int accent = getColor(R.color.accent);
        int muted = getColor(R.color.muted);
        btnTabDevices.setTextColor(index == 0 ? accent : muted);
        btnTabAssist.setTextColor(index == 1 ? accent : muted);
        btnTabMe.setTextColor(index == 2 ? accent : muted);
        if (index == 0) {
            scrollHome.smoothScrollTo(0, 0);
        } else if (index == 1) {
            scrollHome.post(() -> scrollHome.smoothScrollTo(0, Math.max(0, manualCard.getTop() - dp(8))));
        } else {
            startActivity(new Intent(this, MeActivity.class));
        }
    }

    private void showAboutDialog() {
        String version = "2.1.4";
        try {
            version = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception ignored) {
        }
        new AlertDialog.Builder(this)
                .setTitle("蓝桌 LanDesk")
                .setMessage("版本 " + version + "\n\n手机端仅作为控制端，支持局域网与公网 IPv6 连接、控制 / 仅观看模式、120–240 FPS 与 TLS 加密。\n\n默认刷新率：" + selectedFps + " FPS")
                .setPositiveButton("知道了", null)
                .show();
    }

    private void bindHostRow(View row, final Discovery.Host host, final boolean online) {
        TextView name = row.findViewById(R.id.tvHostName);
        TextView addr = row.findViewById(R.id.tvHostAddr);
        TextView meta = row.findViewById(R.id.tvHostMeta);
        TextView badge = row.findViewById(R.id.tvHostBadge);
        View show = row.findViewById(R.id.tvHostShow);
        View copy = row.findViewById(R.id.tvHostCopy);
        final String raw = AddressMask.formatHostPort(host.ip, host.port);
        name.setText(host.name);
        addr.setText(AddressMask.maskHostPort(host.ip, host.port));
        if (online) {
            String screen = host.screenW > 0 && host.screenH > 0 ? host.screenW + "×" + host.screenH + "  ·  " : "";
            meta.setText(screen + "点击查看设备详情");
            meta.setTextColor(getColor(R.color.accent));
            if (host.allowControl) {
                badge.setText("可控制");
                badge.setBackgroundResource(R.drawable.bg_badge_green);
                badge.setTextColor(getColor(R.color.green_dark));
            } else {
                badge.setText("仅观看");
                badge.setBackgroundResource(R.drawable.bg_badge_blue);
                badge.setTextColor(getColor(R.color.blue_dark));
            }
        } else {
            meta.setText("上次发现的设备 · 点击查看设备详情");
            meta.setTextColor(getColor(R.color.muted));
            badge.setText("离线");
            badge.setBackgroundResource(R.drawable.bg_badge_muted);
            badge.setTextColor(getColor(R.color.muted));
        }
        final boolean[] shown = {false};
        show.setOnClickListener(v -> {
            shown[0] = !shown[0];
            addr.setText(shown[0] ? raw : AddressMask.maskHostPort(host.ip, host.port));
            ((TextView) show).setText(shown[0] ? "隐藏" : "显示");
        });
        copy.setOnClickListener(v -> {
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("蓝桌", raw));
            tvConnectStatus.setText("设备地址已复制到剪贴板。");
            tvConnectStatus.setTextColor(getColor(R.color.green));
        });
        row.setOnClickListener(v -> openDeviceDetail(host, online));
    }

    private void openDeviceDetail(Discovery.Host host, boolean online) {
        Intent intent = new Intent(this, DeviceDetailActivity.class);
        intent.putExtra("name", host.name);
        intent.putExtra("ip", host.ip);
        intent.putExtra("port", host.port);
        intent.putExtra("online", online);
        intent.putExtra("allow_control", host.allowControl);
        intent.putExtra("screen_w", host.screenW);
        intent.putExtra("screen_h", host.screenH);
        startActivity(intent);
    }

    private void setConnectingUi(boolean connecting) {
        btnConnect.setEnabled(!connecting);
        btnConnect.setText(connecting ? "正在连接…" : "连接");
        btnConnect.setAlpha(connecting ? 0.65f : 1f);
        etIp.setEnabled(!connecting);
        etPort.setEnabled(!connecting);
        spFps.setEnabled(!connecting);
        spFps.setAlpha(connecting ? 0.65f : 1f);
        rbControl.setEnabled(!connecting);
        rbView.setEnabled(!connecting);
        btnRefresh.setEnabled(!connecting);
        btnRefresh.setAlpha(connecting ? 0.65f : 1f);
    }

    private void setStatus(String text, int colorRes) {
        tvConnectStatus.setText(text);
        tvConnectStatus.setTextColor(getColor(colorRes));
    }

    private void attemptConnect() {
        RemoteSession.State state = session.getState();
        if (launchingViewer || state == RemoteSession.State.CONNECTING || state == RemoteSession.State.AUTHENTICATING || state == RemoteSession.State.CONNECTED) {
            return;
        }
        String ip = etIp.getText().toString().trim();
        if (ip.startsWith("[") && ip.endsWith("]")) {
            ip = ip.substring(1, ip.length() - 1).trim();
        }
        String portText = etPort.getText().toString().trim();
        if (ip.isEmpty()) {
            setStatus("请输入电脑的网络地址，或从上方列表选择发现的电脑。", R.color.red);
            etIp.requestFocus();
            return;
        }
        int port;
        try {
            port = Integer.parseInt(portText);
        } catch (NumberFormatException e) {
            setStatus("端口必须是 1-65535 的数字。", R.color.red);
            etPort.requestFocus();
            return;
        }
        if (port < 1 || port > 65535) {
            setStatus("端口必须是 1-65535 的数字。", R.color.red);
            etPort.requestFocus();
            return;
        }
        final String targetIp = ip;
        final int targetPort = port;
        if (targetIp.contains(":")) {
            new AlertDialog.Builder(this)
                    .setTitle("公网连接安全提醒")
                    .setMessage("你正在使用公网 IPv6 地址连接。手机端会自动尝试 TLS 加密连接（自签证书，不校验证书指纹）；如果被控端未开启 TLS 加密，画面、键盘和文件可能被网络中的其他人截获。\n\n建议在电脑端开启 TLS 加密后再连接。\n\n仍要继续连接吗？")
                    .setPositiveButton("继续连接", (dialog, which) -> startConnect(targetIp, targetPort))
                    .setNegativeButton("取消", null)
                    .show();
            return;
        }
        startConnect(targetIp, targetPort);
    }

    private void startConnect(String ip, int port) {
        String mode = rbView.isChecked() ? "view" : "control";
        int fps = Protocol.isValidFps(selectedFps) ? selectedFps : Protocol.DEFAULT_FPS;
        prefs.edit()
                .putString("last_ip", ip)
                .putInt("last_port", port)
                .putString("last_mode", mode)
                .putInt("last_fps", fps)
                .apply();
        Set<String> known = new LinkedHashSet<>(prefs.getStringSet("known_hosts", new HashSet<>()));
        known.removeIf(item -> item.endsWith("|" + ip + "|" + port));
        known.add(ip + "|" + ip + "|" + port);
        prefs.edit().putStringSet("known_hosts", known).apply();
        setConnectingUi(true);
        String display = ip.contains(":") ? "[" + ip + "]:" + port : ip + ":" + port;
        setStatus(String.format(Locale.ROOT, "正在连接 %s…", display), R.color.accent);
        String name = (android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL).trim();
        if (name.length() > 40) {
            name = name.substring(0, 40);
        }
        session.connect(ip, port, mode, name, fps);
    }

    // ------------------------------------------------------------ session events
    @Override
    public void onStateChanged(RemoteSession.State state, String message) {
        switch (state) {
            case CONNECTING:
                setStatus("正在连接…", R.color.accent);
                break;
            case AUTHENTICATING:
                setStatus("正在连接…", R.color.accent);
                break;
            case CONNECTED:
                setStatus("已连接，正在打开画面…", R.color.green);
                break;
            case ERROR:
                launchingViewer = false;
                setConnectingUi(false);
                setStatus("连接失败：" + (message == null || message.isEmpty() ? "未知错误" : message), R.color.red);
                break;
            case DISCONNECTED:
                if (!launchingViewer) {
                    setConnectingUi(false);
                    setStatus(message == null || message.isEmpty() ? "已断开连接。" : message, R.color.muted);
                }
                break;
            default:
                break;
        }
    }

    @Override
    public void onAuthenticated(RemoteSession.HelloInfo info) {
        if (launchingViewer) {
            return;
        }
        launchingViewer = true;
        setStatus("已连接，正在打开画面…", R.color.green);
        Intent intent = new Intent(this, ViewerActivity.class);
        intent.putExtra("open_files", pendingOpenFiles);
        pendingOpenFiles = false;
        startActivity(intent);
    }

    @Override
    public void onFrame(Bitmap bitmap, int seq) {
        if (bitmap != null && !bitmap.isRecycled()) {
            bitmap.recycle();
        }
    }

    @Override
    public void onStats(float fps, float kbps) {
    }

    @Override
    public void onClipboard(String text) {
    }

    @Override
    public void onToast(String text) {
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
    public void onModeChanged(String mode, String reason) {
    }

    @Override
    public void onFileStarted(String name, long size, int index, int total) {
    }

    @Override
    public void onFileProgress(String name, long sent, long total, int index, int totalFiles) {
    }

    @Override
    public void onFileDone(String name, int index, int total) {
    }

    @Override
    public void onFileError(String name, String message) {
    }

    @Override
    public void onFileBatchDone(int count, long totalSize) {
    }
}
