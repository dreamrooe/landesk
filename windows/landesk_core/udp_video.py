"""Low-latency UDP video transport for LanDesk.

The reliable WebSocket connection stays in charge of authentication, input,
clipboard, files and session messages.  Video frames are fragmented into
MTU-sized UDP datagrams, reassembled by frame sequence, and recovered with
NACK retransmission from a short per-client ring buffer.  Missing frames (or
missing reference frames) fall back to the existing keyframe request path.
"""

from __future__ import annotations

import collections
import math
import struct
import time
from dataclasses import dataclass
from typing import Iterable, Optional

UDP_VIDEO_MAGIC = b"LDU1"
UDP_HELLO_MAGIC = b"LDH0"
UDP_ACK_MAGIC = b"LDA0"
UDP_NACK_MAGIC = b"LDN0"
UDP_PING_MAGIC = b"LDP0"
UDP_PONG_MAGIC = b"LDP1"
UDP_KEYFRAME_MAGIC = b"LDK0"

UDP_TOKEN_SIZE = 8
UDP_MTU = 1200
UDP_MAX_CHUNKS = 8192
UDP_HEADER = struct.Struct("!4s8sIHHB")
UDP_CONTROL_HEADER = struct.Struct("!4s8s")
UDP_PING_HEADER = struct.Struct("!4s8sd")
UDP_NACK_HEADER = struct.Struct("!4s8sI")
UDP_DEFAULT_PORT_OFFSET = 3

UDP_FLAG_KEYFRAME = 0x01
UDP_FLAG_PARITY = 0x02


@dataclass
class UdpFragment:
    token: bytes
    seq: int
    chunk_idx: int
    chunk_count: int
    flags: int
    payload: bytes

    @property
    def keyframe(self) -> bool:
        return bool(self.flags & UDP_FLAG_KEYFRAME)


def max_fragment_payload(mtu: int = UDP_MTU) -> int:
    size = int(mtu) - UDP_HEADER.size
    if size < 64:
        raise ValueError("MTU too small for UDP video header")
    return size


def fragment_frame(
    token: bytes,
    seq: int,
    frame: bytes,
    *,
    keyframe: bool = False,
    mtu: int = UDP_MTU,
    fec: bool = True,
) -> list[bytes]:
    """Split one encoded video frame into UDP datagrams.

    Frames with four or more chunks also get a single XOR parity packet that
    can repair one missing chunk immediately (without waiting for NACK).
    """
    if len(token) != UDP_TOKEN_SIZE:
        raise ValueError("UDP token must be 8 bytes")
    payload_size = max_fragment_payload(mtu) - 4
    if payload_size < 64:
        raise ValueError("MTU too small for UDP video header")
    count = max(1, math.ceil(len(frame) / payload_size)) if frame else 0
    if count > UDP_MAX_CHUNKS:
        raise ValueError("video frame is too large for UDP fragmentation")
    flags = UDP_FLAG_KEYFRAME if keyframe else 0
    packets = []
    chunks = []
    for index in range(count):
        chunk = frame[index * payload_size:(index + 1) * payload_size]
        chunks.append(chunk)
        packets.append(
            UDP_HEADER.pack(
                UDP_VIDEO_MAGIC,
                token,
                int(seq) & 0xFFFFFFFF,
                index,
                count,
                flags,
            )
            + chunk
        )
    if fec and count >= 4:
        xor = bytearray(payload_size)
        for chunk in chunks:
            for offset, value in enumerate(chunk):
                xor[offset] ^= value
        parity = struct.pack("!I", len(frame)) + bytes(xor)
        packets.append(
            UDP_HEADER.pack(
                UDP_VIDEO_MAGIC,
                token,
                int(seq) & 0xFFFFFFFF,
                count,
                count,
                flags | UDP_FLAG_PARITY,
            )
            + parity
        )
    return packets


