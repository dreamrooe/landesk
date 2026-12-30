package com.landesk.remote;

import android.content.Context;
import android.net.wifi.WifiManager;

import org.json.JSONObject;

import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** Broadcast discovery of LanDesk hosts on the local network. */
public final class Discovery {
    private Discovery() {
    }

    public static final class Host {
        public String name = "Windows-PC";
        public String ip = "";
        public int port = Protocol.DEFAULT_PORT;
        public int screenW;
        public int screenH;
        public boolean allowControl = true;
        public String version = "";
    }

    public static List<Host> discover(Context context, int timeoutMs) {
        WifiManager.MulticastLock lock = null;
        try {
            WifiManager wifi = (WifiManager) context.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wifi != null) {
                lock = wifi.createMulticastLock("landesk_discovery");
                lock.setReferenceCounted(false);
                lock.acquire();
            }
        } catch (Exception ignored) {
        }

        Map<String, Host> found = new LinkedHashMap<>();
        DatagramSocket socket = null;
        try {
            socket = new DatagramSocket();
            socket.setBroadcast(true);
            socket.setSoTimeout(200);
            byte[] probe = Protocol.DISCOVERY_MAGIC.getBytes(StandardCharsets.US_ASCII);
            List<InetAddress> targets = new ArrayList<>();
            for (String target : broadcastTargets()) {
                try {
                    targets.add(InetAddress.getByName(target));
                } catch (Exception ignored) {
                }
            }
            long deadline = System.currentTimeMillis() + Math.max(300, timeoutMs);
            long nextProbe = 0L;
            byte[] buffer = new byte[4096];
            while (System.currentTimeMillis() < deadline) {
                long now = System.currentTimeMillis();
                if (now >= nextProbe) {
                    for (InetAddress target : targets) {
                        try {
                            socket.send(new DatagramPacket(probe, probe.length, target, Protocol.DISCOVERY_PORT));
                        } catch (Exception ignored) {
                        }
                    }
                    nextProbe = now + 400L;
                }
                DatagramPacket packet = new DatagramPacket(buffer, buffer.length);
                try {
                    socket.receive(packet);
                } catch (SocketTimeoutException e) {
                    continue;
                } catch (IOException e) {
                    break;
                }
                String text = new String(packet.getData(), packet.getOffset(), packet.getLength(), StandardCharsets.UTF_8);
                Host host = parseHost(text, packet.getAddress());
                if (host != null) {
                    found.put(host.ip + ":" + host.port, host);
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (socket != null) {
                socket.close();
            }
            if (lock != null) {
                try {
                    lock.release();
                } catch (Exception ignored) {
                }
            }
        }
        List<Host> hosts = new ArrayList<>(found.values());
        Collections.sort(hosts, new Comparator<Host>() {
            @Override
            public int compare(Host a, Host b) {
                int cmp = a.name.toLowerCase(Locale.ROOT).compareTo(b.name.toLowerCase(Locale.ROOT));
                return cmp != 0 ? cmp : a.ip.compareTo(b.ip);
            }
        });
        return hosts;
    }

    private static Host parseHost(String text, InetAddress address) {
        try {
            JSONObject json = new JSONObject(text);
            if (!Protocol.DISCOVERY_MAGIC.equals(json.optString("magic", ""))) {
                return null;
            }
            int port = json.optInt("port", -1);
            if (port < 1 || port > 65535) {
                return null;
            }
            Host host = new Host();
            host.name = json.optString("name", "Windows-PC");
            host.ip = address.getHostAddress();
            host.port = port;
            host.screenW = json.optInt("screen_w", 0);
            host.screenH = json.optInt("screen_h", 0);
            host.allowControl = json.optBoolean("allow_control", true);
            host.version = json.optString("version", "");
            return host;
        } catch (Exception e) {
            return null;
        }
    }

    private static Set<String> broadcastTargets() {
        Set<String> targets = new LinkedHashSet<>();
        targets.add("255.255.255.255");
        try {
            Enumeration<NetworkInterface> interfaces = NetworkInterface.getNetworkInterfaces();
            while (interfaces != null && interfaces.hasMoreElements()) {
                NetworkInterface nif = interfaces.nextElement();
                if (!nif.isUp() || nif.isLoopback()) {
                    continue;
                }
                for (InterfaceAddress address : nif.getInterfaceAddresses()) {
                    if (address.getAddress() instanceof Inet4Address && address.getBroadcast() != null) {
                        targets.add(address.getBroadcast().getHostAddress());
                    }
                }
            }
        } catch (SocketException ignored) {
        }
        return targets;
    }
}
