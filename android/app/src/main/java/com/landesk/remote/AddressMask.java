package com.landesk.remote;

import java.net.InetAddress;
import java.util.Locale;

/** Address display masking: IPv4 shows only the last octet, IPv6 is fully hidden. */
public final class AddressMask {
    private AddressMask() {}

    public static String maskIp(String value) {
        String text = value == null ? "" : value.trim();
        if (text.isEmpty()) return text;
        String bare = text;
        int percent = bare.indexOf('%');
        if (percent >= 0) bare = bare.substring(0, percent);
        try {
            InetAddress addr = InetAddress.getByName(bare);
            byte[] bytes = addr.getAddress();
            if (bytes.length == 16) return "••••:••••:••••:••••";
            if (bytes.length == 4) {
                return "•••.•••.•••." + (bytes[3] & 0xFF);
            }
        } catch (Exception ignored) {
        }
        return text;
    }

    public static String maskHostPort(String host, int port) {
        String text = host == null ? "" : host.trim();
        if (text.isEmpty()) return text;
        if (text.startsWith("[")) {
            int end = text.indexOf(']');
            if (end > 0) {
                return "[" + maskIp(text.substring(1, end)) + "]" + text.substring(end + 1);
            }
        }
        int colons = 0;
        for (int i = 0; i < text.length(); i++) if (text.charAt(i) == ':') colons++;
        if (colons > 1) return port > 0 ? "[" + maskIp(text) + "]:" + port : maskIp(text);
        if (colons == 1) {
            int idx = text.lastIndexOf(':');
            String tail = text.substring(idx + 1);
            if (!tail.isEmpty() && tail.chars().allMatch(Character::isDigit)) {
                return maskIp(text.substring(0, idx)) + ":" + tail;
            }
            return maskIp(text);
        }
        if (port > 0) return maskIp(text) + ":" + port;
        return maskIp(text);
    }

    public static String formatHostPort(String host, int port) {
        String text = host == null ? "" : host.trim();
        if (text.contains(":") && !text.startsWith("[")) text = "[" + text + "]";
        return port > 0 ? text + ":" + port : text;
    }
}
