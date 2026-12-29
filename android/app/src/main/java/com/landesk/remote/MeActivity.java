package com.landesk.remote;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Typeface;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** "Me" tab: local app info and offline-device management. No account or cloud login. */
public class MeActivity extends Activity {
    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(getColor(R.color.bg));
        root.setPadding(dp(18), dp(20), dp(18), dp(18));

        TextView title = new TextView(this);
        title.setText("我的");
        title.setTextColor(getColor(R.color.text));
        title.setTextSize(28);
        title.setTypeface(null, Typeface.BOLD);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("本机设置与离线设备管理");
        sub.setTextColor(getColor(R.color.muted));
        sub.setTextSize(13);
        sub.setPadding(0, dp(4), 0, dp(16));
        root.addView(sub);

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackgroundResource(R.drawable.bg_card);
        card.setPadding(dp(16), dp(16), dp(16), dp(16));
        root.addView(card);

        TextView brand = new TextView(this);
        brand.setText("蓝桌 LanDesk");
        brand.setTextColor(getColor(R.color.text));
        brand.setTextSize(20);
        brand.setTypeface(null, Typeface.BOLD);
        card.addView(brand);

        String version = "2.5.0";
        try {
            version = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception ignored) {}
        SharedPreferences prefs = getSharedPreferences("landesk", MODE_PRIVATE);
        int fps = Protocol.isValidFps(prefs.getInt("last_fps", Protocol.DEFAULT_FPS))
                ? prefs.getInt("last_fps", Protocol.DEFAULT_FPS) : Protocol.DEFAULT_FPS;

        TextView info = new TextView(this);
        info.setText("版本 " + version + "\n默认刷新率 " + fps + " FPS\n" + "IP 直连 · 无账号 · 仅控制端");
        info.setTextColor(getColor(R.color.muted));
        info.setTextSize(13);
        info.setLineSpacing(dp(2), 1f);
        info.setPadding(0, dp(8), 0, 0);
        card.addView(info);

        TextView heading = new TextView(this);
        heading.setText("设备管理");
        heading.setTextColor(getColor(R.color.text));
        heading.setTextSize(16);
        heading.setTypeface(null, Typeface.BOLD);
        heading.setPadding(0, dp(22), 0, dp(8));
        root.addView(heading);

        LinearLayout manage = new LinearLayout(this);
        manage.setOrientation(LinearLayout.VERTICAL);
        manage.setBackgroundResource(R.drawable.bg_card);
        manage.setPadding(dp(14), dp(14), dp(14), dp(14));
        root.addView(manage);

        TextView offlineTitle = new TextView(this);
        offlineTitle.setText("清除离线设备");
        offlineTitle.setTextColor(getColor(R.color.text));
        offlineTitle.setTextSize(15);
        offlineTitle.setTypeface(null, Typeface.BOLD);
        manage.addView(offlineTitle);

        TextView offlineDesc = new TextView(this);
        offlineDesc.setText("只清除本机保存的历史设备，不会影响正在进行的连接。");
        offlineDesc.setTextColor(getColor(R.color.muted));
        offlineDesc.setTextSize(12);
        offlineDesc.setPadding(0, dp(4), 0, dp(10));
        manage.addView(offlineDesc);

        Button clear = new Button(this);
        clear.setText("清除离线设备");
        clear.setTextColor(getColor(R.color.red));
        clear.setAllCaps(false);
        clear.setBackgroundResource(R.drawable.bg_button_secondary);
        clear.setOnClickListener(v -> {
            prefs.edit().remove("known_hosts").apply();
            setResult(RESULT_OK);
            finish();
        });
        manage.addView(clear);

        TextView about = new TextView(this);
        about.setText("蓝桌 LanDesk 是局域网 / 公网 IPv6 IP 直连远控工具，不提供云账号或扫码登录。");
        about.setTextColor(getColor(R.color.muted));
        about.setTextSize(12);
        about.setLineSpacing(dp(2), 1f);
        about.setPadding(dp(2), dp(18), dp(2), 0);
        root.addView(about);

        setContentView(root);
    }
}
