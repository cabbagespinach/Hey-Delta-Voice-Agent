"""`asr` MCP server (PLAN step 13). MCP tools for control, audio over a local WebSocket (option A).

MCP tools (streamable HTTP, default http://127.0.0.1:8001/mcp):
  list_providers()                          -> which providers are available
  start_stream(provider, sample_rate, language) -> {"session_id", "audio_url"}
  stop_stream(session_id)                   -> ends the session
  transcribe_file(path, provider, language) -> transcript of a WAV (WER benchmark)

Audio WebSocket (default ws://127.0.0.1:8011/asr/<session_id>), one connection per session:
  client -> server  binary: PCM16 mono audio at the session's sample rate
                    text:   {"type": "finalize"}  (end of speech: flush the final transcript now)
                            {"type": "close"}
  server -> client  text:   {"type": "ready"} once the provider is connected, then
                            {"type": "partial" | "final", "text": ..., "t": <server time>}
                            {"type": "flushed"}  after a finalize, once its transcript has been sent
                            {"type": "error", "message": ...}

    python mcp_servers/asr/server.py
    python mcp_servers/asr/server.py --port 8001 --ws-port 8011
"""

import argparse
import asyncio
import json
import logging
import time
import uuid
from pathlib import Path

import websockets
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

import providers

ENV_FILE = Path("/home/heydelta/ME3/.env")  # the Pi; elsewhere the project .env
load_dotenv(ENV_FILE if ENV_FILE.exists() else Path(__file__).resolve().parents[2] / ".env")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("asr")

mcp = MCPServer("asr")
sessions: dict[str, dict] = {}
WS_HOST, WS_PORT = "127.0.0.1", 8011


@mcp.tool()
def list_providers() -> str:
    """List ASR providers and whether each is ready to use (JSON)."""
    return json.dumps(providers.provider_status())


@mcp.tool()
def start_stream(provider: str = "deepgram", sample_rate: int = 16000, language: str = "en",
                 keyterms: list[str] | None = None) -> str:
    """Create a streaming transcription session. Returns JSON with session_id and the audio WebSocket URL.
    keyterms: words to recognize better (Deepgram Nova-3 only)."""
    if provider not in providers.STREAM_PROVIDERS:
        return json.dumps({"error": f"unknown provider {provider!r}"})
    sid = uuid.uuid4().hex[:12]
    sessions[sid] = {"provider": provider, "sample_rate": sample_rate, "language": language,
                     "created": time.time(), "ws": None, "keyterms": list(keyterms or [])}
    return json.dumps({"session_id": sid, "audio_url": f"ws://{WS_HOST}:{WS_PORT}/asr/{sid}"})


@mcp.tool()
async def stop_stream(session_id: str) -> str:
    """End a streaming session and close its audio connection."""
    s = sessions.pop(session_id, None)
    if not s:  # already ended by the client closing its audio socket
        return json.dumps({"stopped": session_id, "note": "already closed"})
    if s["ws"] is not None:
        await s["ws"].close()
    return json.dumps({"stopped": session_id})


@mcp.tool()
async def transcribe_file(path: str, provider: str = "deepgram", language: str = "en") -> str:
    """Transcribe a WAV file on this machine (batch, for the WER benchmark). Returns JSON with text and seconds taken."""
    t0 = time.perf_counter()
    try:
        text = await providers.transcribe_file(path, provider, language)
    except Exception as e:
        return json.dumps({"error": str(e)})
    return json.dumps({"text": text, "seconds": round(time.perf_counter() - t0, 3)})


async def audio_socket(ws):
    sid = ws.request.path.rsplit("/", 1)[-1]
    s = sessions.get(sid)
    if not s or s["ws"] is not None:
        await ws.close(1008, "unknown or already connected session")
        return
    s["ws"] = ws

    async def emit(event: dict):
        event["t"] = time.time()
        try:
            await ws.send(json.dumps(event))
        except websockets.exceptions.ConnectionClosed:
            pass

    extra = {"keyterms": s["keyterms"]} if s["provider"] == "deepgram" and s.get("keyterms") else {}
    stream = providers.STREAM_PROVIDERS[s["provider"]](emit, s["sample_rate"], s["language"], **extra)
    try:
        await stream.start()
    except Exception as e:
        await emit({"type": "error", "message": str(e)})
        await ws.close()
        sessions.pop(sid, None)
        return
    await emit({"type": "ready"})
    try:
        async for msg in ws:
            if isinstance(msg, bytes):
                await stream.send_audio(msg)
                continue
            kind = json.loads(msg).get("type")
            if kind == "finalize":
                await stream.finalize()
            elif kind == "close":
                break
    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        await stream.close()
        sessions.pop(sid, None)


async def main(args):
    global WS_PORT
    WS_PORT = args.ws_port
    async with websockets.serve(audio_socket, WS_HOST, WS_PORT, max_size=2**20):
        log.info("audio WebSocket on ws://%s:%d/asr/<session_id>", WS_HOST, WS_PORT)
        await mcp.run_streamable_http_async(host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8001, help="MCP streamable HTTP port")
    ap.add_argument("--ws-port", type=int, default=8011, help="audio WebSocket port")
    asyncio.run(main(ap.parse_args()))
