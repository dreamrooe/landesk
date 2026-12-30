package com.landesk.remote;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;

import org.json.JSONArray;
import org.json.JSONObject;
import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.StringReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.xml.parsers.DocumentBuilderFactory;

/** Online update checker using the official GitHub Releases channel. */
public final class UpdateChecker {
    public static final String REPO = "dreamrooe/landesk";
    public static final String API_URL = "https://api.github.com/repos/" + REPO + "/releases?per_page=30";
    public static final String ATOM_URL = "https://github.com/" + REPO + "/releases.atom";
    public static final String RELEASES_PAGE = "https://github.com/" + REPO + "/releases";
    public static final String WINDOWS_ASSET = "LanDesk-Windows.exe";
    public static final String ANDROID_ASSET = "LanDesk-Android.apk";
    public static final String PREFS = "landesk";
    public static final String PREF_AUTO_CHECK = "update_auto_check";
    public static final String PREF_LAST_AUTO_CHECK = "update_last_auto_check";
    public static final String PREF_PENDING_APK = "pending_update_apk";
    public static final long CACHE_TTL_MS = 24L * 60L * 60L * 1000L;

    private static final ExecutorService EXECUTOR = Executors.newSingleThreadExecutor();
    private static Handler mainHandler() {
        return new Handler(Looper.getMainLooper());
    }
    private static final Pattern PUBLIC_TAG = Pattern.compile("^v(\\d+)\\.(\\d+)\\.(\\d+)$");
    private static final Pattern LAN_TAG = Pattern.compile("^v(\\d+)\\.(\\d+)\\.(\\d+)-lan$");

    private UpdateChecker() {
    }

    public static final class UpdateInfo {
        public String tag = "";
        public String version = "";
        public String notes = "";
        public String htmlUrl = RELEASES_PAGE;
        public String windowsUrl = "";
        public String androidUrl = "";
        public String androidDigest = "";
        public long androidSize = 0L;

        public String assetUrl(String name) {
            if (WINDOWS_ASSET.equals(name) || ANDROID_ASSET.equals(name)) {
                return "https://github.com/" + REPO + "/releases/download/" + tag + "/" + name;
            }
            return "";
        }
    }

    public interface CheckCallback {
        void onResult(UpdateInfo info, String error);
    }

    public static String channel() {
        return BuildConfig.EDITION.equals("lan") ? "lan" : "public";
    }

    public static String editionLabel() {
        return channel().equals("lan") ? "局域网版" : "公网版";
    }

    public static String currentVersion(Context context) {
        try {
            String name = context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
            if (name != null && !name.isEmpty()) {
                return name;
            }
        } catch (Exception ignored) {
        }
        return BuildConfig.VERSION_NAME;
    }

    public static String normalizeVersion(String version) {
        String value = version == null ? "" : version.trim();
        if (value.startsWith("v")) {
            value = value.substring(1);
        }
        if (value.endsWith("-lan")) {
            value = value.substring(0, value.length() - 4);
        }
        return value;
    }

    public static int compareVersion(String left, String right) {
        int[] a = parseVersion(left);
        int[] b = parseVersion(right);
        for (int i = 0; i < 3; i++) {
            if (a[i] != b[i]) {
                return a[i] < b[i] ? -1 : 1;
            }
        }
        return 0;
    }

    private static int[] parseVersion(String version) {
        String[] parts = normalizeVersion(version).split("\\.");
        int[] out = new int[]{0, 0, 0};
        for (int i = 0; i < Math.min(3, parts.length); i++) {
            try {
                out[i] = Integer.parseInt(parts[i].replaceAll("[^0-9].*$", ""));
            } catch (Exception ignored) {
                out[i] = 0;
            }
        }
        return out;
    }

    private static Pattern patternFor(String channel) {
        return "lan".equals(channel) ? LAN_TAG : PUBLIC_TAG;
    }

    public static List<UpdateInfo> parseReleases(String json, String channel) throws Exception {
        List<UpdateInfo> result = new ArrayList<>();
        JSONArray array = new JSONArray(json);
        Pattern pattern = patternFor(channel);
        for (int i = 0; i < array.length(); i++) {
            JSONObject item = array.optJSONObject(i);
            if (item == null || item.optBoolean("draft", false)) {
                continue;
            }
            String tag = item.optString("tag_name", "").trim();
            Matcher matcher = pattern.matcher(tag);
            if (!matcher.matches()) {
                continue;
            }
            UpdateInfo info = new UpdateInfo();
            info.tag = tag;
            info.version = matcher.group(1) + "." + matcher.group(2) + "." + matcher.group(3);
            info.notes = item.optString("body", "");
            info.htmlUrl = item.optString("html_url", RELEASES_PAGE + "/tag/" + tag);
            JSONArray assets = item.optJSONArray("assets");
            if (assets != null) {
                for (int j = 0; j < assets.length(); j++) {
                    JSONObject asset = assets.optJSONObject(j);
                    if (asset == null) {
                        continue;
                    }
                    String name = asset.optString("name", "");
                    String url = asset.optString("browser_download_url", "");
                    String digest = asset.optString("digest", "");
                    if (ANDROID_ASSET.equals(name)) {
                        info.androidUrl = url;
                        info.androidDigest = digest;
                        info.androidSize = asset.optLong("size", 0L);
                    } else if (WINDOWS_ASSET.equals(name)) {
                        info.windowsUrl = url;
                    }
                }
            }
            result.add(info);
        }
        return result;
    }

