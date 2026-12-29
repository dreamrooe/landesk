package com.landesk.remote;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/** Device detail: large preview, address masking, quick actions and entry to remote session. */
public class DeviceDetailActivity extends Activity {
    private String hostName = "电脑";
    private String hostIp = "";
    private int hostPort = Protocol.DEFAULT_PORT;
    private boolean online = true;
    private boolean allowControl = true;
    private int screenW = 0;
    private int screenH = 0;
    private TextView addressLabel;
    private TextView showButton;
    private boolean addressShown = false;

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Intent source = getIntent();
        hostName = source.getStringExtra("name");
        if (hostName == null || hostName.trim().isEmpty()) hostName = "电脑";
        hostIp = source.getStringExtra("ip");
        if (hostIp == null) hostIp = "";
        hostPort = source.getIntExtra("port", Protocol.DEFAULT_PORT);
        online = source.getBooleanExtra("online", true);
        allowControl = source.getBooleanExtra("allow_control", true);
        screenW = source.getIntExtra("screen_w", 0);
        screenH = source.getIntExtra("screen_h", 0);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(getColor(R.color.bg));

        LinearLayout top = new LinearLayout(this);
        top.setOrientation(LinearLayout.HORIZONTAL);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setPadding(dp(18), dp(14), dp(18), dp(10));
        root.addView(top);

        TextView back = new TextView(this);
        back.setText("‹ 返回");
        back.setTextColor(getColor(R.color.accent));
        back.setTextSize(15);
        back.setTypeface(null, Typeface.BOLD);
        back.setPadding(dp(2), dp(8), dp(12), dp(8));
        back.setOnClickListener(v -> finish());
        top.addView(back);

        TextView title = new TextView(this);
        title.setText(hostName);
        title.setTextColor(getColor(R.color.text));
        title.setTextSize(22);
        title.setTypeface(null, Typeface.BOLD);
        title.setSingleLine(true);
        title.setEllipsize(android.text.TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        title.setLayoutParams(titleLp);
        top.addView(title);

        TextView badge = new TextView(this);
        badge.setText(online ? "● 在线" : "离线");
        badge.setTextSize(12);
        badge.setTypeface(null, Typeface.BOLD);
        badge.setTextColor(getColor(online ? R.color.green_dark : R.color.muted));
        badge.setBackgroundResource(online ? R.drawable.bg_badge_green : R.drawable.bg_badge_muted);
        badge.setPadding(dp(12), dp(5), dp(12), dp(5));
        top.addView(badge);

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        LinearLayout.LayoutParams scrollLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f);
        root.addView(scroll, scrollLp);

        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(dp(18), dp(4), dp(18), dp(26));
        scroll.addView(body, new ScrollView.LayoutParams(
                ScrollView.LayoutParams.MATCH_PARENT, ScrollView.LayoutParams.WRAP_CONTENT));