def parse_fragment(data: bytes) -> Optional[UdpFragment]:
    if len(data) < UDP_HEADER.size:
        return None
    magic, token, seq, idx, count, flags = UDP_HEADER.unpack_from(data, 0)
    if magic != UDP_VIDEO_MAGIC:
        return None
    if count <= 0 or count > UDP_MAX_CHUNKS:
        return None
    if flags & UDP_FLAG_PARITY:
        if idx != count:
            return None
    elif idx >= count:
        return None
    return UdpFragment(token, seq, idx, count, flags, data[UDP_HEADER.size:])


def pack_hello(token: bytes) -> bytes:
    return UDP_CONTROL_HEADER.pack(UDP_HELLO_MAGIC, token)


def pack_ack(token: bytes) -> bytes:
    return UDP_CONTROL_HEADER.pack(UDP_ACK_MAGIC, token)


def pack_keyframe_request(token: bytes) -> bytes:
    return UDP_CONTROL_HEADER.pack(UDP_KEYFRAME_MAGIC, token)


def pack_ping(token: bytes, timestamp: float) -> bytes:
    return UDP_PING_HEADER.pack(UDP_PING_MAGIC, token, float(timestamp))


def pack_pong(token: bytes, timestamp: float) -> bytes:
    return UDP_PING_HEADER.pack(UDP_PONG_MAGIC, token, float(timestamp))


def parse_ping(data: bytes, magic: bytes = UDP_PING_MAGIC) -> Optional[tuple[bytes, float]]:
    if len(data) != UDP_PING_HEADER.size:
        return None
    got_magic, token, timestamp = UDP_PING_HEADER.unpack_from(data, 0)
    if got_magic != magic:
        return None
    return token, timestamp


