"""`tts` MCP server wrapping Piper (PLAN step 14). MCP tools for control, audio over a local WebSocket.

MCP tools (streamable HTTP, default http://127.0.0.1:8002/mcp):
  list_voices()                   -> installed voices (JSON)
  synthesize_stream(text, voice)  -> {"session_id", "audio_url", "sample_rate"}; synthesis starts at once
  stop(session_id)                -> barge-in: stop synthesis and streaming immediately

Audio WebSocket (default ws://127.0.0.1:8012/tts/<session_id>):
  server -> client  text   {"type": "start", "sample_rate": 22050}
                    binary PCM16 mono chunks (~0.2 s each), sentence by sentence as they are synthesized
                    text   {"type": "sentence_end", "index": i}   after each sentence's audio
                    text   {"type": "end"} | {"type": "stopped"} | {"type": "error", "message": ...}

The default voice is loaded at startup (no load delay on the first reply). Voices live in
voices/ (download: python -m piper.download_voices en_US-amy-medium --data-dir voices).

    python mcp_servers/tts/server.py
    python mcp_servers/tts/server.py --voice en_US-amy-medium --port 8002 --ws-port 8012
"""

import argparse
import asyncio
import json
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import websockets
from mcp.server.mcpserver import MCPServer
from piper import PiperVoice, SynthesisConfig

ROOT = Path(__file__).resolve().parents[2]
VOICES_DIR = Path(os.getenv("PIPER_VOICES_DIR", ROOT / "voices"))
# Speed: Piper length_scale, above 1 = slower (1.0 = the voice's own speed, as in ME2). TTS_LENGTH_SCALE in .env.
LENGTH_SCALE = float(os.getenv("TTS_LENGTH_SCALE", "1.15"))
CHUNK_SAMPLES = 4096  # ~0.19 s at 22.05 kHz per WebSocket message
log = logging.getLogger("tts")

mcp = MCPServer("tts")
voices: dict[str, PiperVoice] = {}
sessions: dict[str, dict] = {}
synth_pool = ThreadPoolExecutor(max_workers=1)  # Piper is CPU-bound; one synthesis at a time
DEFAULT_VOICE = "en_US-amy-medium"
WS_HOST, WS_PORT = "127.0.0.1", 8012


def get_voice(name: str) -> PiperVoice:
    if name not in voices:
        path = VOICES_DIR / f"{name}.onnx"
        if not path.exists():
            raise FileNotFoundError(f"voice {name!r} not found in {VOICES_DIR}")
        t0 = time.perf_counter()
        voices[name] = PiperVoice.load(str(path))
        log.info("loaded voice %s in %.2fs", name, time.perf_counter() - t0)
    return voices[name]


@mcp.tool()
def list_voices() -> str:
    """List installed Piper voices and which are loaded (JSON)."""
    names = sorted(p.stem for p in VOICES_DIR.glob("*.onnx"))
    return json.dumps([{"name": n, "loaded": n in voices, "default": n == DEFAULT_VOICE} for n in names])


@mcp.tool()
async def synthesize_stream(text: str, voice: str = "") -> str:
    """Start speaking `text`. Returns JSON with session_id, the audio WebSocket URL and sample rate."""
    try:
        v = get_voice(voice or DEFAULT_VOICE)
    except FileNotFoundError as e:
        return json.dumps({"error": str(e)})
    sid = uuid.uuid4().hex[:12]
    loop = asyncio.get_running_loop()
    s = {"queue": asyncio.Queue(), "cancel": threading.Event(), "sample_rate": v.config.sample_rate}
    sessions[sid] = s

    def produce():
        # Runs in the synthesis thread; hands audio to the event loop as each sentence is ready.
        put = lambda item: loop.call_soon_threadsafe(s["queue"].put_nowait, item)  # noqa: E731
        try:
            for i, chunk in enumerate(v.synthesize(text, syn_config=SynthesisConfig(length_scale=LENGTH_SCALE))):
                if s["cancel"].is_set():
                    return
                pcm = chunk.audio_int16_bytes
                step = CHUNK_SAMPLES * 2
                for j in range(0, len(pcm), step):
                    put(pcm[j:j + step])
                put({"type": "sentence_end", "index": i})
            put({"type": "end"})
        except Exception as e:  # noqa: BLE001 - report any synthesis failure to the client
            put({"type": "error", "message": str(e)})

    s["future"] = loop.run_in_executor(synth_pool, produce)
    return json.dumps({"session_id": sid, "audio_url": f"ws://{WS_HOST}:{WS_PORT}/tts/{sid}",
                       "sample_rate": s["sample_rate"]})


@mcp.tool()
async def stop(session_id: str) -> str:
    """Barge-in: stop synthesizing and streaming this session's audio right away."""
    s = sessions.get(session_id)
    if not s:
        return json.dumps({"stopped": session_id, "note": "already finished"})
    s["cancel"].set()
    s["queue"].put_nowait({"type": "stopped"})
    return json.dumps({"stopped": session_id})


async def audio_socket(ws):
    sid = ws.request.path.rsplit("/", 1)[-1]
    s = sessions.get(sid)
    if not s:
        await ws.close(1008, "unknown session")
        return
    try:
        await ws.send(json.dumps({"type": "start", "sample_rate": s["sample_rate"]}))
        while True:
            item = await s["queue"].get()
            if s["cancel"].is_set() and not (isinstance(item, dict) and item["type"] == "stopped"):
                continue  # drop audio queued before the stop
            await ws.send(item if isinstance(item, bytes) else json.dumps(item))
            if isinstance(item, dict) and item["type"] in ("end", "stopped", "error"):
                break
    except websockets.exceptions.ConnectionClosed:
        s["cancel"].set()
    finally:
        sessions.pop(sid, None)
        await ws.close()


async def main(args):
    global WS_PORT, DEFAULT_VOICE
    WS_PORT, DEFAULT_VOICE = args.ws_port, args.voice
    get_voice(DEFAULT_VOICE)  # preload so the first reply has no load delay
    v = voices[DEFAULT_VOICE]
    list(v.synthesize("Warming up."))  # the first inference is slower
    async with websockets.serve(audio_socket, WS_HOST, WS_PORT, max_size=2**20):
        log.info("audio WebSocket on ws://%s:%d/tts/<session_id>, length_scale %.2f", WS_HOST, WS_PORT, LENGTH_SCALE)
        await mcp.run_streamable_http_async(host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", default=DEFAULT_VOICE, help="default voice name (file in voices/)")
    ap.add_argument("--port", type=int, default=8002, help="MCP streamable HTTP port")
    ap.add_argument("--ws-port", type=int, default=8012, help="audio WebSocket port")
    asyncio.run(main(ap.parse_args()))
