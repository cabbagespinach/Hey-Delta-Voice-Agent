"""The real voice pipeline (PLAN step 18): mic -> AEC -> [OFF: wake word] / [ON: VAD -> loudness gate ->
ASR MCP -> Duplex -> router -> LLM -> tools] -> TTS MCP -> speaker.

    python agent/groq_tools_chat.py --voice --router --tasks

Duplex (duplex.py) keeps every rule about who may talk when, the same as in the typed tests; this
file only replaces its typed lines with heard ones and its simulated speech with Piper:
  - OFF: only the wake word runs; nothing leaves the Pi. "Hey Delta" -> ON, says "I'm awake." A
    command in the same breath is caught: the last 1.2 s of audio goes to the VAD as well, and if
    you are heard while it says "I'm awake." that is simply dropped.
  - ON: speech (Silero) is held back until it is loud enough for the gate, then streamed to ASR.
    Speech pauses at the first words of the transcript; Smart Turn decides when the turn is over;
    the whole transcript then goes to the LLM. No words: the paused reply just continues.
  - the deactivate tool -> OFF once the goodbye has been spoken.
  - timers, reminders and alarms interrupt a reply at once, then "As I was saying,".
  - music is lowered while you or the assistant talk, and restored 1.5 s after both stop.
Playback is our own, not Pipecat's output: Pipecat's interruptions cancel a reply, they can't pause
and continue it. How far a reply got is estimated from the audio played and the letters in the
text, so it can be off by a word or two.
The asr and tts servers start with it if they aren't running.
Speech detection only decides what is speech (Pipecat's own volume check is off: at 0.6 it hid quiet
speech); the loudness gate alone judges how loud (DEFAULT_GATE_DBFS unless --gate-threshold, no calibration needed).
--save-turns keeps the audio of every turn, and why each pause happened goes in the log (2026-11-02 diagnostics; they
change nothing in how it behaves). python agent/live_view.py in a second terminal shows the words and the loudness live.
"""

from __future__ import annotations

import asyncio
import collections
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import websockets
from mcp import Client

from audio_utils import FRAME_SECS, SAMPLE_RATE, dbfs, list_devices, mic_frames, parse_device, wav_frames
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.vad_analyzer import VADState
from vad_test import make_vad, vad_params_from
from wakeword import HeyDelta

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "results"
WAKE_REPLY = "I'm awake."
PRE_ROLL_SECS = 1.2        # audio kept from before the VAD fires, so the first word isn't clipped: on the
                           # Pi (2026-11-01) it took 0.86 s to fire on a first command, 0.16-0.26 s on later ones
GATE_MIN_SECS = 0.2        # speech needed before its loudness is judged
DEFAULT_GATE_DBFS = -38.0  # separated normal from quiet voice on the Pi recordings of 2026-11-01 (PLAN step 18)
FLUSH_TIMEOUT = 1.5        # s to wait for the final transcript after the turn ends
DUCK_RESTORE_SECS = 1.5
LIVE_PATH = RESULTS_DIR / "live_hearing.jsonl"  # read by live_view.py
LIVE_LEVEL_SECS = 0.25
LEVEL_WINDOW_FRAMES = 10  # ~0.3 s of speech for the live loudness
ASR_URL, TTS_URL = "http://127.0.0.1:8001/mcp", "http://127.0.0.1:8002/mcp"


async def tool_text(client: Client, tool: str, **args) -> str:
    res = await client.call_tool(tool, args)
    return " ".join(c.text for c in res.content if hasattr(c, "text"))


