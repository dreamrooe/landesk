package com.landesk.remote;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.ProgressDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.widget.Toast;

import androidx.core.content.FileProvider;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/** Android APK downloader and system installer bridge. */
public final class AppUpdater {
    private static final ExecutorService EXECUTOR = Executors.newSingleThreadExecutor();

    public interface ProgressListener {
        void onProgress(long downloaded, long total);
    }

    public interface DownloadCallback {
        void onComplete(File file, String error);
    }

    private AppUpdater() {
    }

    public static void showUpdateDialog(Activity activity, UpdateChecker.UpdateInfo info) {
        String notes = info.notes == null ? "" : info.notes.trim();
        if (notes.isEmpty()) {
            notes = "暂无更新说明";
        }
        new AlertDialog.Builder(activity)
                .setTitle("发现新版本 v" + info.version)
                .setMessage("当前版本 v" + UpdateChecker.currentVersion(activity) + " → 最新版本 v" + info.version + "\n\n" + notes)
                .setPositiveButton("下载并更新", (dialog, which) -> downloadAndInstallWithProgress(activity, info))
                .setNegativeButton("稍后", null)
                .setNeutralButton("打开发布页", (dialog, which) -> openReleasePage(activity, info))
                .show();
    }

    public static void showCheckError(Activity activity, String message) {
        String text = message == null || message.isEmpty() ? "无法连接更新服务" : message;
        new AlertDialog.Builder(activity)
                .setTitle("检查更新失败")
                .setMessage(text + "\n\n请检查网络后重试，或打开发布页手动下载。")
                .setPositiveButton("确定", null)
                .setNeutralButton("打开发布页", (dialog, which) -> openUrl(activity, UpdateChecker.RELEASES_PAGE))
                .show();
    }

    public static void openReleasePage(Activity activity, UpdateChecker.UpdateInfo info) {
        String url = info == null || info.htmlUrl == null || info.htmlUrl.isEmpty()
                ? UpdateChecker.RELEASES_PAGE : info.htmlUrl;
        if (!url.startsWith("https://github.com/" + UpdateChecker.REPO + "/")) {
            url = UpdateChecker.RELEASES_PAGE;
        }
        openUrl(activity, url);
    }

