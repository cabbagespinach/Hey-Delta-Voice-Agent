"""ASR providers for the asr MCP server.

Streaming providers receive 16 kHz mono PCM16 audio and report transcripts through a callback:
    {"type": "partial", "text": ...}   interim hypothesis, may change
    {"type": "final",   "text": ...}   settled text for a segment
    {"type": "flushed"}                everything said before finalize() has been reported
    {"type": "error",   "message": ...}

Providers:
  deepgram  Deepgram Nova-3 over its WebSocket API (needs DEEPGRAM_API_KEY)
  mock      no network; emits fake transcripts so the plumbing can be tested anywhere

ElevenLabs Scribe, AssemblyAI and Groq Whisper are added for the step 25b comparison.
"""

import asyncio
import json
import os
import sys
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlencode

import httpx
import websockets

Emit = Callable[[dict], Awaitable[None]]


class StreamProvider:
    name = "base"

    def __init__(self, emit: Emit, sample_rate: int, language: str):
        self.emit, self.sample_rate, self.language = emit, sample_rate, language

    async def start(self): ...
    async def send_audio(self, pcm: bytes): ...
    async def finalize(self): ...
    async def close(self): ...


class DeepgramStream(StreamProvider):
    name = "deepgram"
    URL = "wss://api.deepgram.com/v1/listen"

    def __init__(self, emit: Emit, sample_rate: int, language: str, model: str = "nova-3",
                 keyterms: list[str] | None = None):
        super().__init__(emit, sample_rate, language)
        self.model = model
        self.keyterms = list(keyterms or [])   # FINALv9 Basics 8: the context folder's key terms (Nova-3 keyterm)
        self.ws = None
        self.tasks: list[asyncio.Task] = []
        self.last_send = time.monotonic()

    async def start(self):
        key = os.getenv("DEEPGRAM_API_KEY", "")
        if not key or key.startswith("your-"):
            raise RuntimeError("DEEPGRAM_API_KEY is missing in .env")
        base = [("model", self.model), ("language", self.language), ("encoding", "linear16"),
                ("sample_rate", self.sample_rate), ("channels", 1), ("interim_results", "true"),
                ("punctuate", "true"), ("smart_format", "true")]
        try:
            try:
                self.ws = await websockets.connect(f"{self.URL}?{urlencode(base + [('keyterm', t) for t in self.keyterms])}",
                                                   additional_headers={"Authorization": f"Token {key}"})
            except websockets.exceptions.InvalidStatus as e:
                if not self.keyterms or e.response.status_code in (401, 403):
                    raise
                print(f"Deepgram refused the key terms (HTTP {e.response.status_code}): connecting without them",
                      file=sys.stderr, flush=True)
                self.ws = await websockets.connect(f"{self.URL}?{urlencode(base)}",
                                                   additional_headers={"Authorization": f"Token {key}"})
        except websockets.exceptions.InvalidStatus as e:
            code = e.response.status_code
            hint = ": check DEEPGRAM_API_KEY" if code in (401, 403) else ""
            raise RuntimeError(f"Deepgram rejected the connection (HTTP {code}){hint}") from None
        self.tasks = [asyncio.create_task(self._read()), asyncio.create_task(self._keepalive())]

    async def _read(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if msg.get("type") != "Results":
                    continue
                text = msg["channel"]["alternatives"][0]["transcript"].strip()
                if text:
                    await self.emit({"type": "final" if msg.get("is_final") else "partial", "text": text})
                if msg.get("from_finalize"):
                    await self.emit({"type": "flushed"})
        except websockets.exceptions.ConnectionClosed as e:
            if e.rcvd and e.rcvd.code != 1000:
                await self.emit({"type": "error", "message": f"Deepgram closed the stream: {e.rcvd.reason}"})

    async def _keepalive(self):
        # Deepgram closes idle streams after ~10 s without audio.
        while True:
            await asyncio.sleep(3)
            if time.monotonic() - self.last_send > 3:
                await self.ws.send(json.dumps({"type": "KeepAlive"}))

    async def send_audio(self, pcm: bytes):
        self.last_send = time.monotonic()
        await self.ws.send(pcm)

    async def finalize(self):
        # Ask Deepgram to flush its final transcript now (called when the VAD detects end of speech).
        await self.ws.send(json.dumps({"type": "Finalize"}))

    async def close(self):
        if self.ws:
            try:
                await self.ws.send(json.dumps({"type": "CloseStream"}))
                await asyncio.wait_for(self.tasks[0], timeout=2)
            except Exception:
                pass
            await self.ws.close()
        for t in self.tasks:
            t.cancel()


class MockStream(StreamProvider):
    """Fake provider: a partial every 0.5 s of audio, a final on finalize()."""
    name = "mock"

    async def start(self):
        self.secs = 0.0
        self.next_partial = 0.5
        self.count = 0

    async def send_audio(self, pcm: bytes):
        self.secs += len(pcm) / 2 / self.sample_rate
        if self.secs >= self.next_partial:
            self.next_partial += 0.5
            await self.emit({"type": "partial", "text": f"mock partial {self.secs:.1f}s"})

    async def finalize(self):
        if self.secs > 0:
            self.count += 1
            await self.emit({"type": "final", "text": f"mock transcript {self.count} ({self.secs:.1f}s of audio)"})
            self.secs, self.next_partial = 0.0, 0.5
        await self.emit({"type": "flushed"})


STREAM_PROVIDERS = {"deepgram": DeepgramStream, "mock": MockStream}


def provider_status() -> list[dict]:
    key = os.getenv("DEEPGRAM_API_KEY", "")
    return [
        {"name": "deepgram", "streaming": True, "ready": bool(key) and not key.startswith("your-"),
         "note": "Nova-3; needs DEEPGRAM_API_KEY"},
        {"name": "mock", "streaming": True, "ready": True, "note": "fake transcripts, for testing"},
    ]


async def transcribe_file(path: str, provider: str, language: str) -> str:
    """Batch-transcribe a WAV file (used for the WER benchmark)."""
    with open(path, "rb") as f:
        audio = f.read()
    if provider == "mock":
        return f"mock transcript of {os.path.basename(path)} ({len(audio)} bytes)"
    if provider != "deepgram":
        raise ValueError(f"unknown provider {provider!r}")
    key = os.getenv("DEEPGRAM_API_KEY", "")
    if not key or key.startswith("your-"):
        raise RuntimeError("DEEPGRAM_API_KEY is missing in .env")
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
        r = await client.post("https://api.deepgram.com/v1/listen",
                              params={"model": "nova-3", "language": language, "smart_format": "true"},
                              headers={"Authorization": f"Token {key}", "Content-Type": "audio/wav"},
                              content=audio)
    if r.status_code in (401, 403):
        raise RuntimeError(f"Deepgram rejected the request (HTTP {r.status_code}): check DEEPGRAM_API_KEY")
    r.raise_for_status()
    return r.json()["results"]["channels"][0]["alternatives"][0]["transcript"]
