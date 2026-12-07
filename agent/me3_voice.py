"""End to end: mic -> AEC -> wake word -> VAD -> loudness gate -> ASR -> the new LLM logic (me3_agent.py,
docs/ME3 Design - FINALv4.md) -> tools / Qwen Code -> Piper TTS -> speaker.

    python agent/me3_voice.py                 # say "Hey Delta", then talk
    python agent/me3_voice.py --start-on      # skip the wake word

The hearing side (wake word, Silero VAD, loudness gate, Smart Turn, Deepgram, Piper playback) is
voice_agent.py's, unchanged. Its first transcribed words call Agent.on_words() (1.2), the whole
transcript Agent.on_input() (1.1). Saved to results/me3_voice_<date>_<time>.txt.
"""

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


class Tee:
    def __init__(self, path: Path):
        self.file, self.term = open(path, "w", encoding="utf-8"), sys.stdout

    def write(self, s):
        self.term.write(s)
        self.file.write(s)

    def flush(self):
        self.term.flush()
        self.file.flush()


class PiperSpeaker:
    """me3_agent's speaker on Piper: returns the words said; "..." is a 1 s pause user speech cuts short."""

    def __init__(self, piper):
        self.piper = piper

    async def speak(self, text: str, stop: asyncio.Event) -> int:
        if text.startswith("..."):
            try:
                await asyncio.wait_for(stop.wait(), timeout=1.0)
                return 0
            except asyncio.TimeoutError:
                text = text[3:].lstrip()
        item = SimpleNamespace(words=text.split(), said=0)
        if item.words:
            await self.piper.speak(item, stop)
        return item.said


class Bridge:
    """What voice_agent.Listener uses of its Duplex, on the new Agent."""

    def __init__(self, agent):
        self.agent, self.on_pause, self.quiet = agent, None, self

    def is_set(self) -> bool:            # quiet.is_set(): nothing going on (to turn OFF after a goodbye)
        return not self.agent.busy()

    @property
    def talking(self) -> bool:           # 1.2.3 / 1.2.4: words alone never stop speech (only "quiet" or a command)
        return False

    def hear_start(self):
        self.agent.on_words()

    async def hear_end(self, text: str | None):
        if text:
            self.agent.on_input(text)
        else:
            self.agent.no_input()

    def announce(self, text: str):
        self.agent.announce(text)

    def _busy(self) -> bool:
        return self.agent.busy()

    def speech_state(self) -> dict:
        it = self.agent.speaking_item
        return {"speaking": self.agent.speech, "item": f"#{it.number} {it.text[:80]}" if it else None}