    public static List<UpdateInfo> parseAtom(String xml, String channel) {
        List<UpdateInfo> result = new ArrayList<>();
        if (xml == null || xml.isEmpty()) {
            return result;
        }
        try {
            DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
            factory.setNamespaceAware(true);
            Document document = factory.newDocumentBuilder().parse(new org.xml.sax.InputSource(new StringReader(xml)));
            NodeList entries = document.getElementsByTagName("entry");
            Pattern pattern = patternFor(channel);
            for (int i = 0; i < entries.getLength(); i++) {
                Element entry = (Element) entries.item(i);
                String id = textOfFirst(entry, "id");
                NodeList links = entry.getElementsByTagName("link");
                String href = links.getLength() > 0 ? ((Element) links.item(0)).getAttribute("href") : "";
                String tag = "";
                String[] candidates = new String[]{
                        id.contains("/") ? id.substring(id.lastIndexOf('/') + 1) : id,
                        href.contains("/") ? href.substring(href.lastIndexOf('/') + 1) : href
                };
                for (String candidate : candidates) {
                    if (pattern.matcher(candidate).matches()) {
                        tag = candidate;
                        break;
                    }
                }
                if (tag.isEmpty()) {
                    continue;
                }
                Matcher matcher = pattern.matcher(tag);
                if (!matcher.matches()) {
                    continue;
                }
                UpdateInfo info = new UpdateInfo();
                info.tag = tag;
                info.version = matcher.group(1) + "." + matcher.group(2) + "." + matcher.group(3);
                String content = textOfFirst(entry, "content");
                if (content.isEmpty()) {
                    content = textOfFirst(entry, "summary");
                }
                info.notes = content;
                info.htmlUrl = RELEASES_PAGE + "/tag/" + tag;
                result.add(info);
            }
        } catch (Exception ignored) {
        }
        return result;
    }

    private static String textOfFirst(Element parent, String tag) {
        NodeList list = parent.getElementsByTagName(tag);
        return list.getLength() > 0 ? list.item(0).getTextContent() : "";
    }

    public static UpdateInfo selectLatest(List<UpdateInfo> releases, String currentVersion) {
        UpdateInfo best = null;
        for (UpdateInfo item : releases) {
            if (compareVersion(item.version, currentVersion) <= 0) {
                continue;
            }
            if (best == null || compareVersion(item.version, best.version) > 0) {
                best = item;
            }
        }
        return best;
    }

    private static String readAll(InputStream stream) throws Exception {
        StringBuilder sb = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                sb.append(line).append('\n');
            }
        }
        return sb.toString();
    }

    private static String httpGet(String url, String accept, int timeoutMs) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        connection.setConnectTimeout(timeoutMs);
        connection.setReadTimeout(timeoutMs);
        connection.setRequestMethod("GET");
        connection.setRequestProperty("User-Agent", "LanDesk-Android-Updater");
        if (accept != null && !accept.isEmpty()) {
            connection.setRequestProperty("Accept", accept);
        }
        int code = connection.getResponseCode();
        InputStream stream = code >= 200 && code < 300 ? connection.getInputStream() : connection.getErrorStream();
        String body = stream == null ? "" : readAll(stream);
        connection.disconnect();
        if (code < 200 || code >= 300) {
            throw new Exception("GitHub API HTTP " + code);
        }
        return body;
    }

    private static List<UpdateInfo> fetchReleases(String channel) throws Exception {
        String channelName = "lan".equals(channel) ? "lan" : "public";
        String apiError = null;
        try {
            String body = httpGet(API_URL, "application/vnd.github+json", 15000);
            List<UpdateInfo> releases = parseReleases(body, channelName);
            if (!releases.isEmpty()) {
                return releases;
            }
            apiError = "未找到匹配的发布版本";
        } catch (Exception exc) {
            apiError = exc.getMessage() == null ? "无法连接 GitHub API" : exc.getMessage();
        }
        try {
            String atom = httpGet(ATOM_URL, null, 15000);
            List<UpdateInfo> releases = parseAtom(atom, channelName);
            if (!releases.isEmpty()) {
                return releases;
            }
        } catch (Exception ignored) {
        }
        throw new Exception(apiError == null ? "无法获取更新信息" : apiError);
    }

    public static void checkForUpdate(Context context, boolean manual, CheckCallback callback) {
        Context appContext = context.getApplicationContext();
        EXECUTOR.execute(() -> {
            UpdateInfo info = null;
            String error = null;
            try {
                SharedPreferences prefs = appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
                long now = System.currentTimeMillis();
                long lastAuto = prefs.getLong(PREF_LAST_AUTO_CHECK, 0L);
                if (!manual && prefs.getBoolean(PREF_AUTO_CHECK, true) && lastAuto > 0 && now - lastAuto < CACHE_TTL_MS) {
                    mainHandler().post(() -> callback.onResult(null, null));
                    return;
                }
                String current = currentVersion(appContext);
                List<UpdateInfo> releases = fetchReleases(channel());
                info = selectLatest(releases, current);
                if (manual || prefs.getBoolean(PREF_AUTO_CHECK, true)) {
                    prefs.edit().putLong(PREF_LAST_AUTO_CHECK, now).apply();
                }
            } catch (Exception exc) {
                error = exc.getMessage() == null ? "无法连接更新服务" : exc.getMessage();
            }
            final UpdateInfo result = info;
            final String err = error;
            mainHandler().post(() -> callback.onResult(result, err));
        });
    }

    public static void autoCheckOnLaunch(Activity activity) {
        SharedPreferences prefs = activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        if (!prefs.getBoolean(PREF_AUTO_CHECK, true)) {
            return;
        }
        checkForUpdate(activity, false, (info, error) -> {
            if (activity.isFinishing() || info == null) {
                return;
            }
            AppUpdater.showUpdateDialog(activity, info);
        });
    }
}