def pack_nack(token: bytes, seq: int, missing: Iterable[int], chunk_count: int) -> bytes:
    """Pack a compact missing-chunk bitmap for one frame."""
    bitmap = bytearray(max(0, (int(chunk_count) + 7) // 8))
    for index in missing:
        index = int(index)
        if 0 <= index < int(chunk_count):
            bitmap[index // 8] |= 1 << (index % 8)
    bitmap = bytes(bitmap)
    while bitmap and bitmap[-1] == 0:
        bitmap = bitmap[:-1]
    return UDP_NACK_HEADER.pack(UDP_NACK_MAGIC, token, int(seq) & 0xFFFFFFFF) + bitmap


def parse_nack(data: bytes) -> Optional[tuple[bytes, int, bytes]]:
    if len(data) < UDP_NACK_HEADER.size:
        return None
    magic, token, seq = UDP_NACK_HEADER.unpack_from(data, 0)
    if magic != UDP_NACK_MAGIC:
        return None
    return token, seq, data[UDP_NACK_HEADER.size:]


def parse_bitmap(bitmap: bytes, chunk_count: int) -> list[int]:
    missing = []
    for index in range(min(int(chunk_count), len(bitmap) * 8)):
        if bitmap[index // 8] & (1 << (index % 8)):
            missing.append(index)
    return missing


@dataclass
class _FrameSlot:
    count: int
    keyframe: bool
    created: float
    chunks: dict[int, bytes]
    total_bytes: int = 0
    nacked: bool = False
    nack_at: float = 0.0
    parity: Optional[bytes] = None


class FrameReassembler:
    """Reassemble out-of-order UDP fragments into complete video frames."""

    def __init__(self, max_incomplete: int = 32, max_bytes: int = 16 * 1024 * 1024):
        self._slots: dict[int, _FrameSlot] = {}
        self._completed: set[int] = set()
        self._completed_order: collections.deque = collections.deque()
        self._order: collections.deque = collections.deque()
        self.max_incomplete = max(1, int(max_incomplete))
        self.max_bytes = max(1024 * 1024, int(max_bytes))
        self.reorder_events = 0
        self.duplicate_chunks = 0
        self.expired_frames = 0

    def clear(self) -> None:
        self._slots.clear()
        self._order.clear()

    def _remember_completed(self, seq: int) -> None:
        self._completed.add(seq)
        self._completed_order.append(seq)
        while len(self._completed_order) > 512:
            old = self._completed_order.popleft()
            self._completed.discard(old)

    def _drop_slot(self, seq: int) -> None:
        self._slots.pop(seq, None)
        try:
            self._order.remove(seq)
        except ValueError:
            pass

    def _enforce_limits(self, keep_seq: Optional[int] = None) -> None:
        while len(self._slots) > self.max_incomplete:
            oldest = next((item for item in self._order if item != keep_seq), None)
            if oldest is None:
                break
            self._drop_slot(oldest)
        total = sum(slot.total_bytes for slot in self._slots.values())
        while total > self.max_bytes and len(self._slots) > 1:
            oldest = next((item for item in self._order if item != keep_seq), None)
            if oldest is None:
                break
            total -= self._slots[oldest].total_bytes
            self._drop_slot(oldest)

    def _complete_slot(self, seq: int, slot: _FrameSlot) -> tuple[int, bytes, bool]:
        payload = b"".join(slot.chunks[i] for i in range(slot.count))
        keyframe = bool(slot.keyframe)
        self._drop_slot(seq)
        self._remember_completed(seq)
        return seq, payload, keyframe

    def _recover_parity(self, slot: _FrameSlot) -> bool:
        if slot.parity is None or len(slot.parity) < 4:
            return False
        missing = [index for index in range(slot.count) if index not in slot.chunks]
        if len(missing) != 1:
            return False
        frame_len = int.from_bytes(slot.parity[:4], "big")
        xor = bytearray(slot.parity[4:])
        present_bytes = 0
        for chunk in slot.chunks.values():
            present_bytes += len(chunk)
            for offset, value in enumerate(chunk):
                if offset < len(xor):
                    xor[offset] ^= value
        missing_len = frame_len - present_bytes
        if missing_len < 0 or missing_len > len(xor):
            return False
        recovered = bytes(xor[:missing_len])
        slot.chunks[missing[0]] = recovered
        slot.total_bytes += len(recovered)
        return True

    def add(self, fragment: UdpFragment, now: Optional[float] = None) -> Optional[tuple[int, bytes, bool]]:
        """Add one fragment. Returns (seq, payload, keyframe) when a frame completes."""
        seq = int(fragment.seq) & 0xFFFFFFFF
        if seq in self._completed:
            return None
        is_parity = bool(fragment.flags & UDP_FLAG_PARITY)
        slot = self._slots.get(seq)
        if slot is None:
            if fragment.chunk_count <= 0:
                return None
            if not is_parity and fragment.chunk_idx >= fragment.chunk_count:
                return None
            slot = _FrameSlot(
                count=int(fragment.chunk_count),
                keyframe=bool(fragment.keyframe),
                created=time.monotonic() if now is None else now,
                chunks={},
            )
            self._slots[seq] = slot
            self._order.append(seq)
            self._enforce_limits(keep_seq=seq)
        elif fragment.chunk_count != slot.count:
            return None
        if is_parity:
            slot.parity = fragment.payload
            slot.total_bytes += len(fragment.payload)
            if self._recover_parity(slot):
                return self._complete_slot(seq, slot)
            return None
        if fragment.chunk_idx in slot.chunks:
            self.duplicate_chunks += 1
            if fragment.payload != slot.chunks[fragment.chunk_idx]:
                slot.chunks[fragment.chunk_idx] = fragment.payload
            return None
        if slot.chunks:
            expected = 0
            while expected in slot.chunks:
                expected += 1
            if fragment.chunk_idx > expected:
                self.reorder_events += 1
        slot.chunks[fragment.chunk_idx] = fragment.payload
        slot.total_bytes += len(fragment.payload)
        slot.keyframe = slot.keyframe or bool(fragment.keyframe)
        if len(slot.chunks) >= slot.count:
            return self._complete_slot(seq, slot)
        if len(slot.chunks) == slot.count - 1 and slot.parity is not None:
            if self._recover_parity(slot):
                return self._complete_slot(seq, slot)
        return None

    def missing_chunks(self, seq: int) -> list[int]:
        slot = self._slots.get(int(seq) & 0xFFFFFFFF)
        if slot is None:
            return []
        return [index for index in range(slot.count) if index not in slot.chunks]

    def chunk_count(self, seq: int) -> int:
        slot = self._slots.get(int(seq) & 0xFFFFFFFF)
        return slot.count if slot is not None else 0

    def pending_seqs(self) -> list[int]:
        return list(self._order)

    def expire(
        self,
        now: Optional[float] = None,
        timeout: float = 0.12,
        grace: float = 0.12,
    ) -> list[tuple[int, bool, list[int], int, bool]]:
        """Return frames needing NACK and frames that stayed incomplete.

        The first timeout keeps the slot alive so retransmitted chunks can
        complete it.  Only a second timeout drops the slot (``final=True``).
        Each tuple is (seq, keyframe, missing, chunk_count, final).
        """
        now = time.monotonic() if now is None else now
        events = []
        for seq in list(self._order):
            slot = self._slots.get(seq)
            if slot is None:
                continue
            if not slot.nacked:
                if now - slot.created < timeout:
                    continue
                missing = [index for index in range(slot.count) if index not in slot.chunks]
                slot.nacked = True
                slot.nack_at = now
                events.append((seq, bool(slot.keyframe), missing, slot.count, False))
                continue
            if now - slot.nack_at < grace:
                continue
            missing = [index for index in range(slot.count) if index not in slot.chunks]
            events.append((seq, bool(slot.keyframe), missing, slot.count, True))
            self._drop_slot(seq)
            self.expired_frames += 1
        return events

    def pending_bytes(self) -> int:
        return sum(slot.total_bytes for slot in self._slots.values())


class FrameRing:
    """Short ring buffer of recently sent fragments for NACK retransmission."""

    def __init__(self, max_frames: int = 32, max_bytes: int = 16 * 1024 * 1024):
        self.max_frames = max(1, int(max_frames))
        self.max_bytes = max(1024 * 1024, int(max_bytes))
        self._frames: dict[int, list[bytes]] = {}
        self._order: collections.deque = collections.deque()
        self._bytes = 0

    def clear(self) -> None:
        self._frames.clear()
        self._order.clear()
        self._bytes = 0

    def add(self, seq: int, packets: list[bytes]) -> None:
        seq = int(seq) & 0xFFFFFFFF
        if not packets:
            return
        existing = self._frames.get(seq)
        if existing is not None:
            self._bytes -= sum(len(item) for item in existing)
        else:
            self._order.append(seq)
        self._frames[seq] = list(packets)
        self._bytes += sum(len(item) for item in packets)
        while len(self._order) > self.max_frames or self._bytes > self.max_bytes:
            if len(self._order) <= 1:
                break
            old = self._order.popleft()
            old_packets = self._frames.pop(old, None)
            if old_packets:
                self._bytes -= sum(len(item) for item in old_packets)

    def get(self, seq: int) -> Optional[list[bytes]]:
        return self._frames.get(int(seq) & 0xFFFFFFFF)

    def discard(self, seq: int) -> None:
        seq = int(seq) & 0xFFFFFFFF
        packets = self._frames.pop(seq, None)
        if packets:
            self._bytes -= sum(len(item) for item in packets)
            try:
                self._order.remove(seq)
            except ValueError:
                pass

    def __len__(self) -> int:
        return len(self._frames)


def retransmit_packets(packets: list[bytes], missing: list[int], max_packets: int = 128) -> list[bytes]:
    """Select fragment packets to retransmit for a NACK bitmap."""
    if not packets:
        return []
    header_size = UDP_HEADER.size
    selected = []
    for index in missing:
        if index < 0 or index >= len(packets):
            continue
        packet = packets[index]
        if len(packet) > header_size:
            selected.append(packet)
        if len(selected) >= max_packets:
            break
    return selected