    private static void openUrl(Activity activity, String url) {
        try {
            activity.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (Exception ignored) {
        }
    }

    public static void downloadAndInstallWithProgress(Activity activity, UpdateChecker.UpdateInfo info) {
        ProgressDialog dialog = new ProgressDialog(activity);
        dialog.setTitle("正在下载更新 v" + info.version);
        dialog.setMessage("准备下载…");
        dialog.setProgressStyle(ProgressDialog.STYLE_HORIZONTAL);
        dialog.setMax(100);
        dialog.setCancelable(true);
        final AtomicBoolean cancelled = new AtomicBoolean(false);
        dialog.setOnCancelListener(d -> cancelled.set(true));
        dialog.show();

        File dir = activity.getExternalFilesDir("updates");
        if (dir == null) {
            dir = new File(activity.getCacheDir(), "updates");
        }
        final File targetDir = dir;
        EXECUTOR.execute(() -> {
            File file = null;
            String error = null;
            try {
                file = download(info, targetDir, (downloaded, total) -> activity.runOnUiThread(() -> {
                    if (cancelled.get()) {
                        return;
                    }
                    if (total > 0) {
                        int percent = (int) Math.min(100, downloaded * 100 / total);
                        dialog.setProgress(percent);
                        dialog.setMessage(String.format(java.util.Locale.ROOT, "%d%% · %.1f / %.1f MB", percent, downloaded / 1048576.0, total / 1048576.0));
                    } else {
                        dialog.setMessage(String.format(java.util.Locale.ROOT, "已下载 %.1f MB", downloaded / 1048576.0));
                    }
                }), cancelled);
            } catch (Exception exc) {
                error = exc.getMessage() == null ? "下载失败" : exc.getMessage();
            }
            final File downloadedFile = file;
            final String err = error;
            activity.runOnUiThread(() -> {
                if (activity.isFinishing()) {
                    return;
                }
                if (dialog.isShowing()) {
                    dialog.dismiss();
                }
                if (err != null) {
                    new AlertDialog.Builder(activity)
                            .setTitle("下载更新失败")
                            .setMessage(err + "\n\n是否打开发布页手动下载？")
                            .setPositiveButton("打开发布页", (d, w) -> openReleasePage(activity, info))
                            .setNegativeButton("取消", null)
                            .show();
                    return;
                }
                if (downloadedFile != null) {
                    installOrRequestPermission(activity, downloadedFile);
                }
            });
        });
    }

    public static File download(UpdateChecker.UpdateInfo info, File destDir, ProgressListener listener, AtomicBoolean cancel) throws Exception {
        String url = info.assetUrl(UpdateChecker.ANDROID_ASSET);
        if (!url.startsWith("https://")) {
            throw new Exception("更新下载地址必须使用 HTTPS");
        }
        if (!destDir.exists() && !destDir.mkdirs()) {
            throw new Exception("无法创建更新缓存目录");
        }
        File target = new File(destDir, "LanDesk-" + info.version + ".apk");
        File part = new File(destDir, target.getName() + ".part");
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        connection.setConnectTimeout(15000);
        connection.setReadTimeout(60000);
        connection.setRequestProperty("User-Agent", "LanDesk-Android-Updater");
        int code = connection.getResponseCode();
        if (code < 200 || code >= 300) {
            connection.disconnect();
            throw new Exception("下载更新失败：HTTP " + code);
        }
        long total = connection.getContentLengthLong();
        if (total <= 0 && info.androidSize > 0) {
            total = info.androidSize;
        }
        long downloaded = 0;
        try (InputStream input = connection.getInputStream(); FileOutputStream output = new FileOutputStream(part)) {
            byte[] buffer = new byte[64 * 1024];
            int read;
            while ((read = input.read(buffer)) != -1) {
                if (cancel != null && cancel.get()) {
                    throw new Exception("已取消下载");
                }
                output.write(buffer, 0, read);
                downloaded += read;
                if (listener != null) {
                    listener.onProgress(downloaded, total);
                }
            }
        } finally {
            connection.disconnect();
        }
        String expected = info.androidDigest == null ? "" : info.androidDigest.trim().toLowerCase();
        if (!expected.isEmpty()) {
            if (expected.startsWith("sha256:")) {
                expected = expected.substring(7);
            }
            if (!expected.equals(sha256(part))) {
                //noinspection ResultOfMethodCallIgnored
                part.delete();
                throw new Exception("APK 哈希校验失败，请重试");
            }
        }
        if (target.exists()) {
            //noinspection ResultOfMethodCallIgnored
            target.delete();
        }
        if (!part.renameTo(target)) {
            //noinspection ResultOfMethodCallIgnored
            part.delete();
            throw new Exception("无法保存下载的 APK");
        }
        return target;
    }

    private static String sha256(File file) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (InputStream input = new java.io.FileInputStream(file)) {
            byte[] buffer = new byte[64 * 1024];
            int read;
            while ((read = input.read(buffer)) != -1) {
                digest.update(buffer, 0, read);
            }
        }
        StringBuilder sb = new StringBuilder();
        for (byte b : digest.digest()) {
            sb.append(String.format("%02x", b));
        }
        return sb.toString();
    }

    public static boolean canInstallPackages(Activity activity) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            return activity.getPackageManager().canRequestPackageInstalls();
        }
        return true;
    }

    public static void installOrRequestPermission(Activity activity, File apk) {
        if (!apk.exists()) {
            Toast.makeText(activity, "安装包不存在", Toast.LENGTH_SHORT).show();
            return;
        }
        SharedPreferences prefs = activity.getSharedPreferences(UpdateChecker.PREFS, Context.MODE_PRIVATE);
        if (!canInstallPackages(activity)) {
            prefs.edit().putString(UpdateChecker.PREF_PENDING_APK, apk.getAbsolutePath()).apply();
            try {
                Intent intent = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + activity.getPackageName()));
                activity.startActivity(intent);
                Toast.makeText(activity, "请允许安装未知应用，返回后继续安装", Toast.LENGTH_LONG).show();
            } catch (Exception exc) {
                Toast.makeText(activity, "请手动允许安装未知应用后重试", Toast.LENGTH_LONG).show();
            }
            return;
        }
        installApk(activity, apk);
    }

    public static void installApk(Activity activity, File apk) {
        try {
            Uri uri = FileProvider.getUriForFile(activity, activity.getPackageName() + ".fileprovider", apk);
            Intent intent = new Intent(Intent.ACTION_VIEW);
            intent.setDataAndType(uri, "application/vnd.android.package-archive");
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            activity.startActivity(intent);
        } catch (Exception exc) {
            Toast.makeText(activity, "无法拉起安装器：" + exc.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    public static void resumePendingInstall(Activity activity) {
        SharedPreferences prefs = activity.getSharedPreferences(UpdateChecker.PREFS, Context.MODE_PRIVATE);
        String pending = prefs.getString(UpdateChecker.PREF_PENDING_APK, "");
        if (pending == null || pending.isEmpty() || !canInstallPackages(activity)) {
            return;
        }
        File file = new File(pending);
        prefs.edit().remove(UpdateChecker.PREF_PENDING_APK).apply();
        if (file.exists()) {
            installApk(activity, file);
        }
    }
}
