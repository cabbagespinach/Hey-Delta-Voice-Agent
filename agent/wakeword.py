""""Hey Delta" wake word detector (PLAN step 9a), the BC-ResNet-6 ONNX model from ME2.

Same decision rule as ME2's heydelta_listener.py: every 100 ms the last 1.5 s of audio
(16 kHz mono float32, -1..1) goes through the model; it fires when at least k of the last n
scores reach the threshold (models/wakeword/deploy_config.json: 2 of 3 at 0.7335), then
ignores the next `cooldown_secs` so one "Hey Delta" fires once.

Feed it the pipeline's 32 ms int16 frames (any length works); feed() returns the
probability when it fires, else None.

Needs models/wakeword/heydelta_bcresnet6.onnx + deploy_config.json (copied from ME2 v2's
assistant kit, listener/ folder).

    python agent/wakeword.py --wav "Hey Delta.wav"       # offline check on a recording (1.5 s of
                                                         # silence is added before and after)
"""

import argparse
import json
import time
from collections import deque
from pathlib import Path

import numpy as np

SR, WIN, HOP = 16000, 24000, 1600  # 1.5 s window, 100 ms hop
MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "wakeword"


class HeyDelta:
    def __init__(self, model_dir: Path = MODEL_DIR, threshold: float | None = None, cooldown_secs: float = 1.0):
        import onnxruntime as ort

        cfg = json.loads((model_dir / "deploy_config.json").read_text())
        so = ort.SessionOptions()
        so.intra_op_num_threads = so.inter_op_num_threads = 1  # one core; the rest stays free
        self.model = ort.InferenceSession(str(model_dir / cfg["model_file"]), so, providers=["CPUExecutionProvider"])
        self.threshold = cfg["threshold"] if threshold is None else threshold
        self.k, self.n = cfg["k_of_n"]
        self.cooldown_secs = cooldown_secs
        self.reset()

    def reset(self):
        self.window = np.zeros(WIN, np.float32)
        self.filled = 0
        self.pending = np.zeros(0, np.float32)
        self.recent: deque[bool] = deque(maxlen=self.n)
        self.t = 0.0  # seconds of audio seen
        self.cooldown_until = 0.0
        self.last_prob = 0.0
        self.infer_ms: list[float] = []

    def feed(self, frame: bytes | np.ndarray) -> float | None:
        x = np.frombuffer(frame, np.int16).astype(np.float32) / 32768 if isinstance(frame, bytes) else frame
        self.pending = np.concatenate([self.pending, x])
        fired = None
        while len(self.pending) >= HOP:
            hop, self.pending = self.pending[:HOP], self.pending[HOP:]
            p = self._hop(hop)
            fired = fired or p
        return fired

    def _hop(self, hop: np.ndarray) -> float | None:
        self.t += HOP / SR
        self.window = np.concatenate([self.window[HOP:], hop])
        self.filled = min(WIN, self.filled + HOP)
        if self.filled < WIN or self.t < self.cooldown_until:
            return None
        t0 = time.perf_counter()
        p = float(self.model.run(["prob"], {"audio": self.window[None, :]})[0][0])
        self.infer_ms.append((time.perf_counter() - t0) * 1000)
        self.last_prob = p
        self.recent.append(p >= self.threshold)
        if p >= self.threshold and sum(self.recent) >= self.k:
            self.recent.clear()
            self.cooldown_until = self.t + self.cooldown_secs
            return p
        return None


def main():
    import wave

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wav", required=True, help="16 kHz mono 16-bit WAV")
    ap.add_argument("--threshold", type=float, help="override the model's threshold")
    a = ap.parse_args()
    with wave.open(a.wav) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SR, 1, 2):
            raise SystemExit("need a 16 kHz mono 16-bit WAV (convert: ffmpeg -i in.wav -ar 16000 -ac 1 out.wav)")
        silence = bytes(2 * WIN)  # 1.5 s before and after, so short clips fill the window like a live mic
        audio = silence + w.readframes(w.getnframes()) + silence
    det = HeyDelta(threshold=a.threshold)
    hits = []
    for i in range(0, len(audio), 1024):  # 32 ms frames, like the mic
        p = det.feed(audio[i:i + 1024])
        if p:
            hits.append((det.t, p))
            print(f"  WAKE at {det.t:.1f}s (p={p:.3f})")
    print(f"{len(hits)} detection(s) in {det.t:.1f}s of audio; threshold {det.threshold:.3f}, "
          f"inference {np.mean(det.infer_ms or [0]):.1f} ms per 100 ms hop")


if __name__ == "__main__":
    main()
