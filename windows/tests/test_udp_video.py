"""Tests for the UDP video transport and TCP fallback (v2.5.9+, version-checked in v2.5.10)."""

from __future__ import annotations

import asyncio
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="landesk_udp_test_"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from landesk_core.client import RemoteClient
from landesk_core.host_server import HostServer
from landesk_core.protocol import DEFAULT_PERMISSIONS
from landesk_core.udp_video import (
    FrameReassembler,
    FrameRing,
    fragment_frame,
    pack_nack,
    parse_bitmap,
    parse_fragment,
    parse_nack,
    retransmit_packets,
)


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


TOKEN = b"udptest1"


class UdpVideoUnitTests(unittest.TestCase):
    def test_fragment_reassembles_out_of_order(self):
        frame = os.urandom(5200)
        packets = fragment_frame(TOKEN, 42, frame, keyframe=True, mtu=1200)
        self.assertGreater(len(packets), 3)
        reassembler = FrameReassembler()
        completed = None
        for packet in reversed(packets):
            fragment = parse_fragment(packet)
            self.assertIsNotNone(fragment)
            self.assertEqual(fragment.seq, 42)
            result = reassembler.add(fragment)
            if result is not None:
                completed = result
        self.assertIsNotNone(completed)
        seq, payload, keyframe = completed
        self.assertEqual(seq, 42)
        self.assertEqual(payload, frame)
        self.assertTrue(keyframe)
        self.assertGreater(reassembler.reorder_events, 0)

    def test_duplicate_chunk_is_ignored(self):
        frame = os.urandom(2000)
        packets = fragment_frame(TOKEN, 1, frame)
        reassembler = FrameReassembler()
        fragment = parse_fragment(packets[0])
        self.assertIsNone(reassembler.add(fragment))
        self.assertIsNone(reassembler.add(fragment))
        self.assertEqual(reassembler.duplicate_chunks, 1)
        completed = None
        for packet in packets[1:]:
            completed = reassembler.add(parse_fragment(packet)) or completed
        self.assertIsNotNone(completed)
        self.assertEqual(completed[1], frame)

    def test_parity_packet_recovers_one_missing_chunk(self):
        frame = os.urandom(5200)
        packets = fragment_frame(TOKEN, 77, frame, fec=True)
        self.assertGreater(len(packets), 4)
        reassembler = FrameReassembler()
        completed = None
        for index, packet in enumerate(packets):
            fragment = parse_fragment(packet)
            if fragment.chunk_idx == 2 and not (fragment.flags & 0x02):
                continue
            result = reassembler.add(fragment)
            if result is not None:
                completed = result
        self.assertIsNotNone(completed, "XOR parity did not repair the missing chunk")
        self.assertEqual(completed[0], 77)
        self.assertEqual(completed[1], frame)

    def test_missing_chunk_nack_and_retransmit(self):
        frame = os.urandom(5000)
        packets = fragment_frame(TOKEN, 9, frame, fec=False)
        reassembler = FrameReassembler()
        for index, packet in enumerate(packets):
            if index == 2:
                continue
            reassembler.add(parse_fragment(packet))
        self.assertEqual(reassembler.missing_chunks(9), [2])
        expired = reassembler.expire(now=time.monotonic() + 1.0, timeout=0.15, grace=0.1)
        self.assertEqual(len(expired), 1)
        seq, keyframe, missing, count, final = expired[0]
        self.assertEqual(seq, 9)
        self.assertFalse(keyframe)
        self.assertEqual(missing, [2])
        self.assertFalse(final)
        self.assertEqual(reassembler.missing_chunks(9), [2])
        nack = pack_nack(TOKEN, seq, missing, count)
        parsed = parse_nack(nack)
        self.assertIsNotNone(parsed)
        token, nack_seq, bitmap = parsed
        self.assertEqual(token, TOKEN)
        self.assertEqual(nack_seq, 9)
        self.assertEqual(parse_bitmap(bitmap, count), [2])
        ring = FrameRing()
        ring.add(9, packets)
        retransmit = retransmit_packets(ring.get(9), [2])
        self.assertEqual(retransmit, [packets[2]])
        self.assertEqual(parse_fragment(retransmit[0]).payload, parse_fragment(packets[2]).payload)

    def test_ring_keeps_recent_frames_only(self):
        ring = FrameRing(max_frames=3)
        for seq in range(6):
            ring.add(seq, [f"p{seq}".encode()])
        self.assertEqual(len(ring), 3)
        self.assertIsNone(ring.get(0))
        self.assertIsNotNone(ring.get(5))


class LoopCapturer:
    max_width = None

    def __init__(self):
        rng = np.random.default_rng(7)
        self.frames = [rng.integers(0, 256, (90, 160, 3), dtype=np.uint8) for _ in range(4)]
        self.index = 0
        self.monitor = 0
        self.target_width = None
        self.watermark = ""
        self.calls = 0

    def set_monitor(self, index):
        self.monitor = index

    def set_target_width(self, width):
        self.target_width = width

    def set_watermark(self, text):
        self.watermark = text

    def capture_raw(self):
        self.calls += 1
        frame = self.frames[self.index % len(self.frames)]
        self.index += 1
        return frame, 160, 90

    def capture(self):
        return b"", 160, 90


class LoopInjector:
    def release_all(self):
        pass

    def set_monitor_rect(self, rect):
        pass


class UdpIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.port = free_port()
        self.server = HostServer(
            {
                "port": self.port,
                "allow_control": True,
                "host_name": "UDP-PC",
                "permissions": dict(DEFAULT_PERMISSIONS),
                "virtual_display": "off",
                "fps": 60,
            },
            injector=LoopInjector(),
            capturer=LoopCapturer(),
            enable_discovery=False,
            bind_host="127.0.0.1",
            receive_root=Path(self.tmpdir.name) / "receive",
        )
        self.server.start()
        self.clients: list[RemoteClient] = []

    async def asyncTearDown(self):
        for client in self.clients:
            try:
                client.disconnect()
            except Exception:
                pass
        self.server.stop()
        self.tmpdir.cleanup()

    async def wait_for(self, condition, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if condition():
                return True
            await asyncio.sleep(0.02)
        return False

    def make_client(self):
        frames = []
        lock = threading.Lock()
        first = threading.Event()

        def on_frame(payload, width, height, seq):
            with lock:
                frames.append((time.monotonic(), seq))
            first.set()

        client = RemoteClient(on_frame=on_frame)
        self.clients.append(client)
        return client, frames, lock, first

    async def test_udp_video_is_negotiated_and_delivers_frames(self):
        client, frames, lock, first = self.make_client()
        info = await asyncio.to_thread(
            client.connect,
            "127.0.0.1",
            self.port,
            "view",
            "UdpViewer",
            5.0,
            60,
            "",
            "",
            False,
            "",
            "h264",
            "high",
            "native",
            "420",
            False,
            0,
            20,
            0,
            False,
            False,
            "auto",
        )
        self.assertEqual(info.get("version"), "2.5.10")
        ok = await self.wait_for(lambda: client.info.get("transport") == "udp", timeout=3.0)
        self.assertTrue(ok, f"UDP not negotiated: {client.info}")
        ok = await asyncio.to_thread(first.wait, 2.0)
        self.assertTrue(ok, "no video frame received over UDP")
        self.assertTrue(await self.wait_for(lambda: any(c.udp_ready for c in self.server._clients.values()), timeout=2.0))
        with lock:
            self.assertGreaterEqual(len(frames), 1)
        self.assertGreater(client.info.get("udp_port") or 0, 0)

    async def test_udp_unavailable_falls_back_to_tcp(self):
        for transport in list(self.server._udp_transports):
            try:
                transport.close()
            except Exception:
                pass
        self.server._udp_transports.clear()
        self.server.udp_port = 0

        client, frames, lock, first = self.make_client()
        await asyncio.to_thread(
            client.connect,
            "127.0.0.1",
            self.port,
            "view",
            "TcpViewer",
            5.0,
            60,
            "",
            "",
            False,
            "",
            "h264",
            "high",
            "native",
            "420",
            False,
            0,
            20,
            0,
            False,
            False,
            "auto",
        )
        ok = await asyncio.to_thread(first.wait, 2.0)
        self.assertTrue(ok, "no TCP fallback frame received")
        self.assertNotEqual(client.info.get("transport"), "udp")
        with lock:
            self.assertGreaterEqual(len(frames), 1)

    async def test_runtime_udp_timeout_switches_to_tcp(self):
        client, frames, lock, first = self.make_client()
        await asyncio.to_thread(
            client.connect,
            "127.0.0.1",
            self.port,
            "view",
            "FallbackViewer",
            5.0,
            60,
            "",
            "",
            False,
            "",
            "h264",
            "high",
            "native",
            "420",
            False,
            0,
            20,
            0,
            False,
            False,
            "auto",
        )
        self.assertTrue(await self.wait_for(lambda: client.info.get("transport") == "udp", timeout=3.0))
        self.assertTrue(await asyncio.to_thread(first.wait, 2.0))
        with lock:
            before = len(frames)
        client._on_udp_datagram = lambda data: None
        client._udp_last_data_at = time.monotonic() - 3.0
        self.assertTrue(await self.wait_for(lambda: client.info.get("transport") == "tcp", timeout=3.0))
        self.assertTrue(
            await self.wait_for(
                lambda: self._frame_count_after(frames, lock, before),
                timeout=3.0,
            ),
            "no frames after TCP fallback",
        )
        self.assertTrue(await self.wait_for(lambda: all(not c.udp_ready for c in self.server._clients.values()), timeout=2.0))

    async def test_udp_loss_is_repaired_by_nack_retransmit(self):
        client, frames, lock, first = self.make_client()
        original = client._on_udp_datagram
        dropped = {"done": False}

        def drop_two_fragments(data):
            if not dropped["done"]:
                fragment = parse_fragment(data)
                if fragment is not None and fragment.chunk_idx in (1, 2) and not (fragment.flags & 0x02):
                    if fragment.chunk_idx == 2:
                        dropped["done"] = True
                    return
            original(data)

        client._on_udp_datagram = drop_two_fragments
        await asyncio.to_thread(
            client.connect,
            "127.0.0.1",
            self.port,
            "view",
            "LossViewer",
            5.0,
            60,
            "",
            "",
            False,
            "",
            "h264",
            "high",
            "native",
            "420",
            False,
            0,
            20,
            0,
            False,
            False,
            "auto",
        )
        self.assertTrue(await self.wait_for(lambda: client._udp_nacks_sent > 0, timeout=3.0))
        self.assertTrue(await asyncio.to_thread(first.wait, 2.0))
        self.assertTrue(
            await self.wait_for(
                lambda: any(c.udp_retransmits > 0 for c in self.server._clients.values()),
                timeout=3.0,
            )
        )
        self.assertTrue(dropped["done"])
        self.assertEqual(client.info.get("transport"), "udp")
        with lock:
            self.assertGreaterEqual(len(frames), 1)

    @staticmethod
    def _frame_count_after(frames, lock, before):
        with lock:
            return len(frames) > before


if __name__ == "__main__":
    unittest.main(verbosity=2)
