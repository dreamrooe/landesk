"""Low-latency Opus audio capture/playback for LanDesk."""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

try:
    import av
except Exception:  # pragma: no cover
    av = None

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None

try:
    import soundcard as sc
except Exception:  # pragma: no cover
    sc = None


AUDIO_AVAILABLE = av is not None and np is not None and sc is not None


class OpusEncoder:
    def __init__(self, sample_rate: int = 48000, channels: int = 2, bitrate: int = 64000):
        if not AUDIO_AVAILABLE:
            raise RuntimeError("audio dependencies are not available")
        self.sample_rate = int(sample_rate)
        self.channels = max(1, min(2, int(channels)))
        self.bitrate = max(16000, min(192000, int(bitrate)))
        self._ctx = av.CodecContext.create("libopus", "w")
        self._ctx.sample_rate = self.sample_rate
        self._ctx.layout = "stereo" if self.channels == 2 else "mono"
        self._ctx.format = "s16"
        self._ctx.bit_rate = self.bitrate
        self._ctx.open()
        self._pts = 0
        self._lock = threading.Lock()

    def encode(self, samples: "np.ndarray") -> bytes:
        with self._lock:
            array = np.asarray(samples)
            if array.ndim == 1:
                array = array.reshape(-1, 1)
            if array.shape[1] != self.channels:
                if self.channels == 2 and array.shape[1] == 1:
                    array = np.repeat(array, 2, axis=1)
                else:
                    array = array[:, :self.channels]
            packed = np.ascontiguousarray(array.astype(np.int16).reshape(1, -1))
            frame = av.AudioFrame.from_ndarray(packed, format="s16", layout="stereo" if self.channels == 2 else "mono")
            frame.sample_rate = self.sample_rate
            frame.pts = self._pts
            self._pts += array.shape[0]
            packets = self._ctx.encode(frame)
            return b"".join(bytes(packet) for packet in packets)


class OpusDecoder:
    def __init__(self):
        if not AUDIO_AVAILABLE:
            raise RuntimeError("audio dependencies are not available")
        self._ctx = av.CodecContext.create("libopus", "r")
        self._ctx.open()
        self._lock = threading.Lock()

    def decode(self, payload: bytes):
        if not payload:
            return None
        with self._lock:
            try:
                frames = self._ctx.decode(av.Packet(payload))
            except Exception:
                try:
                    self._ctx = av.CodecContext.create("libopus", "r")
                    self._ctx.open()
                    frames = self._ctx.decode(av.Packet(payload))
                except Exception:
                    return None
            if not frames:
                return None
            try:
                return frames[0].to_ndarray()
            except Exception:
                return None


class AudioCaptureWorker:
    """Captures system loopback (or microphone) and emits Opus packets."""

    def __init__(self, on_packet: Callable[[bytes, int, int], None], loopback: bool = True, bitrate: int = 64000):
        self.on_packet = on_packet
        self.loopback = bool(loopback)
        self.bitrate = bitrate
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._encoder: Optional[OpusEncoder] = None
        self._error: Optional[str] = None
        self._seq = 0

    @property
    def error(self) -> Optional[str]:
        return self._error

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="LanDeskAudio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None

    def _open_device(self):
        if not AUDIO_AVAILABLE:
            raise RuntimeError("audio dependencies are not available")
        if self.loopback:
            speaker = sc.default_speaker()
            if speaker is None:
                raise RuntimeError("no default speaker")
            return sc.get_microphone(id=str(speaker.name), include_loopback=True)
        microphone = sc.default_microphone()
        if microphone is None:
            raise RuntimeError("no default microphone")
        return microphone

    def _run(self) -> None:
        try:
            device = self._open_device()
            self._encoder = OpusEncoder(48000, 2, self.bitrate)
            block = 960
            with device.recorder(samplerate=48000, channels=2, blocksize=block) as recorder:
                while not self._stop.is_set():
                    data = recorder.record(numframes=block)
                    if data is None or len(data) == 0:
                        continue
                    samples = (np.clip(data, -1.0, 1.0) * 32767.0).astype(np.int16)
                    payload = self._encoder.encode(samples)
                    if payload:
                        self._seq = (self._seq + 1) & 0xFFFFFFFF
                        try:
                            self.on_packet(payload, 48000, 2)
                        except Exception:
                            pass
        except Exception as exc:
            self._error = str(exc)


class AudioPlayer:
    """Plays decoded Opus packets through the default speaker."""

    def __init__(self):
        self._decoder: Optional[OpusDecoder] = None
        self._speaker = None
        self._lock = threading.Lock()
        self._error: Optional[str] = None

    def play(self, payload: bytes) -> None:
        if not AUDIO_AVAILABLE:
            return
        try:
            with self._lock:
                if self._decoder is None:
                    self._decoder = OpusDecoder()
                if self._speaker is None:
                    self._speaker = sc.default_speaker()
                samples = self._decoder.decode(payload)
                if samples is None or self._speaker is None:
                    return
                array = np.asarray(samples)
                if array.ndim == 2 and array.shape[0] == 1:
                    array = array.reshape(-1)
                if array.ndim == 1:
                    if array.size % 2 == 0:
                        array = array.reshape(-1, 2)
                    else:
                        array = array.reshape(-1, 1)
                if array.shape[1] == 1:
                    array = np.repeat(array, 2, axis=1)
                array = np.ascontiguousarray(array[:, :2].astype(np.float32) / 32768.0)
                self._speaker.play(array, samplerate=48000)
        except Exception as exc:
            self._error = str(exc)

    def close(self) -> None:
        with self._lock:
            self._speaker = None
            self._decoder = None


class MicCaptureWorker(AudioCaptureWorker):
    def __init__(self, on_packet: Callable[[bytes, int, int], None], bitrate: int = 48000):
        super().__init__(on_packet, loopback=False, bitrate=bitrate)