def port_open(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except OSError:
        return False


class Servers:
    """Starts the asr and tts MCP servers unless they already run."""

    def __init__(self):
        self.procs: list[subprocess.Popen] = []

    async def start(self):
        for name, port in (("asr", 8001), ("tts", 8002)):
            if port_open(port):
                continue
            self.procs.append(subprocess.Popen([sys.executable, str(ROOT / "mcp_servers" / name / "server.py")],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            for _ in range(150):
                if port_open(port):
                    break
                if self.procs[-1].poll() is not None:
                    sys.exit(f"The {name} server stopped at startup: run python mcp_servers/{name}/server.py to see why.")
                await asyncio.sleep(0.2)
            else:
                sys.exit(f"The {name} server did not start within 30 s.")

    def stop(self):
        for p in self.procs:
            p.terminate()


class Playback:
    """Plays PCM16 as it arrives; can stop at once and say how much was heard."""

    def __init__(self, device=None, dry: bool = False):
        self.device, self.dry = device, dry
        self.lock = threading.Lock()
        self.buffer = bytearray()
        self.played = 0            # bytes of this reply handed to the speaker
        self.rate = 0
        self.stream = None
        self.started_at = 0.0

    def open(self, rate: int):
        self.rate = rate
        if self.dry or self.stream:
            return
        import sounddevice as sd
        self.stream = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", device=self.device,
                                         latency="low", callback=self._callback)
        self.stream.start()

    def _callback(self, out, frames, time_info, status):
        n = frames * 2
        with self.lock:
            chunk = bytes(self.buffer[:n])
            del self.buffer[:len(chunk)]
            self.played += len(chunk)
        out[:len(chunk)] = chunk
        out[len(chunk):n] = b"\0" * (n - len(chunk))

    def begin(self):
        with self.lock:
            self.buffer.clear()
            self.played = 0
        self.started_at = time.monotonic()

    def add(self, pcm: bytes):
        with self.lock:
            self.buffer += pcm

    def _dry_tick(self):
        """--no-play: audio "plays" in real time, to nowhere."""
        due = int((time.monotonic() - self.started_at) * self.rate) * 2
        with self.lock:
            n = max(0, min(due - self.played, len(self.buffer)))
            del self.buffer[:n]
            self.played += n

    def heard(self) -> int:
        """Bytes that have left the speaker by now (the rest is still on its way)."""
        if self.dry:
            self._dry_tick()
            return self.played
        latency = self.stream.latency if self.stream else 0.0
        return max(0, self.played - int(latency * self.rate) * 2)

    def pending(self) -> int:
        if self.dry:
            self._dry_tick()
        with self.lock:
            return len(self.buffer)

    def cut(self):
        with self.lock:
            self.buffer.clear()

    def close(self):
        if self.stream:
            self.stream.close()


class PiperOutput:
    """Duplex's output: says a Speech item through the tts MCP server."""

    def __init__(self, playback: Playback, tts: Client, live_print=True):
        self.playback, self.tts = playback, tts

    async def speak(self, item, stop: asyncio.Event):
        words = item.words[item.said:]
        text = " ".join(words)
        print(f"  speaking: {text}", flush=True)
        session = json.loads(await tool_text(self.tts, "synthesize_stream", text=text))
        if "error" in session:
            print(f"  TTS ERROR: {session['error']}", flush=True)
            item.said = len(item.words)
            return
        pb = self.playback
        pb.open(session["sample_rate"])
        pb.begin()
        total = 0
        finished = False

        async def receive():
            nonlocal total, finished
            async with websockets.connect(session["audio_url"]) as ws:
                async for msg in ws:
                    if isinstance(msg, bytes):
                        total += len(msg)
                        pb.add(msg)
                    else:
                        event = json.loads(msg)
                        if event["type"] == "error":
                            print(f"  TTS ERROR: {event['message']}", flush=True)
                        if event["type"] in ("end", "stopped", "error"):
                            finished = True
                            return

        reader = asyncio.create_task(receive())
        try:
            while not stop.is_set() and not (finished and pb.pending() == 0):
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.02)
                except asyncio.TimeoutError:
                    pass
        finally:
            if stop.is_set():
                pb.cut()
                await tool_text(self.tts, "stop", session_id=session["session_id"])
            reader.cancel()
        if not stop.is_set():
            item.said = len(item.words)
            return
        # Which word it got to: the share of the audio heard, as a share of the letters.
        letters_per_sec = 14 / float(os.getenv("TTS_LENGTH_SCALE", "1.15"))   # ~14 letters a second at speed 1.0
        estimate = total if finished else max(total, int(len(text) * pb.rate * 2 / letters_per_sec))
        share = min(pb.heard() / estimate, 1.0) if estimate else 0.0
        letters, done = 0, 0
        for w in words:
            letters += len(w) + 1
            if letters / (len(text) + 1) > share:
                break
            done += 1
        item.said += done


class TurnRecorder:
    """--save-turns: one WAV per turn plus turns.jsonl, so an odd line can be listened to afterwards."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.log = open(folder / "turns.jsonl", "a", encoding="utf-8")

    def save(self, number: int, frames: list[bytes], record: dict):
        name = f"turn_{number:03}.wav"
        with wave.open(str(self.folder / name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(b"".join(frames))
        self.log.write(json.dumps({"file": name, **record}, ensure_ascii=False) + "\n")
        self.log.flush()

    def close(self):
        self.log.close()


KEYTERM_TOKENS = 450   # Deepgram's key-term limit is 500 tokens; terms past this are left out


def read_keyterms() -> list[str]:
    """FINALv17 K5: the fixed ME4 key terms (data/me4/keyterms.txt, made by me4_prepare.py), for Deepgram."""
    import me4_data
    terms = me4_data.keyterms()
    out, tokens = [], 0
    for t in terms:
        tokens += len(t.split()) * 2
        if tokens > KEYTERM_TOKENS:
            break
        out.append(t)
    return out


class Hearing:
    """One ASR stream for as long as the device is ON; audio is only sent for gated speech."""

    def __init__(self, provider: str, asr: Client):
        self.provider, self.asr = provider, asr
        self.ws = None
        self.reader: asyncio.Task | None = None
        self.on_words = None
        self.finals: list[str] = []
        self.partial = ""
        self.last_kind = ""
        self.flushed = asyncio.Event()
        self.keyterms: list[str] = []

    def so_far(self) -> str:
        return " ".join(self.finals + ([self.partial] if self.partial else []))

    async def open(self):
        if self.ws:
            return
        extra = {}
        if self.provider == "deepgram":
            self.keyterms = read_keyterms()
            if self.keyterms:
                extra["keyterms"] = self.keyterms
        session = json.loads(await tool_text(self.asr, "start_stream", provider=self.provider,
                                             sample_rate=SAMPLE_RATE, language="en", **extra))
        if "error" in session:
            raise RuntimeError(session["error"])
        self.ws = await websockets.connect(session["audio_url"])
        ready = json.loads(await self.ws.recv())
        if ready.get("type") == "error":
            self.ws = None
            raise RuntimeError(ready["message"])
        self.reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for msg in self.ws:
                event = json.loads(msg)
                if event["type"] == "partial":
                    self.partial = event["text"]
                    self.last_kind = "partial"
                    if self.on_words:
                        self.on_words()
                elif event["type"] == "final":
                    self.finals.append(event["text"])
                    self.partial = ""
                    self.last_kind = "final"
                    if self.on_words:
                        self.on_words()
                elif event["type"] == "flushed":
                    self.flushed.set()
                elif event["type"] == "error":
                    print(f"  ASR ERROR: {event['message']}", flush=True)
        except websockets.exceptions.ConnectionClosed:
            pass
        self.ws = None  # opened again for the next utterance
        self.flushed.set()

    async def send(self, pcm: bytes):
        if self.ws:
            try:
                await self.ws.send(pcm)
            except websockets.exceptions.ConnectionClosed:
                self.ws = None

    async def finish(self) -> str:
        """The whole transcript of this turn."""
        self.flushed.clear()
        if self.ws:
            try:
                await self.ws.send(json.dumps({"type": "finalize"}))
                await asyncio.wait_for(self.flushed.wait(), timeout=FLUSH_TIMEOUT)
            except (asyncio.TimeoutError, websockets.exceptions.ConnectionClosed):
                pass
        text = " ".join(self.finals + ([self.partial] if self.partial else [])).strip()
        self.finals, self.partial = [], ""
        return text

    async def refresh_keyterms(self):
        """FINALv9 Basics 8: between inputs, reconnect when the key terms changed (the next turn opens a new
        stream with them)."""
        if self.provider == "deepgram" and self.ws and read_keyterms() != self.keyterms:
            print(f"  [Deepgram: key terms changed ({len(read_keyterms())}), reconnecting]", flush=True)
            await self.close()

    async def close(self):
        if self.ws:
            try:
                await self.ws.send(json.dumps({"type": "close"}))
                await self.ws.close()
            except websockets.exceptions.ConnectionClosed:
                pass
        if self.reader:
            self.reader.cancel()
        self.ws = None


class Listener:
    def __init__(self, args, duplex: Duplex, hearing: Hearing, threshold: float | None, start_on: bool,
                 recorder: TurnRecorder | None = None):
        self.args, self.duplex, self.hearing, self.threshold = args, duplex, hearing, threshold
        self.on = False
        self.wake = HeyDelta(threshold=args.wake_threshold) if not start_on else None
        self.vad_params = vad_params_from(args)
        self.vad = make_vad(self.vad_params)
        self.turn = LocalSmartTurnAnalyzerV3(cpu_count=args.cpu_count, params=SmartTurnParams(stop_secs=args.max_silence))
        self.turn.set_sample_rate(SAMPLE_RATE)
        self.pre_roll: collections.deque[bytes] = collections.deque(maxlen=int(PRE_ROLL_SECS / FRAME_SECS))
        self.in_turn = False      # between the first speech and the end of the turn
        self.vad_speaking = False
        self.held: list[bytes] = []   # this turn's audio until the gate decides
        self.passed = False
        self.level: list[np.ndarray] = []
        self.words_heard = False
        self.want_off = False
        self.ended_at = 0.0
        self.turn_ends: set[asyncio.Task] = set()
        self.last_live = 0.0
        self.recent: collections.deque[np.ndarray] = collections.deque(maxlen=LEVEL_WINDOW_FRAMES)
        self.recorder = recorder
        self.turn_number = 0
        self.turn_started = 0.0
        self.turn_frames: list[bytes] = []
        self.turn_info: dict = {}
        self.frames_sent = 0
        self.finishing = 0        # turns ended, their transcript not back yet
        self.last_late = ""
        duplex.on_pause = self._pause
        self.live_file = open(LIVE_PATH, "w", encoding="utf-8")
        self._live({"type": "start", "gate": threshold})
        hearing.on_words = self._words

    def _say(self, msg: str):
        print(f"  [{msg}]", flush=True)

    def _live(self, event: dict):
        self.live_file.write(json.dumps(event) + "\n")
        self.live_file.flush()

    def _show_level(self):
        if not self.recent or time.monotonic() - self.last_live < LIVE_LEVEL_SECS:
            return
        self.last_live = time.monotonic()
        level = max(dbfs(np.concatenate(self.recent)), -99.0)
        if self.in_turn:
            judged = self.passed or len(self.level) * FRAME_SECS >= GATE_MIN_SECS
            self._live({"type": "live", "level": level, "passed": self.passed if judged else None,
                        "text": self.hearing.so_far()})
        else:
            self._live({"type": "idle", "level": level, "speech": self.vad.last_confidence,
                        "needs": self.vad_params.confidence})

    def _pause(self, why: str, text: str):
        """Why the reply being said stopped: the log, the live view and the turn's record."""
        msg = f"pause: {why} {text!r}"
        if self.in_turn:
            msg += (f", turn {self.turn_number} started {time.perf_counter() - self.turn_started:.1f} s ago, "
                    f"{self.frames_sent * FRAME_SECS:.1f} s of audio sent")
            self.turn_info["paused_by"] = why
        self._say(msg)
        self._live({"type": "pause", "why": why, "text": text})

    def _late(self, why: str, text: str):
        """Only reported: words that may not belong to the turn going on (nothing is done about them)."""
        if text and text != self.last_late:
            self.last_late = text
            self._say(f"late words? {why}: {text!r}")
            self._live({"type": "late", "why": why, "text": text})

    def _words(self):
        self.last_live = 0.0
        self._show_level()
        text = self.hearing.so_far()
        if not self.in_turn and not self.finishing:
            self._late("no turn going on", text)
        elif self.in_turn and not self.passed:
            self._late("this turn has sent no audio yet", text)
        elif self.in_turn and self.finishing:
            self._late("the previous turn isn't finished", text)
        if self.in_turn and not self.words_heard:
            self.words_heard = True
            self.turn_info["first_words"] = text
            self.turn_info["first_words_after_secs"] = round(time.perf_counter() - self.turn_started, 2)
            if self.duplex.talking:
                self._pause(f"Deepgram words ({self.hearing.last_kind})", text)
            self.duplex.hear_start()

    def switch_on(self, how: str):
        self.on = True
        self._say(f"ON ({how})")
        self._live({"type": "state", "text": "ON: listening"})
        self.duplex.announce(WAKE_REPLY)

    def switch_off(self):
        self.on, self.want_off, self.in_turn = False, False, False
        self._say('OFF: say "Hey Delta" to wake')
        self._live({"type": "state", "text": 'OFF: say "Hey Delta" to wake'})
        asyncio.create_task(self.hearing.close())
        if self.wake:
            self.wake.reset()
        else:
            self.wake = HeyDelta(threshold=self.args.wake_threshold)

    async def process(self, frame: bytes):
        if self.want_off and self.duplex.quiet.is_set():
            self.switch_off()
        if not self.on:
            self.pre_roll.append(frame)
            if self.wake.feed(frame) is not None:
                self.switch_on("wake word")
                recent = list(self.pre_roll)  # the command may have started already
                self.pre_roll.clear()
                for old in recent:
                    await self._on_frame(old, keep=False)
            return
        await self._on_frame(frame)

    async def _on_frame(self, frame: bytes, keep: bool = True):
        state = await self.vad.analyze_audio(frame)
        self.recent.append(np.frombuffer(frame, dtype=np.int16))
        self._show_level()
        if state == VADState.SPEAKING and not self.vad_speaking:
            self.vad_speaking = True
            self.turn.update_vad_start_secs(self.vad_params.start_secs)
            if not self.in_turn:
                self._begin_turn()
        elif state == VADState.QUIET and self.vad_speaking:
            self.vad_speaking = False
            if self.in_turn:
                verdict, _ = await self.turn.analyze_end_of_turn()
                if verdict == EndOfTurnState.COMPLETE:
                    self._end_turn("Smart Turn")
        fell_silent = self.turn.append_audio(frame, self.vad_speaking) == EndOfTurnState.COMPLETE
        if self.in_turn:
            await self._stream(frame)
            if fell_silent:
                await self.turn.analyze_end_of_turn()  # resets it, as Pipecat does
                self._end_turn("silence")
        elif keep:
            self.pre_roll.append(frame)

    def _begin_turn(self):
        self.in_turn, self.passed, self.words_heard = True, False, False
        self.turn_number += 1
        self.turn_started = time.perf_counter()
        self.frames_sent = 0
        self.turn_frames = list(self.pre_roll)
        self.turn_info = {"turn": self.turn_number, "started": datetime.now().isoformat(timespec="milliseconds"),
                          "pre_roll_secs": round(len(self.pre_roll) * FRAME_SECS, 2),
                          "agent_at_start": self.duplex.speech_state()}
        if old := self.hearing.so_far():
            self._late("left over when a new turn began", old)
        self.held = list(self.pre_roll)
        self.level = []
        self.pre_roll.clear()

    async def _stream(self, frame: bytes):
        if self.recorder:
            self.turn_frames.append(frame)
        if self.vad_speaking:
            self.level.append(np.frombuffer(frame, dtype=np.int16))
        if self.passed:
            self.frames_sent += 1
            await self.hearing.send(frame)
            return
        self.held.append(frame)
        if len(self.level) * FRAME_SECS < GATE_MIN_SECS:
            return
        level = dbfs(np.concatenate(self.level))
        if self.threshold is not None and level < self.threshold:
            return
        self.passed = True
        self._say(f"heard you ({level:.0f} dBFS)")
        try:
            await self.hearing.open()
        except Exception as e:
            print(f"  ASR ERROR: {e}", flush=True)
            return
        for old in self.held:
            self.frames_sent += 1
            await self.hearing.send(old)
        self.held = []

    def _end_turn(self, how: str):
        self.in_turn = False
        self.ended_at = time.perf_counter()
        level = dbfs(np.concatenate(self.level)) if self.level else -99.0
        frames, info = self.turn_frames, self.turn_info
        self.turn_frames = []
        info.update(level=round(level, 1), ended_by=how, gate=self.threshold, sent_secs=round(self.frames_sent * FRAME_SECS, 2),
                    secs=round(len(frames) * FRAME_SECS, 2))
        held = None
        if not self.passed:
            if not self.level:  # gone before speech detection had anything to measure
                self._say("dropped: too short to measure, not transcribed")
                self._live({"type": "dropped", "why": "too short", "level": level})
                self._keep_turn(frames, {**info, "dropped": "too short"})
                return
            if self.threshold is not None and level < self.threshold:
                self._say(f"dropped: too quiet ({level:.0f} dBFS), not transcribed")
                self._live({"type": "dropped", "why": "too quiet", "level": level})
                self._keep_turn(frames, {**info, "dropped": "too quiet"})
                return
            # A short word, like "yes": over before the gate's usual moment, and loud enough.
            self._say(f"heard you, a short one ({level:.0f} dBFS)")
            held, self.held = self.held, []
        self.finishing += 1
        task = asyncio.create_task(self._hand_over(how, self.ended_at, level, held, frames, info))
        self.turn_ends.add(task)
        task.add_done_callback(self.turn_ends.discard)

    def _keep_turn(self, frames: list[bytes], info: dict):
        if self.recorder:
            self.recorder.save(info["turn"], frames, info)

    async def _hand_over(self, how: str, ended_at: float, level: float, held: list[bytes] | None = None,
                         frames: list[bytes] | None = None, info: dict | None = None):
        if held:
            try:
                await self.hearing.open()
            except Exception as e:
                print(f"  ASR ERROR: {e}", flush=True)
            for old in held:
                await self.hearing.send(old)
            if info is not None:
                info["sent_secs"] = round(len(held) * FRAME_SECS, 2)
        text = await self.hearing.finish()
        self.finishing -= 1
        self._live({"type": "final", "level": level, "text": text})
        self._say(f"turn over ({how}); transcript {(time.perf_counter() - ended_at) * 1000:.0f} ms later")
        info = info if info is not None else {}
        info.update(transcript=text, transcript_ms=round((time.perf_counter() - ended_at) * 1000),
                    agent_at_transcript=self.duplex.speech_state())
        self._keep_turn(frames or [], info)
        await self.duplex.hear_end(text or None)
        if not self.in_turn and not self.finishing:                  # between inputs
            await self.hearing.refresh_keyterms()


async def duck_music(session: ChatSession, duplex: Duplex, listener: Listener):
    """Music goes down while anyone talks and back up once both have stopped."""
    ducked, quiet_since = False, 0.0
    while True:
        await asyncio.sleep(0.2)
        talking = (listener.in_turn and listener.passed) or duplex._busy()
        now = time.monotonic()
        try:
            if talking and not ducked:
                await session.call_tool("duck_music", {"on": True})
                ducked = True
            if talking:
                quiet_since = now
            elif ducked and now - quiet_since >= DUCK_RESTORE_SECS:
                await session.call_tool("duck_music", {"on": False})
                ducked = False
        except Exception as e:
            print(f"  (music volume: {e})", flush=True)


async def speak_alerts(session: ChatSession, duplex: Duplex):
    while True:
        alert = await session.alerts.get()
        duplex.alert(alert["message"])


def gate_threshold(args) -> float:
    return DEFAULT_GATE_DBFS if args.gate_threshold is None else args.gate_threshold


def sound_path() -> str:
    """Which devices are the defaults, so a run on the wrong ones shows in its log."""
    if not shutil.which("wpctl"):
        return "unknown (no wpctl)"
    names = []
    for target in ("@DEFAULT_AUDIO_SOURCE@", "@DEFAULT_AUDIO_SINK@"):
        info = subprocess.run(["wpctl", "inspect", target], capture_output=True, text=True).stdout
        name = next((line.split("=", 1)[1].strip().strip('"') for line in info.splitlines() if "node.name" in line), "unknown")
        names.append(name)
    return f"input {names[0]}, output {names[1]}"


async def run_voice(args):
    from chat_session import ChatSession, DailyLimit, Tee, make_rate
    from duplex import Duplex
    from latency import latency_report
    if args.list_devices:
        list_devices()
        return
    from loguru import logger
    if not args.verbose:
        logger.remove()
        logger.add(sys.stderr, level="WARNING")
    tasks = None
    if args.tasks:
        from handover import TaskManager
        tasks = TaskManager.for_chat(args, "voice")
    RESULTS_DIR.mkdir(exist_ok=True)
    print("Live transcript: run python agent/live_view.py in a second terminal.")
    path = RESULTS_DIR / f"{args.llm}_voice_{datetime.now():%Y-%m-%d_%H%M}.txt"
    tee = Tee(path)
    sys.stdout = tee
    print(f"Results file: {path}\nStarted {datetime.now():%Y-%m-%d %H:%M}, {args.llm}, router "
          f"{'ON' if args.router else 'OFF'}, voice, ASR {args.asr}")
    threshold = gate_threshold(args)
    print(f"Loudness gate: {threshold} dBFS")
    print(f"Sound path: {sound_path()}")
    recorder = None
    if args.save_turns:
        folder = RESULTS_DIR / f"turn_audio_{datetime.now():%Y-%m-%d_%H%M}"
        recorder = TurnRecorder(folder)
        print(f"Saving every turn's audio in {folder}")
    level = {"qwen": args.thinking, "haiku": args.effort}.get(args.llm, args.reasoning_effort)
    session = ChatSession(args, level, make_rate(args), tasks=tasks, mode="duplex (voice)")
    servers = Servers()
    playback = Playback(parse_device(args.speaker), dry=args.no_play)
    background: list[asyncio.Task] = []
    try:
        await servers.start()
        await session.start()
        async with Client(ASR_URL) as asr, Client(TTS_URL) as tts:
            duplex = Duplex(session, args.words_per_sec, live=True, question_wait=args.question_wait,
                            output=PiperOutput(playback, tts))
            hearing = Hearing(args.asr, asr)
            listener = Listener(args, duplex, hearing, threshold, start_on=args.start_on, recorder=recorder)
            session.queue.on_change = lambda summary: listener._live({"type": "queue", "text": summary})

            def deactivated():
                listener.want_off = True
                duplex.paused.clear()  # going to sleep: nothing to come back to
            session.on_deactivate = deactivated

            background = [asyncio.create_task(speak_alerts(session, duplex)),
                          asyncio.create_task(duck_music(session, duplex, listener))]
            if args.start_on:
                listener.switch_on("--start-on")
            else:
                print('OFF: say "Hey Delta" to wake. Ctrl+C to stop.', flush=True)
            frames = wav_frames(args.wav, realtime=True, tail_silence_secs=args.wav_tail) if args.wav \
                else mic_frames(parse_device(args.mic))
            async for frame in frames:
                await listener.process(frame)
            if args.wav:
                print("End of the recording; waiting for the replies.", flush=True)
                await asyncio.sleep(0.2)
                if listener.turn_ends:
                    await asyncio.gather(*listener.turn_ends)
                await duplex.idle(timeout=120)
            duplex.close()
            await hearing.close()
    except DailyLimit:
        print("  STOPPED: the LLM refused (see above)")
    except KeyboardInterrupt:
        pass
    finally:
        for t in background:
            t.cancel()
        playback.close()
        if recorder:
            recorder.close()
        await session.close()
        servers.stop()
        print(await latency_report(session.rate), flush=True)
        print(f"Saved to {path}")
        sys.stdout = tee.term
        tee.file.close()
