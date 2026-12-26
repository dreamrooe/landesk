package com.landesk.remote;

import org.junit.Test;

import java.nio.ByteBuffer;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;

public class ProtocolTest {
    @Test
    public void authResponseMatchesHostAlgorithm() {
        assertEquals("71f79ddc5dba7d98fd09ade46f1d21c8c1ea9965b2acc9b4ccaf41fba8dd808e", Protocol.authResponse("abc", "123456"));
        assertEquals(64, Protocol.authResponse("nonce", "password").length());
    }

    @Test
    public void fpsDefaultsAndOptions() {
        assertEquals(120, Protocol.DEFAULT_FPS);
        assertEquals(7, Protocol.FPS_OPTIONS.length);
        assertEquals(60, Protocol.FPS_OPTIONS[0]);
        assertEquals(240, Protocol.FPS_OPTIONS[6]);
        assertEquals(true, Protocol.isValidFps(120));
        assertEquals(false, Protocol.isValidFps(59));
        assertEquals(false, Protocol.isValidFps(0));
    }

    @Test
    public void parseFrameAcceptsValidHeader() {
        byte[] jpeg = new byte[]{(byte) 0xFF, (byte) 0xD8, 1, 2, 3, (byte) 0xFF, (byte) 0xD9};
        ByteBuffer buffer = ByteBuffer.allocate(Protocol.FRAME_HEADER_SIZE + jpeg.length);
        buffer.put((byte) 'L').put((byte) 'D').put((byte) 'F').put((byte) '1');
        buffer.putInt(42).putInt(1600).putInt(900).putInt(jpeg.length).put(jpeg);
        Protocol.FrameHeader header = Protocol.parseFrame(buffer.array());
        assertNotNull(header);
        assertEquals(42, header.seq);
        assertEquals(1600, header.width);
        assertEquals(900, header.height);
        assertEquals(Protocol.FRAME_HEADER_SIZE, header.jpegOffset);
        assertEquals(jpeg.length, header.jpegLength);
    }

    @Test
    public void parseVideoFrameAcceptsH264Header() {
        byte[] payload = new byte[]{0, 0, 0, 1, 0x65, 1, 2, 3};
        ByteBuffer buffer = ByteBuffer.allocate(Protocol.FRAME_HEADER_SIZE + payload.length);
        buffer.put((byte) 'L').put((byte) 'D').put((byte) 'H').put((byte) '1');
        buffer.putInt(7).putInt(1920).putInt(1080).putInt(payload.length).put(payload);
        Protocol.FrameHeader header = Protocol.parseVideoFrame(buffer.array());
        assertNotNull(header);
        assertEquals("h264", header.codec);
        assertEquals(7, header.seq);
        assertEquals(1920, header.width);
        assertEquals(1080, header.height);
        assertEquals(Protocol.FRAME_HEADER_SIZE, header.jpegOffset);
        assertEquals(payload.length, header.jpegLength);
        assertNull(Protocol.parseFrame(buffer.array()));
    }

    @Test
    public void packFileChunkMatchesHostFormat() {
        byte[] data = new byte[]{1, 2, 3, 4, 5};
        byte[] packed = Protocol.packFileChunk(0x01020304, data, 1, 3);
        assertEquals(Protocol.FILE_CHUNK_HEADER_SIZE + 3, packed.length);
        assertEquals('L', packed[0]);
        assertEquals('D', packed[1]);
        assertEquals('F', packed[2]);
        assertEquals('F', packed[3]);
        assertEquals(1, packed[4]);
        assertEquals(2, packed[5]);
        assertEquals(3, packed[6]);
        assertEquals(4, packed[7]);
        assertEquals(2, packed[8]);
        assertEquals(3, packed[9]);
        assertEquals(4, packed[10]);
        Protocol.FileChunk chunk = Protocol.parseFileChunk(packed);
        assertNotNull(chunk);
        assertEquals(0x01020304, chunk.transferId);
        assertEquals(Protocol.FILE_CHUNK_HEADER_SIZE, chunk.dataOffset);
        assertEquals(3, chunk.dataLength);
        assertNull(Protocol.parseFileChunk(new byte[4]));
        byte[] badMagic = packed.clone();
        badMagic[0] = 'X';
        assertNull(Protocol.parseFileChunk(badMagic));
    }

    @Test
    public void parseFrameRejectsInvalidData() {
        assertNull(Protocol.parseFrame(null));
        assertNull(Protocol.parseFrame(new byte[10]));
        byte[] badMagic = new byte[Protocol.FRAME_HEADER_SIZE];
        badMagic[0] = 'X';
        assertNull(Protocol.parseFrame(badMagic));
        ByteBuffer buffer = ByteBuffer.allocate(Protocol.FRAME_HEADER_SIZE);
        buffer.put((byte) 'L').put((byte) 'D').put((byte) 'F').put((byte) '1');
        buffer.putInt(1).putInt(1600).putInt(900).putInt(9999);
        assertNull(Protocol.parseFrame(buffer.array()));
    }
}