        FrameLayout preview = new FrameLayout(this);
        GradientDrawable gradient = new GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                new int[]{getColor(R.color.blue_dark), getColor(R.color.accent)});
        gradient.setCornerRadius(dp(18));
        preview.setBackground(gradient);
        LinearLayout.LayoutParams previewLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(220));
        body.addView(preview, previewLp);

        TextView previewHint = new TextView(this);
        previewHint.setText(online ? "远程桌面预览" : "设备当前离线");
        previewHint.setTextColor(0xCCFFFFFF);
        previewHint.setTextSize(14);
        previewHint.setGravity(Gravity.CENTER);
        preview.addView(previewHint, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        TextView enter = new TextView(this);
        enter.setText("进入桌面  →");
        enter.setTextColor(getColor(R.color.accent));
        enter.setTextSize(15);
        enter.setTypeface(null, Typeface.BOLD);
        enter.setGravity(Gravity.CENTER);
        GradientDrawable enterBg = new GradientDrawable();
        enterBg.setColor(0xFFFFFFFF);
        enterBg.setCornerRadius(dp(24));
        enter.setBackground(enterBg);
        enter.setPadding(dp(20), dp(10), dp(20), dp(10));
        enter.setOnClickListener(v -> startConnect("control", false));
        FrameLayout.LayoutParams enterLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER);
        preview.addView(enter, enterLp);

        TextView caption = new TextView(this);
        caption.setText(online ? "点击“进入桌面”开始远程控制；连接后可在右侧工具条打开键盘、桌面和操作面板。"
                : "这台设备上次在线，可尝试进入桌面；若网络已变化请刷新发现。");
        caption.setTextColor(getColor(R.color.muted));
        caption.setTextSize(12);
        caption.setPadding(0, dp(10), 0, dp(14));
        body.addView(caption);

        LinearLayout addressCard = new LinearLayout(this);
        addressCard.setOrientation(LinearLayout.HORIZONTAL);
        addressCard.setGravity(Gravity.CENTER_VERTICAL);
        addressCard.setBackgroundResource(R.drawable.bg_card);
        addressCard.setPadding(dp(14), dp(12), dp(14), dp(12));
        body.addView(addressCard);

        TextView addressTitle = new TextView(this);
        addressTitle.setText("设备地址");
        addressTitle.setTextColor(getColor(R.color.muted));
        addressTitle.setTextSize(12);
        addressCard.addView(addressTitle);

        addressLabel = new TextView(this);
        addressLabel.setText(AddressMask.maskHostPort(hostIp, hostPort));
        addressLabel.setTextColor(getColor(R.color.text));
        addressLabel.setTextSize(15);
        addressLabel.setTypeface(null, Typeface.BOLD);
        LinearLayout.LayoutParams addrLp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        addrLp.leftMargin = dp(10);
        addressCard.addView(addressLabel, addrLp);

        showButton = new TextView(this);
        showButton.setText("显示");
        showButton.setTextColor(getColor(R.color.accent));
        showButton.setTextSize(13);
        showButton.setTypeface(null, Typeface.BOLD);
        showButton.setPadding(dp(8), dp(6), dp(8), dp(6));
        showButton.setOnClickListener(v -> {
            addressShown = !addressShown;
            addressLabel.setText(addressShown ? AddressMask.formatHostPort(hostIp, hostPort)
                    : AddressMask.maskHostPort(hostIp, hostPort));
            showButton.setText(addressShown ? "隐藏" : "显示");
        });
        addressCard.addView(showButton);

        TextView copyButton = new TextView(this);
        copyButton.setText("复制");
        copyButton.setTextColor(getColor(R.color.accent));
        copyButton.setTextSize(13);
        copyButton.setTypeface(null, Typeface.BOLD);
        copyButton.setPadding(dp(8), dp(6), dp(4), dp(6));
        copyButton.setOnClickListener(v -> {
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("蓝桌", AddressMask.formatHostPort(hostIp, hostPort)));
            Toast.makeText(this, "设备地址已复制", Toast.LENGTH_SHORT).show();
        });
        addressCard.addView(copyButton);

        String detail = (screenW > 0 && screenH > 0 ? "屏幕 " + screenW + " × " + screenH + "  ·  " : "")
                + (allowControl ? "允许控制" : "仅观看");
        TextView meta = new TextView(this);
        meta.setText(detail);
        meta.setTextColor(getColor(R.color.muted));
        meta.setTextSize(12);
        meta.setPadding(dp(4), dp(8), 0, dp(14));
        body.addView(meta);

        body.addView(sectionTitle("快捷操作"));
        LinearLayout actionRow = new LinearLayout(this);
        actionRow.setOrientation(LinearLayout.HORIZONTAL);
        body.addView(actionRow);
        addAction(actionRow, "远程控制", "进入桌面 · 操作鼠标键盘", () -> startConnect("control", false));
        addAction(actionRow, "仅观看", "只看画面 · 不发送输入", () -> startConnect("view", false));
        addAction(actionRow, "发送文件", "选择本机文件 · 发送到电脑", () -> startConnect("control", true));

        body.addView(sectionTitle("远程能力"));
        LinearLayout ability = new LinearLayout(this);
        ability.setOrientation(LinearLayout.VERTICAL);
        ability.setBackgroundResource(R.drawable.bg_card);
        ability.setPadding(dp(16), dp(4), dp(16), dp(4));
        body.addView(ability);
        addAbility(ability, "文件传输", "连接后可在右侧工具条打开文件发送");
        addAbility(ability, "键盘与鼠标", "支持触摸指针、软键盘、电脑键盘与组合键");
        addAbility(ability, "剪贴板同步", "连接后自动双向同步文本与图片; 仅观看模式只接收");
        addAbility(ability, "屏幕缩放与全屏", "支持缩放画面、横屏锁定与全屏查看");

        setContentView(root);
    }

    private TextView sectionTitle(String text) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextColor(getColor(R.color.text));
        label.setTextSize(16);
        label.setTypeface(null, Typeface.BOLD);
        label.setPadding(0, dp(12), 0, dp(8));
        return label;
    }

    private void addAction(LinearLayout parent, String title, String desc, Runnable action) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackgroundResource(R.drawable.bg_card);
        card.setPadding(dp(10), dp(12), dp(10), dp(12));
        card.setGravity(Gravity.CENTER_HORIZONTAL);
        card.setClickable(true);
        card.setOnClickListener(v -> action.run());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        lp.rightMargin = dp(6);
        card.setLayoutParams(lp);
        TextView name = new TextView(this);
        name.setText(title);
        name.setTextColor(getColor(R.color.text));
        name.setTextSize(14);
        name.setTypeface(null, Typeface.BOLD);
        name.setGravity(Gravity.CENTER);
        card.addView(name);
        TextView sub = new TextView(this);
        sub.setText(desc);
        sub.setTextColor(getColor(R.color.muted));
        sub.setTextSize(11);
        sub.setGravity(Gravity.CENTER);
        sub.setPadding(0, dp(4), 0, 0);
        card.addView(sub);
        parent.addView(card);
    }

    private void addAbility(LinearLayout parent, String title, String desc) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.VERTICAL);
        row.setPadding(0, dp(10), 0, dp(10));
        TextView name = new TextView(this);
        name.setText(title);
        name.setTextColor(getColor(R.color.text));
        name.setTextSize(14);
        name.setTypeface(null, Typeface.BOLD);
        row.addView(name);
        TextView sub = new TextView(this);
        sub.setText(desc);
        sub.setTextColor(getColor(R.color.muted));
        sub.setTextSize(12);
        sub.setPadding(0, dp(3), 0, 0);
        row.addView(sub);
        parent.addView(row);
    }

    private void startConnect(String mode, boolean openFiles) {
        Intent intent = new Intent(this, HomeActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        intent.putExtra("connect_ip", hostIp);
        intent.putExtra("connect_port", hostPort);
        intent.putExtra("connect_mode", mode);
        intent.putExtra("open_files", openFiles);
        startActivity(intent);
        finish();
    }
}