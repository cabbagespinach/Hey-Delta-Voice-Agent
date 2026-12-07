"""Shared audio helpers for the Pi test scripts: mic/WAV frame sources, loudness, CPU stats."""

import asyncio
import math
import os
import sys
import time
import wave
from collections.abc import AsyncIterator

import numpy as np

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512  # Silero needs 512 samples per inference at 16 kHz (32 ms)
FRAME_SECS = FRAME_SAMPLES / SAMPLE_RATE
FRAME_BYTES = FRAME_SAMPLES * 2


def dbfs(samples: np.ndarray) -> float:
    """RMS level of int16 samples in dBFS (0 = full scale)."""
    if samples.size == 0:
        return -math.inf
    rms = math.sqrt(np.mean(samples.astype(np.float64) ** 2)) / 32768.0
    return 20 * math.log10(rms) if rms > 0 else -math.inf


def cpu_temp_c() -> float | None:
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return int(f.read()) / 1000
    except OSError:
        return None


class CpuMeter:
    """Process CPU usage (% of one core) since the previous call."""

    def __init__(self):
        self.last_cpu = os.times()
        self.last_wall = time.monotonic()

    def percent(self) -> float:
        cpu, wall = os.times(), time.monotonic()
        busy = (cpu.user - self.last_cpu.user) + (cpu.system - self.last_cpu.system)
        pct = 100 * busy / max(wall - self.last_wall, 1e-6)
        self.last_cpu, self.last_wall = cpu, wall
        return pct


def parse_device(device: str | None):
    return int(device) if device and device.isdigit() else device


def list_devices():
    import sounddevice as sd
    print(sd.query_devices())


async def mic_frames(device=None, duration: float | None = None) -> AsyncIterator[bytes]:
    """Yield 32 ms int16 mono frames from the mic until duration (or forever)."""
    import sounddevice as sd

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[bytes] = asyncio.Queue()
    overflows = 0

    def callback(indata, frames, time_info, status):
        nonlocal overflows
        if status.input_overflow:
            overflows += 1
        loop.call_soon_threadsafe(queue.put_nowait, bytes(indata))

    with sd.RawInputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                           blocksize=FRAME_SAMPLES, device=device, callback=callback):
        print(f"Listening on {sd.query_devices(device, 'input')['name']!r} "
              f"at {SAMPLE_RATE} Hz. Ctrl+C to stop.", flush=True)
        end = time.monotonic() + duration if duration else math.inf
        try:
            while time.monotonic() < end:
                try:
                    yield await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
        finally:
            if overflows:
                print(f"WARNING: {overflows} input overflow(s): processing fell behind the mic.")


def read_wav(path: str) -> bytes:
    with wave.open(path, "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SAMPLE_RATE, 1, 2):
            sys.exit(f"{path}: need 16 kHz mono 16-bit WAV, got {w.getframerate()} Hz, "
                     f"{w.getnchannels()} ch, {8 * w.getsampwidth()}-bit "
                     f"(convert with: ffmpeg -i in.wav -ar 16000 -ac 1 -sample_fmt s16 out.wav)")
        return w.readframes(w.getnframes())


async def wav_frames(path: str, realtime: bool = False, tail_silence_secs: float = 1.0) -> AsyncIterator[bytes]:
    """Yield 32 ms frames from a WAV, then silence so trailing speech gets closed.

    realtime=True paces frames like a live mic (needed when downstream code uses wall-clock time).
    """
    data = read_wav(path)
    frames = [data[i:i + FRAME_BYTES] for i in range(0, len(data) - FRAME_BYTES + 1, FRAME_BYTES)]
    frames += [bytes(FRAME_BYTES)] * math.ceil(tail_silence_secs / FRAME_SECS)
    start = time.monotonic()
    for n, frame in enumerate(frames):
        if realtime:
            delay = start + n * FRAME_SECS - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
        yield frame