async def run(args):
    from audio_utils import list_devices, mic_frames, parse_device, wav_frames
    if args.list_devices:
        list_devices()
        return
    from loguru import logger
    from mcp import Client
    from me3_agent import Agent
    from voice_agent import (ASR_URL, LIVE_PATH, TTS_URL, Hearing, Listener, PiperOutput, Playback, Servers,
                             TurnRecorder, duck_music, gate_threshold, sound_path)
    if not args.verbose:
        logger.remove()
        logger.add(sys.stderr, level="WARNING")
    results = ROOT / "results"
    results.mkdir(exist_ok=True)
    path = results / f"me3_voice_{datetime.now():%Y-%m-%d_%H%M}.txt"
    tee = Tee(path)
    sys.stdout = tee
    threshold = gate_threshold(args)
    print(f"Results file: {path}\nStarted {datetime.now():%Y-%m-%d %H:%M}, {args.llm}, ASR {args.asr}, "
          f"loudness gate {threshold} dBFS\nSound path: {sound_path()}\n"
          f"Live transcript: python agent/live_view.py in a second terminal ({LIVE_PATH.name}).")
    recorder = None
    if args.save_turns:
        folder = results / f"turn_audio_{datetime.now():%Y-%m-%d_%H%M}"
        recorder = TurnRecorder(folder)
        print(f"Saving every turn's audio in {folder}")
    servers = Servers()
    playback = Playback(parse_device(args.speaker), dry=args.no_play)
    agent = ducker = None
    try:
        await servers.start()
        async with Client(ASR_URL) as asr, Client(TTS_URL) as tts:
            agent = Agent(args, speaker=PiperSpeaker(PiperOutput(playback, tts)), log=lambda m: print(m, flush=True))
            await agent.start()
            bridge = Bridge(agent)
            hearing = Hearing(args.asr, asr)
            listener = Listener(args, bridge, hearing, threshold, start_on=args.start_on, recorder=recorder)
            heard = hearing.on_words

            def words():                 # 1.2: every transcribed word of a turn (the first one comes via hear_start)
                first = not listener.words_heard
                heard()
                if not first and listener.in_turn and listener.passed:
                    agent.on_words()
            hearing.on_words = words

            def deactivated():
                listener.want_off = True
            agent.on_deactivate = deactivated
            ducker = asyncio.create_task(duck_music(agent, bridge, listener))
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
                await agent.idle(timeout=args.wav_wait)
            await hearing.close()
            await agent.close()          # inside the ASR/TTS clients, which it was opened in
            agent = None
    except KeyboardInterrupt:
        pass
    finally:
        if ducker:
            ducker.cancel()
        playback.close()
        if recorder:
            recorder.close()
        if agent:
            await agent.close()
        servers.stop()
        print(f"Saved to {path}", flush=True)
        sys.stdout = tee.term
        tee.file.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm", default="openrouter", choices=["groq", "openrouter", "qwen"],
                    help="openrouter (default; LLM_PROVIDER_ORDER, default cerebras,groq = Cerebras first, Groq as "
                         "the backup), groq (direct) or qwen")
    ap.add_argument("--model", default="openai/gpt-oss-120b", help="Groq model (--llm groq)")
    ap.add_argument("--top-k", type=int, default=4, help="tools the router sends (default 4)")
    ap.add_argument("--threshold", type=float, default=0.35, help="router: below this score all tools are sent")
    ap.add_argument("--task-minutes", type=float, default=14.0, help="Qwen Code time limit")
    ap.add_argument("--no-sandbox", action="store_true", help="Qwen Code without its write sandbox")
    ap.add_argument("--mic", default=None, help='input device, e.g. "Echo-Cancel Source" (default: the default)')
    ap.add_argument("--speaker", default=None, help="output device (default: the default)")
    ap.add_argument("--list-devices", action="store_true", help="list audio devices and quit")
    ap.add_argument("--asr", default="deepgram", help="ASR provider (deepgram | mock)")
    ap.add_argument("--gate-threshold", type=float, default=None, help="loudness gate in dBFS (default -38)")
    ap.add_argument("--save-turns", action="store_true", help="keep each turn's audio in results/turn_audio_*/")
    ap.add_argument("--wake-threshold", type=float, default=None, help="wake word threshold")
    ap.add_argument("--start-on", action="store_true", help="skip the wake word")
    ap.add_argument("--wav", default=None, help="a 16 kHz mono recording instead of the mic")
    ap.add_argument("--wav-tail", type=float, default=2.0, help="--wav: seconds of silence after it")
    ap.add_argument("--wav-wait", type=float, default=120.0, help="--wav: seconds to wait for the replies")
    ap.add_argument("--no-play", action="store_true", help="no speaker (dev server tests)")
    ap.add_argument("--confidence", type=float, default=0.7, help="Silero speech threshold")
    ap.add_argument("--start-secs", type=float, default=0.2, help="speech needed before VAD start")
    ap.add_argument("--stop-secs", type=float, default=0.2, help="silence before a pause is judged")
    ap.add_argument("--min-volume", type=float, default=0.0, help="Pipecat's own volume check (off)")
    ap.add_argument("--max-silence", type=float, default=2.5, help="the turn ends after this much silence")
    ap.add_argument("--cpu-count", type=int, default=1, help="threads for Smart Turn")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    args.words_per_sec = 2.5
    asyncio.run(run(args))


if __name__ == "__main__":
    env = Path("/home/heydelta/ME3/.env")  # the Pi; elsewhere the project .env
    load_dotenv(env if env.exists() else ROOT / ".env")
    main()
