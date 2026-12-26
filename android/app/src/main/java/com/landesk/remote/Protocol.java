package com.landesk.remote;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** Wire protocol constants and helpers shared with the Windows host. */
public final class Protocol {
    public static final int DEFAULT_PORT = 8765;
    public static final int DEFAULT_FPS = 120;
    public static final int[] FPS_OPTIONS = new int[]{60, 90, 120, 144, 165, 180, 240};
    public static final int DISCOVERY_PORT = 8766;
    public static final String DISCOVERY_MAGIC = "LANDESK_DISCOVER_V1";
    public static final String APP_NAME = "LanDesk";
    public static final String VERSION = "2.0.0";
    public static final int FRAME_HEADER_SIZE = 20;
    public static final int MAX_FRAME_SIZE = 8 * 1024 * 1024;
    private static final byte[] FRAME_MAGIC = new byte[]{'L', 'D', 'F', '1'};
    private static final byte[] H264_FRAME_MAGIC = new byte[]{'L', 'D', 'H', '1'};
    public static final int FILE_CHUNK_HEADER_SIZE = 8;
    public static final int FILE_CHUNK_SIZE = 64 * 1024;
    private static final byte[] FILE_CHUNK_MAGIC = new byte[]{'L', 'D', 'F', 'F'};

    private Protocol() {
    }

    public static boolean isValidFps(int fps) {
        for (int option : FPS_OPTIONS) {
            if (option == fps) {
                return true;
            }
        }
        return false;
    }

    public static String sha256Hex(String value) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] bytes = digest.digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder(bytes.length * 2);
            for (byte b : bytes) {
                sb.append(Character.forDigit((b >> 4) & 0xF, 16));
                sb.append(Character.forDigit(b & 0xF, 16));
            }
            return sb.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    public static String authResponse(String nonce, String password) {
        return sha256Hex(nonce + ":" + password);
    }

    public static FrameHeader parseFrame(byte[] data) {
        FrameHeader header = parseVideoFrame(data);
        if (header == null || !"jpeg".equals(header.codec)) {
            return null;
        }
        return header;
    }

    public static FrameHeader parseVideoFrame(byte[] data) {
        if (data == null || data.length < FRAME_HEADER_SIZE) {
            return null;
        }
        String codec;
        if (matches(data, FRAME_MAGIC)) {
            codec = "jpeg";
        } else if (matches(data, H264_FRAME_MAGIC)) {
            codec = "h264";
        } else {
            return null;
        }
        int seq = readInt(data, 4);
        int width = readInt(data, 8);
        int height = readInt(data, 12);
        int payloadLength = readInt(data, 16);
        if (width <= 0 || height <= 0 || width > 16384 || height > 16384) {
            return null;
        }
        if (payloadLength <= 0 || payloadLength > MAX_FRAME_SIZE || FRAME_HEADER_SIZE + payloadLength > data.length) {
            return null;
        }
        return new FrameHeader(codec, seq, width, height, FRAME_HEADER_SIZE, payloadLength);
    }

    private static boolean matches(byte[] data, byte[] magic) {
        for (int i = 0; i < magic.length; i++) {
            if (data[i] != magic[i]) {
                return false;
            }
        }
        return true;
    }

    private static int readInt(byte[] data, int offset) {
        return ((data[offset] & 0xFF) << 24)
                | ((data[offset + 1] & 0xFF) << 16)
                | ((data[offset + 2] & 0xFF) << 8)
                | (data[offset + 3] & 0xFF);
    }

    public static byte[] packFileChunk(int transferId, byte[] data, int offset, int length) {
        byte[] packed = new byte[FILE_CHUNK_HEADER_SIZE + length];
        System.arraycopy(FILE_CHUNK_MAGIC, 0, packed, 0, FILE_CHUNK_MAGIC.length);
        packed[4] = (byte) ((transferId >>> 24) & 0xFF);
        packed[5] = (byte) ((transferId >>> 16) & 0xFF);
        packed[6] = (byte) ((transferId >>> 8) & 0xFF);
        packed[7] = (byte) (transferId & 0xFF);
        System.arraycopy(data, offset, packed, FILE_CHUNK_HEADER_SIZE, length);
        return packed;
    }

    public static FileChunk parseFileChunk(byte[] data) {
        if (data == null || data.length < FILE_CHUNK_HEADER_SIZE) {
            return null;
        }
        for (int i = 0; i < FILE_CHUNK_MAGIC.length; i++) {
            if (data[i] != FILE_CHUNK_MAGIC[i]) {
                return null;
            }
        }
        int transferId = readInt(data, 4);
        return new FileChunk(transferId, FILE_CHUNK_HEADER_SIZE, data.length - FILE_CHUNK_HEADER_SIZE);
    }

    public static final class FileChunk {
        public final int transferId;
        public final int dataOffset;
        public final int dataLength;

        public FileChunk(int transferId, int dataOffset, int dataLength) {
            this.transferId = transferId;
            this.dataOffset = dataOffset;
            this.dataLength = dataLength;
        }
    }

    public static final class FrameHeader {
        public final String codec;
        public final int seq;
        public final int width;
        public final int height;
        public final int jpegOffset;
        public final int jpegLength;

        public FrameHeader(String codec, int seq, int width, int height, int jpegOffset, int jpegLength) {
            this.codec = codec;
            this.seq = seq;
            this.width = width;
            this.height = height;
            this.jpegOffset = jpegOffset;
            this.jpegLength = jpegLength;
        }
    }
}
