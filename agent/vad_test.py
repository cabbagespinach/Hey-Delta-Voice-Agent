"""Silero VAD test for the Pi (PLAN step 7, feeds tuning in step 8 and the loudness gate in 9b).

Runs Pipecat's SileroVADAnalyzer on the live mic (use the PipeWire echo-cancel source)
or on a 16 kHz mono 16-bit WAV, and prints speech start/end events with audio-time
timestamps, per-utterance loudness (dBFS), inference time per 32 ms frame, and CPU load.

Install (on the Pi, inside the project venv):
    sudo apt install libportaudio2
    pip install "pipecat-ai[silero]" sounddevice numpy

Examples:
    python agent/vad_test.py --list-devices
    python agent/vad_test.py --device "Echo-Cancel Source"
    python agent/vad_test.py --stop-secs 0.8 --log vad_events.jsonl
    python agent/vad_test.py --wav recordings/prompt01.wav
"""

import argparse
import asyncio
import json
import math
import statistics
import time

import numpy as np

from audio_utils import (FRAME_SECS, SAMPLE_RATE, CpuMeter, cpu_temp_c, dbfs, list_devices,
                         mic_frames, parse_device, wav_frames)
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams, VADState

STATS_EVERY_SECS = 10.0


def make_vad(params: VADParams) -> SileroVADAnalyzer:
    vad = SileroVADAnalyzer(sample_rate=SAMPLE_RATE, params=params)
    # Pipecat's pipeline calls this on start; standalone we must call it ourselves.
    vad.set_sample_rate(SAMPLE_RATE)
    vad.last_confidence = 0.0  # the speech probability of the latest frame, for live displays
    confidence = vad.voice_confidence

    def remember(buffer):
        result = confidence(buffer)
        vad.last_confidence = float(np.ravel(result)[0])
        return result
    vad.voice_confidence = remember
    return vad


def add_vad_args(ap: argparse.ArgumentParser):
    ap.add_argument("--confidence", type=float, default=0.7, help="Silero speech probability threshold")
    ap.add_argument("--start-secs", type=float, default=0.2, help="speech needed before START")
    ap.add_argument("--stop-secs", type=float, default=0.2, help="silence needed before END")
    ap.add_argument("--min-volume", type=float, default=0.6, help="Pipecat volume gate (0-1)")


def vad_params_from(args) -> VADParams:
    return VADParams(confidence=args.confidence, start_secs=args.start_secs,
                     stop_secs=args.stop_secs, min_volume=args.min_volume)


class VadTester:
    def __init__(self, params: VADParams, log_path: str | None):
        self.params = params
        self.vad = make_vad(params)
        self.log = open(log_path, "a") if log_path else None

        self.audio_secs = 0.0  # audio time processed so far
        self.prev_speaking = False
        self.utt_start = 0.0
        self.utt_samples: list[np.ndarray] = []
        self.infer_ms: list[float] = []
        self.utterances = 0

        self.last_stats_audio = 0.0
        self.cpu = CpuMeter()

    def _emit(self, event: dict):
        print(f"[{event['t']:8.2f}s] {event['msg']}", flush=True)
        if self.log:
            self.log.write(json.dumps(event) + "\n")
            self.log.flush()

    async def process(self, frame: bytes):
        samples = np.frombuffer(frame, dtype=np.int16)

        t0 = time.perf_counter()
        state = await self.vad.analyze_audio(frame)
        self.infer_ms.append((time.perf_counter() - t0) * 1000)

        self.audio_secs += len(samples) / SAMPLE_RATE
        now = self.audio_secs
        # STARTING/STOPPING are still undecided; treat STOPPING as speaking until it resolves.
        speaking = state in (VADState.SPEAKING, VADState.STOPPING)

        if speaking:
            self.utt_samples.append(samples)

        if speaking and not self.prev_speaking:
            # SPEAKING is confirmed start_secs after the real onset.
            self.utt_start = now - self.params.start_secs
            self._emit({
                "t": round(now, 3), "event": "speech_start",
                "est_onset": round(self.utt_start, 3),
                "msg": f"speech START (est. onset {self.utt_start:.2f}s)",
            })
        elif not speaking and self.prev_speaking:
            # QUIET is reached stop_secs after the real end of speech.
            est_end = now - self.params.stop_secs
            level = dbfs(np.concatenate(self.utt_samples)) if self.utt_samples else -math.inf
            peak = max((dbfs(s) for s in self.utt_samples), default=-math.inf)
            self.utterances += 1
            self._emit({
                "t": round(now, 3), "event": "speech_end",
                "est_end": round(est_end, 3),
                "duration": round(est_end - self.utt_start, 3),
                "rms_dbfs": round(level, 1), "peak_frame_dbfs": round(peak, 1),
                "msg": (f"speech END   (est. end {est_end:.2f}s, "
                        f"duration {est_end - self.utt_start:.2f}s, "
                        f"level {level:.1f} dBFS, peak {peak:.1f} dBFS)"),
            })
            self.utt_samples = []

        self.prev_speaking = speaking

        if now - self.last_stats_audio >= STATS_EVERY_SECS:
            self.print_stats()

    def print_stats(self):
        cpu_pct = self.cpu.percent()
        self.last_stats_audio = self.audio_secs
        if not self.infer_ms:
            return
        ms = sorted(self.infer_ms)
        p95 = ms[int(0.95 * (len(ms) - 1))]
        temp = cpu_temp_c()
        temp_str = f", CPU temp {temp:.0f}°C" if temp is not None else ""
        print(f"    stats: inference avg {statistics.mean(ms):.2f} ms, p95 {p95:.2f} ms "
              f"(budget {FRAME_SECS * 1000:.0f} ms/frame), process CPU {cpu_pct:.0f}% of one core"
              f"{temp_str}", flush=True)
        self.infer_ms.clear()

    def close(self):
        self.print_stats()
        print(f"Done: {self.audio_secs:.1f}s of audio, {self.utterances} utterance(s).")
        if self.log:
            self.log.close()


async def run(tester: VadTester, args):
    if args.wav:
        start = time.monotonic()
        async for frame in wav_frames(args.wav, tail_silence_secs=tester.params.stop_secs + 0.5):
            await tester.process(frame)
        elapsed = time.monotonic() - start
        print(f"Processed {tester.audio_secs:.1f}s of audio in {elapsed:.2f}s "
              f"(real-time factor {elapsed / tester.audio_secs:.3f}; must stay well below 1).")
    else:
        async for frame in mic_frames(parse_device(args.device), args.duration):
            await tester.process(frame)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list-devices", action="store_true", help="list audio devices and exit")
    ap.add_argument("--device", help="input device name or index (default: system default)")
    ap.add_argument("--wav", help="analyze a 16 kHz mono 16-bit WAV instead of the mic")
    ap.add_argument("--duration", type=float, help="stop after N seconds (mic mode)")
    add_vad_args(ap)
    ap.add_argument("--log", help="append events as JSON lines to this file")
    args = ap.parse_args()

    if args.list_devices:
        list_devices()
        return

    params = vad_params_from(args)
    print(f"VAD params: confidence={params.confidence}, start_secs={params.start_secs}, "
          f"stop_secs={params.stop_secs}, min_volume={params.min_volume}")

    tester = VadTester(params, args.log)
    try:
        asyncio.run(run(tester, args))
    except KeyboardInterrupt:
        pass
    finally:
        tester.close()


if __name__ == "__main__":
    main()
