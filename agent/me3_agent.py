"""The agent's LLM logic, built from docs/ME3 Design - FINALv9.md (step numbers below are the doc's).

Events in: on_words() (ASR transcribed a word) and on_input(text) (ASR's full input). Speech out: a
speaker with `async speak(text, stop: asyncio.Event) -> words said` (SimSpeaker here, Piper in
voice_agent.py). Alerts are polled from the tools MCP server every second. VAD, loudness gate, ASR and
TTS stay in voice_agent.py.

Device state (Device States): LLM is working = self.phase in analyzing / calling / drafting;
TTS is talking = self.speech == "script" (a script item has status speaking).
"""

import asyncio
import itertools
import json
import os
import random
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from mcp import Client, StdioServerParameters
from openai import APIStatusError, AsyncOpenAI, RateLimitError

from design_prompts import (BUILD_CANCELLED, BUILD_DONE_RESTART, P1, P2, P2_BUILD, P3, P4, P5, PAUSED_PREFIXES,
                            PREVIOUS_TASK, QWEN_TOOL, REQUEST_FAILED, RESTART_TOOL)
import me4_data
from preferences import load_preferences
from reply_cleanup import FALLBACK, MAX_WORDS, MAX_WORDS_ANALYSIS, clean, fit, problem, retry_note, too_long_only

ROOT = Path(__file__).resolve().parents[1]
TOOLS_SERVER = ROOT / "mcp_servers" / "tools" / "server.py"
RESULTS_DIR = ROOT / "results"
TASKS_DIR = ROOT / "tasks"    # Basics 5: qwen code folders, tasks/<name>/
INTERNAL_TOOLS = {"poll_due_alerts", "device_state", "duck_music", "mute"}  # mute: Basics 5, never offered
LLM_TIME_LIMIT = 15.0         # 7.2
NEAR_END_WORDS = 3            # 3.1.3.1.2: this many words or fewer left -> spoken
VOLUME_MIN = 30               # Basics 5
QWEN_INPUTS = 3               # 3.2.1: 1 main + 2 supplementary; stops the questions, not a cap
QUESTION_WAIT = 5.0           # 3.2.1.b.3
MAX_QUESTIONS = 2             # 3.2.1.b
PAUSE_SECS = 1.0              # "..." = a brief (1 second) pause
HISTORY_KEEP = 10             # messages of the user and the assistant (5 exchanges); kept tool messages extra
SEARCH_TOOLS = ("lookup", "query", "read_document", "web_search")   # FINALv7 Basics 5: last 2 results stay
SEARCHES_KEPT = 2
DOC_TOOLS = ("lookup", "query", "read_document")   # FINALv17 K2: the ME4 tools, offered on every call
REPEATED = "Already done; the result is above. Use a different query or tool."   # FINALv17 K3
OPENROUTER_URL = "https://openrouter.ai/api/v1"
# OpenRouter providers in order: Cerebras first, Groq as the backup, no others (allow_fallbacks False).
PROVIDERS = [p.strip() for p in os.getenv("LLM_PROVIDER_ORDER", "cerebras,groq").split(",") if p.strip()]

LOCAL_TOOLS = [
    {"type": "function", "function": {
        "name": QWEN_TOOL,
        "description": "Start a complex multi-step task on the coding agent (qwen code), e.g. building a "
                       "website, writing a program, or researching a topic.",
        # No "goal": the task is the user's own inputs (Q, 3.2.1.d); a required goal the model left out made
        # Groq refuse the whole call (Pi run 2026-11-06 13:20).
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "a short name for the folder of the result, two or three "
                                                      "words, e.g. cebu-itinerary"}}}}},
    {"type": "function", "function": {
        "name": "task_status",
        "description": "Report the progress of every complex task (qwen code build): its number, status, files and the "
                       "user's inputs it was given.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "cancel_task", "description": "Cancel a running complex task (qwen code build).",
        "parameters": {"type": "object", "properties": {
            "number": {"type": "integer", "description": "the build's number (#n in the device state); leave it "
                                                         "out only when just one build is running"}}}}},
    {"type": "function", "function": {
        "name": RESTART_TOOL,
        "description": "Restart a qwen code build with a change the user asked for. Only call it after the user said "
                       "yes to restarting it.",
        "parameters": {"type": "object", "properties": {
            "number": {"type": "integer", "description": "the build's number (#n in the device state)"},
            "change": {"type": "string", "description": "the user's change, word for word as they said it"}},
            "required": ["number", "change"]}}},
    {"type": "function", "function": {
        "name": "lookup",
        "description": "Find the exact names in the user's documents (the database in <documents>) that match some "
                       "words: products, branches, courses, people, stores, in every table. Use it before a query "
                       "that names something. Also says when the files disagree about it.",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "the words to look for, e.g. Coca-Cola 330 ml"}},
            "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "query",
        "description": "Run one SQL SELECT on the user's documents (the tables listed in <documents>): exact rows, "
                       "prices, counts, sums, averages, maximums, comparisons, dates. Returns the column names and "
                       "at most 50 rows; if no row matches a name, the closest names.",
        "parameters": {"type": "object", "properties": {
            "sql": {"type": "string", "description": "one SQLite SELECT; table and column names as listed in "
                                                     "<documents>, names copied exactly from lookup"}},
            "required": ["sql"]}}},
    {"type": "function", "function": {
        "name": "read_document",
        "description": "Read the whole text of one of the text documents listed in <documents> (branch directory, "
                       "curriculum, course flowchart, org chart).",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "the document's name as listed in <documents>"}},
            "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "deactivate", "description": "Turn the assistant off; it then only listens for the wake word.",
        "parameters": {"type": "object", "properties": {}}}},
]

LOCAL_EXAMPLES: dict[str, list[str]] = {}
QUIET_WORDS = {"quiet", "quiet please"}   # Basics 5: matched by the program, never sent to the LLM
TRAILING_IGNORE = re.compile(r"(?:\s*IGNORE[.!]*)+\s*$")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_ORDER = itertools.count(1)           # FINALv11 1.1.6: which request is the newest


def sentences(text: str) -> list[str]:
    return [s for s in SENTENCE_END.split(text.strip()) if s]


# --- queues (Basics 2-4) -------------------------------------------------------------------------

@dataclass
class Request:
    inputs: list                      # the user inputs combined into this request (Q)
    number: int | None = None
    task: str = ""                    # Tool running | Pending LLM call | Reply in script queue
    messages: list = field(default_factory=list)  # tool calls and tool results of this request
    on_tool_result: bool = False      # the next LLM call is on a tool result
    tool_task: asyncio.Task | None = None
    qwen: object = None               # QwenCodeTask while qwen code runs for it
    detached: bool = False            # a new input took over while the LLM was working on it
    launched: asyncio.Event = field(default_factory=asyncio.Event)
    drafted: asyncio.Event = field(default_factory=asyncio.Event)
    hold: asyncio.Event | None = None # 1.1.2.1: its output waits for the P2 call on a new input
    from_qwen: bool = False           # its next LLM call is on a finished qwen code task
    from_analysis: bool = False       # ... on a finished analyze_documents task (FINALv10: 100 words)
    order: int = field(default_factory=lambda: next(_ORDER))   # FINALv11 1.1.6: newest = highest

    def searched(self) -> bool:
        """FINALv11 Basics 6 (C): this request called a document tool or web_search (FINALv17)."""
        return any(c["function"]["name"] in SEARCH_TOOLS
                   for m in self.messages for c in (m.get("tool_calls") or []))

    @property
    def text(self) -> str:
        return " ".join(self.inputs)


@dataclass
class ScriptItem:
    request: Request
    text: str
    status: str                       # speaking | paused | spoken | to be spoken
    cursor: int = 0                   # sentence being / last spoken
    reached: int = 0                  # words of the text spoken so far
    stopping: bool = False            # Basics 5: "quiet" stopped it (no near-end rule)

    @property
    def number(self):
        return self.request.number


@dataclass
class Output:
    kind: str                         # ignore | tool | reply | error
    text: str = ""
    calls: list = field(default_factory=list)   # [{"id", "name", "arguments"}]
    raw: str = ""                     # the model's text as it came (logged on IGNORE)


class SimSpeaker:
    """Text-level TTS: prints the words at `wps`; the voice uses Piper instead (voice_agent.py)."""

    def __init__(self, agent_log, wps: float = 2.5):
        self.log, self.wps = agent_log, wps

    async def speak(self, text: str, stop: asyncio.Event) -> int:
        if text.startswith("..."):
            try:                                   # user speech cuts the pause short
                await asyncio.wait_for(stop.wait(), timeout=PAUSE_SECS)
                return 0
            except asyncio.TimeoutError:
                text = text[3:]
        words, said = text.split(), 0
        while said < len(words) and not stop.is_set():
            said += 1
            try:
                await asyncio.wait_for(stop.wait(), timeout=1 / self.wps)
            except asyncio.TimeoutError:
                pass
        return said


def make_llm(args):
    if args.llm == "openrouter":
        return AsyncOpenAI(api_key=os.getenv("OPENROUTER_API_KEY"), base_url=os.getenv("LLM_BASE_URL") or OPENROUTER_URL,
                           max_retries=0, timeout=LLM_TIME_LIMIT), os.getenv("LLM_MODEL") or "openai/gpt-oss-120b"
    if args.llm == "qwen":
        return AsyncOpenAI(api_key=os.getenv("QWEN_API_KEY"), base_url=os.getenv("QWEN_BASE_URL"),
                           max_retries=0, timeout=LLM_TIME_LIMIT), os.getenv("QWEN_MODEL")
    return AsyncOpenAI(api_key=os.getenv("GROQ_API_KEY"),
                       base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                       max_retries=0, timeout=LLM_TIME_LIMIT), args.model


class Agent:
    def __init__(self, args, speaker=None, log=print):
        self.args, self.log = args, log
        self.speaker = speaker or SimSpeaker(self._log, args.words_per_sec)
        self.llm, self.model = make_llm(args)
        self.t0 = time.monotonic()
        self.numbers = 0
        self.requests: list[Request] = []     # request queue
        self.script: list[ScriptItem] = []    # script queue
        self.history: list[dict] = []
        self.user_talking = False
        self.phase = None                     # analyzing | calling | drafting (LLM is working)
        self.fg: Request | None = None        # the request being worked on now
        self.fg_task: asyncio.Task | None = None
        self.speech = None                    # what TTS says now: script | sorry | alert | ack | question | announce
        self.speaking_item: ScriptItem | None = None
        self.stop_speech = asyncio.Event()
        self.tts_lock = asyncio.Lock()
        self.input_lock = asyncio.Lock()
        self.alert_checking = False
        self.qwen_stage: Request | None = None
        self.stage_checking = False
        self.stage_added = False              # 4.2.2: an input was added to Q (a new acknowledgment is needed)
        self.stage_cancelled = False          # 3.2.1.c: P2 said <cancel>
        self.jobs: list = []
        self.job_n = 0
        self.wake = asyncio.Event()
        self.background: list[asyncio.Task] = []
        self.on_deactivate = None             # voice_agent.py
        self.on_speech = None                 # tests: (kind, number, spoken text, finished)
        self.last_input = ""

    # --- setup ---------------------------------------------------------------------------------

    async def start(self):
        self.client = Client(StdioServerParameters(command=sys.executable, args=[str(TOOLS_SERVER)],
                                                   env=dict(os.environ)))
        await self.client.__aenter__()
        listed = (await self.client.list_tools()).tools
        self.tools = {t.name: {"type": "function", "function": {
            "name": t.name, "description": t.description or "", "parameters": t.input_schema}}
            for t in listed if t.name not in INTERNAL_TOOLS}
        for t in LOCAL_TOOLS:
            self.tools[t["function"]["name"]] = t
        from embedder import Embedder
        from router import ToolRouter
        from tool_catalog import TOOLS as CATALOG
        catalog = {n: {"description": t["function"]["description"],
                       "examples": CATALOG.get(n, {}).get("examples", []) or LOCAL_EXAMPLES.get(n, [])}
                   for n, t in self.tools.items()}
        self.router = ToolRouter(Embedder(), catalog, top_k=self.args.top_k, threshold=self.args.threshold)
        via = f"openrouter, providers {' then '.join(PROVIDERS)}" if self.args.llm == "openrouter" else self.args.llm
        self._log(f"model {self.model} ({via}), {len(self.tools)} tools, router top-{self.args.top_k}")
        self.background = [asyncio.create_task(self._alerts()), asyncio.create_task(self._scheduler())]

    async def close(self):
        for t in self.background:
            t.cancel()
        for job in self.jobs:
            await job.cancel()
        import qwen_wall
        await qwen_wall.relay.close()
        await self.client.__aexit__(None, None, None)

    def _log(self, msg: str):
        self.log(f"{time.monotonic() - self.t0:7.1f}s  {msg}")

    async def call_tool(self, name: str, arguments: dict) -> str:
        res = await self.client.call_tool(name, arguments)
        return " ".join(c.text for c in res.content if hasattr(c, "text"))

    # --- numbers and queues ----------------------------------------------------------------------

    def _number(self, req: Request, new: bool = False):
        """Basics 2: a number at the first tool call or reply; new=True: the latest number (3.1.3.1.2)."""
        if req.number is None or new:
            self.numbers += 1
            req.number = self.numbers
        if req not in self.requests:
            self.requests.append(req)

    def _remove(self, req: Request):
        if req in self.requests:
            self.requests.remove(req)
        self.script = [s for s in self.script if s.request is not req]

    def queues(self) -> str:
        reqs = ", ".join(f"#{r.number} {r.task or '-'}" for r in sorted(self.requests, key=lambda r: -r.number))
        items = ", ".join(f"#{s.number} {s.status}" for s in sorted(self.script, key=lambda s: -s.number))
        return f"requests [{reqs}] script [{items}]"

    def _wake(self):
        self.wake.set()

    def busy(self) -> bool:
        return bool(self.user_talking or self.fg or self.phase or self.speech or self.tts_lock.locked()
                    or self.qwen_stage or self.input_lock.locked())

    def _talking(self) -> bool:
        """TTS is speaking a script item."""
        return bool(self.speech == "script" and self.speaking_item and self.speaking_item.status == "speaking")

    async def _pause_talking(self):
        """3.1.3.1.2: stop TTS; the item being spoken is paused with the latest number (or spoken when
        3 words or fewer are left: _speak_item)."""
        item = self.speaking_item
        item.status = "paused"
        self._number(item.request, new=True)
        self.stop_speech.set()
        self._log(f"[LLM output while talking: TTS stopped, #{item.number} paused]")
        async with self.tts_lock:                    # until TTS has stopped and the cursor is updated
            pass

    # --- 1.2 transcribed word ----------------------------------------------------------------------

    def on_words(self):
        self.user_talking = True                     # 1.1.1.1: busy from the first word; 1.2.3 / 1.2.4: TTS keeps talking

    def no_input(self):
        """The user's speech ended without a transcript."""
        self.user_talking = False
        self._wake()

    # --- 1.1 input ---------------------------------------------------------------------------------

    def on_input(self, text: str):
        asyncio.create_task(self._input(text))

    async def _input(self, n: str):
        async with self.input_lock:
            self.user_talking = False
            self._log(f"USER: {n}")
            if self.is_quiet(n):                     # Basics 5: "quiet" only stops speech, no LLM call
                await self._stop_speaking()
            elif self.qwen_stage:                    # 3.2.1.c: TTS keeps talking while P2 decides
                await self._stage_input(n)
            elif self.speech == "sorry":             # 1.1.3
                self._log("[dropped: 'Sorry, that request failed' is being spoken]")
            elif self.speech == "alert" or await self._alarm_sounding():   # 1.1.5
                await self._p3(n)
            elif self.phase == "analyzing":           # 1.1.2.1 (its own P2 check)
                await self._llm_working(n)
            else:
                if self.phase == "calling":           # 1.1.2.2: wait for the launch; a build goes to 3.2.1.c
                    self.fg.detached = True
                    await self.fg.launched.wait()
                    if self.qwen_stage:
                        await self._stage_input(n)
                        self._wake()
                        return
                merged, checked = await self._merge_earlier(n)   # FINALv11 1.1.6 (D)
                if merged:
                    pass
                elif self.phase:                      # 1.1.2
                    await self._llm_working(n, checked)
                else:                                 # 1.1.1; 1.1.5: TTS keeps talking
                    if self._talking():
                        self._log(f"[TTS keeps talking (#{self.speaking_item.number}) while the LLM decides]")
                    self._detach_tool_wait()
                    self._start(Request([n]))
        self._wake()

    # --- 1.1.6 an earlier request isn't spoken yet (FINALv11, D) ---------------------------------------

    def _unspoken(self) -> Request | None:
        """R: the newest request from a user input whose reply hasn't started being spoken (tool running, an
        analyze_documents task included; reply being drafted; Pending LLM call; reply "to be spoken").
        Never a qwen code build or a build's result, never a paused or speaking reply."""
        started = {id(x.request) for x in self.script if x.status in ("speaking", "paused", "spoken")}
        cands = []
        if self.fg and self.fg is not self.qwen_stage:
            cands.append(self.fg)
        cands += [r for r in self.requests if r.task in ("Tool running", "Pending LLM call", "Reply in script queue")]
        cands = [r for r in cands
                 if id(r) not in started
                 and not (r.qwen and not r.qwen.analysis)
                 and not (r.from_qwen and not r.from_analysis)
                 and r is not self.qwen_stage]
        return max(cands, key=lambda r: r.order) if cands else None

    async def _merge_earlier(self, n: str) -> tuple[bool, Request | None]:
        """1.1.6: P2 on R and N. While P2 decides, R goes on but its reply is not spoken (R is detached: its
        reply waits as "to be spoken", and nothing is spoken while an input is being handled).
        <yes>: R is dropped and R + N go to 1.1.1 as one input. <no> or a failed call: R goes on."""
        r = self._unspoken()
        if r is None:
            return False, None
        r.detached = True
        related = await self._related(r.text, n)
        self._log(f"[P2 (1.1.6): {n!r} related to #{r.number or '-'} {r.text!r}: "
                  f"{'failed, as no' if related is None else 'yes' if related else 'no'}]")
        if not related:
            return False, r
        drop = [r] + [x for x in self.requests if x is not r and x.text == r.text and x.qwen is None
                      and id(x) not in {id(i.request) for i in self.script if i.status in ("speaking", "paused")}]
        for x in drop:
            await self._drop(x)
        self._log(f"[#{r.number or '-'} dropped, combined with the new input] {self.queues()}")
        self._start(Request(list(r.inputs) + [n]))
        return True, r

    async def _drop(self, r: Request):
        """1.1.6.1: its tool result and reply are thrown away, an analyze_documents task is cancelled, it leaves
        both queues (its number is not used again)."""
        if self.fg is r:
            self.fg_task.cancel()
            self.fg, self.phase = None, None
        if r.tool_task and not r.tool_task.done():
            r.tool_task.cancel()
        if r.qwen is not None:
            r.qwen.answered = True                   # not listed in the device state any more
            await r.qwen.cancel()
        self._remove(r)

    async def _alarm_sounding(self) -> bool:
        try:
            return "an alarm is ringing" in await self.call_tool("device_state", {})
        except Exception:
            return False

    async def _p3(self, n: str):
        out = await self._text_call(P3, n)
        self._log(f"[P3: {out}]")
        if out is not None and "stop_alarm" in out:
            self._log(f"[stop_alarm: {await self.call_tool('stop_alarm', {})}]")

    async def _related(self, a: str, b: str) -> bool | None:
        """P2; None when the call fails."""
        out = await self._text_call(P2, f"Input 1: {a}\nInput 2: {b}")
        return None if out is None else "yes" in out.lower()

    async def _llm_working(self, n: str, checked: Request | None = None):
        r = self.fg
        if self.phase == "analyzing":                 # 1.1.2.1
            r.hold = asyncio.Event()                  # P keeps being analyzed while P2 runs
            # FINALv11: P was already checked against N in 1.1.6 (<no>), so no second P2 call
            related = False if r is checked else await self._related(r.text, n)
            if related is None:                       # 1.1.2.1.3: N fails, P goes on as usual
                self._log(f"[P2 failed: {n!r} fails; #{r.number or '-'} goes on]")
                r.hold.set()
                r.hold = None
                await self._say(REQUEST_FAILED, "sorry")
                return
            self.fg_task.cancel()
            self.fg, self.phase = None, None
            self._log(f"[P2: {n!r} related to {r.text!r}: {'yes' if related else 'no'}]")
            if related:
                r.inputs.append(n)
                r.messages, r.on_tool_result = [], False
                self._start(r)
            else:
                self._number(r)
                r.task = "Pending LLM call"
                self._log(f"[#{r.number} Pending LLM call] {self.queues()}")
                self._start(Request([n]))
        elif self.phase == "calling":                 # 1.1.2.2
            r.detached = True
            await r.launched.wait()
            if self.qwen_stage:
                await self._stage_input(n)
            else:
                self._start(Request([n]))
        elif self.phase == "drafting":                # 1.1.2.3
            r.detached = True
            await r.drafted.wait()
            self._start(Request([n]))

    def _detach_tool_wait(self):
        """A new input in the normal state while a tool runs for the request being worked on: that
        request waits in the queue (Tool running) and the new input is worked on."""
        r = self.fg
        if r and r.tool_task and not r.tool_task.done():
            r.detached = True
            r.task = "Tool running"
            self.fg_task.cancel()
            self.fg = None
            self._log(f"[#{r.number} Tool running] {self.queues()}")

    def _start(self, req: Request):
        self.fg = req
        req.detached, req.hold = False, None
        req.launched, req.drafted = asyncio.Event(), asyncio.Event()
        self.phase = "analyzing"
        self.fg_task = asyncio.create_task(self._work(req))

    # --- 1.1.1 -> 3 -> 4 / 5 ------------------------------------------------------------------------

    async def _work(self, req: Request):
        launched, drafted = req.launched, req.drafted    # this run's events (a restart makes new ones)
        try:
            if req.tool_task and not req.tool_task.done():      # 6.1.2: proceed until it is done
                self.phase = None
                await asyncio.shield(req.tool_task)
            while True:
                out = await self._p1(req)
                if req.hold:                                     # 1.1.2.1: a P2 call on a new input runs
                    await req.hold.wait()
                if not req.on_tool_result and out.kind in ("tool", "reply") and self._talking():
                    await self._pause_talking()                  # 3.1.3.1.2
                if out.kind == "error":                          # 7
                    await self._fail(req)
                    return
                if out.kind == "ignore":                         # 3.1.2 (also on a tool result)
                    self._log(f"[IGNORE] raw: {out.raw}")
                    self._remove(req)
                    return
                if out.kind == "reply":                          # 5, after the cleanup (Basics 6)
                    text = await self._cleaned_reply(req, out.text)
                    if text is None:
                        self._log("[IGNORE]")
                        self._remove(req)
                        return
                    await self._reply(req, text)
                    return
                qwen = next((c for c in out.calls if c["name"] == QWEN_TOOL), None)
                if qwen:                                         # 3.2.1
                    await self._qwen(req, qwen)
                    return
                restart = next((c for c in out.calls if c["name"] == RESTART_TOOL), None)
                if restart and (job := self._job_of(restart)):   # 4.4: the user said yes to a restart
                    await self._restart(req, job, restart)
                    return
                req.tool_task = asyncio.create_task(self._run_tools(req, out.calls))   # 4.1
                self._number(req)
                req.task = "Tool running"
                self.phase = None
                req.launched.set()
                self._log(f"[#{req.number} tool call: {', '.join(c['name'] + c['arguments'] for c in out.calls)}]")
                if req.detached:                                 # 1.1.2.2
                    self._log(f"[#{req.number} Tool running] {self.queues()}")
                    return
                await asyncio.shield(req.tool_task)              # 4.2, then 4.3
        except asyncio.CancelledError:
            pass
        finally:
            if self.fg_task is asyncio.current_task():   # not when it was cancelled and restarted
                self.fg, self.phase = None, None
            launched.set()
            drafted.set()
            self._wake()

    def _building(self) -> bool:
        return any(j.result.status == "running" for j in self.jobs)

    async def _cleaned_reply(self, req: Request, text: str) -> str | None:
        """Basics 6 on a P1 reply: asked once more on junk, reasoning or over 60 words (100 on an
        analyze_documents result or after search_docs / web_search, FINALv11 C), with a note saying what was
        wrong (A). Still too long: the whole sentences that fit (B); junk, reasoning or empty: "Done."
        None: nothing left to say (IGNORE)."""
        building = self._building() and not req.from_qwen
        limit = MAX_WORDS_ANALYSIS if (req.from_analysis or req.searched()) else MAX_WORDS
        out = clean(text, building)
        if why := problem(out, limit):
            note = retry_note(why, out, limit)
            self._log(f"[reply cleanup: {why}; asking once more: {note!r}]")
            again = await self._p1(req, retry=(out, note))
            if req.hold:
                await req.hold.wait()
            if again.kind == "ignore":
                return None
            out = clean(again.text, building) if again.kind == "reply" else ""
            if out and too_long_only(out, limit):
                self._log(f"[reply cleanup: still {len(out.split())} words; saying the sentences that fit]")
                out = fit(out, limit)
            elif not out or problem(out, limit):
                out = FALLBACK
        return out or None

    async def _clean_text_call(self, system: str, user: str) -> str | None:
        """Basics 6 on a P4 question or P5 acknowledgment. None when the call fails."""
        out = await self._text_call(system, user)
        if out is None:
            return None
        out = clean(out, self._building())
        if why := problem(out):
            note = retry_note(why, out)
            self._log(f"[reply cleanup: {why}; asking once more: {note!r}]")
            again = await self._text_call(system, user, retry=(out, note))
            out = clean(again, self._building()) if again else ""
            if out and too_long_only(out):
                out = fit(out)
            elif not out or problem(out):
                out = FALLBACK
        return out

    async def _run_tools(self, req: Request, calls: list):
        req.messages.append({"role": "assistant", "content": None, "tool_calls": [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
            for c in calls]})
        done = {(f["function"]["name"], f["function"]["arguments"]) for m in req.messages[:-1]
                for f in (m.get("tool_calls") or [])}
        for c in calls:
            try:
                args = json.loads(c["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            try:
                if (c["name"], c["arguments"]) in done:                # FINALv17 K3: a repeated identical call
                    result = REPEATED
                elif c["name"] == "mute":                                # Basics 5
                    result = "The mute tool is not available."
                elif c["name"] == "set_volume" and (refusal := await self._volume_refusal(args)):
                    result = refusal
                elif c["name"] in {t["function"]["name"] for t in LOCAL_TOOLS}:
                    result = await self._local(c["name"], args)
                else:
                    result = await self.call_tool(c["name"], args)
            except Exception as e:
                result = f"Tool error: {e}"
            done.add((c["name"], c["arguments"]))
            shown = result if len(result) <= 700 or c["name"] == "web_search" \
                else result[:700] + f"... ({len(result)} characters)"      # FINALv20 S5: web_search in full
            self._log(f"[#{req.number} tool result {c['name']}: {shown}]")
            req.messages.append({"role": "tool", "tool_call_id": c["id"], "content": result})
        req.on_tool_result = True
        req.task = "Pending LLM call"

    async def _volume_refusal(self, args: dict) -> str | None:
        """Basics 5: set_volume refuses a level below VOLUME_MIN."""
        level, change = args.get("level", -1), args.get("change", 0)
        try:
            level, change = int(level), int(change)
        except (TypeError, ValueError):
            return None
        if level < 0 and change:
            m = re.search(r"volume (\d+) percent", await self.call_tool("device_state", {}))
            level = int(m[1]) + change if m else -1
        if 0 <= level < VOLUME_MIN:
            return f"Refused: the volume can't go below {VOLUME_MIN} percent."
        return None

    @staticmethod
    def is_quiet(text: str) -> bool:
        """Basics 5: the whole input is "quiet" or "quiet please" (case and punctuation ignored)."""
        return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split()) in QUIET_WORDS

    async def _stop_speaking(self):
        """Basics 5 ("quiet", run by the program, never by the LLM): TTS stops at once; the item being spoken
        and every paused or to-be-spoken item leave both queues; the spoken part of each goes into the
        history. A qwen code question or acknowledgment being spoken stops too (3.2.1.c: the build goes on).
        Requests with a tool running or a pending LLM call stay. Nothing is said afterwards."""
        stopped = ""
        if self._talking():
            self.speaking_item.stopping = True
            self.stop_speech.set()
            async with self.tts_lock:                # until TTS has stopped and the spoken part is known
                pass
        elif self.speech in ("question", "ack"):
            stopped = "the question" if self.speech == "question" else "the acknowledgment"
            self.stop_speech.set()
        items = [s for s in self.script if s.status in ("speaking", "paused", "to be spoken")]
        for item in items:
            spoken = " ".join(item.text.split()[:item.reached]).lstrip(".")
            if spoken:
                self._add_history(item.request, spoken)
            self._remove(item.request)
        if not items and not stopped:
            self._log("[quiet: nothing speaking or waiting, ignored]")
        else:
            self._log(f"[quiet: TTS stopped{', ' + stopped if stopped else ''}; {len(items)} item(s) removed] "
                      f"{self.queues()}")

    @staticmethod
    def _relative(path) -> str:
        """Basics 5: only the path inside the kit folder."""
        try:
            return str(Path(path).resolve().relative_to(ROOT))
        except ValueError:
            return Path(path).name

    @staticmethod
    def _inputs_text(job) -> str:
        return " | ".join(repr(i) for i in job.inputs)

    def _qwen_lines(self) -> str:
        """Basics 5: each qwen code task's number, status, folder and inputs, for the device state."""
        out = []
        for job in self.jobs:
            r = job.result
            if job.analysis and getattr(job, "answered", False):    # FINALv9 Basics 5: answer spoken, not listed
                continue
            if job.analysis:
                out.append(f"qwen code task #{job.number} (analyze_documents) "
                           + (f"going through the documents ({job.elapsed() / 60:.0f} minutes so far)"
                              if r.status == "running" else r.status) + f", question: {self._inputs_text(job)}.")
            elif r.status == "running":
                out.append(f"qwen code task #{job.number} building ({job.elapsed() / 60:.0f} minutes so far), "
                           f"its files go in {self._relative(job.folder)}, inputs: {self._inputs_text(job)}.")
            else:
                out.append(f"qwen code task #{job.number} {r.status}, its files are in {self._relative(job.folder)}, "
                           f"inputs: {self._inputs_text(job)}.")
        return " ".join(out)

    def _job_of(self, call: dict):
        """The build a restart_task call names (the latest one with that number), or None."""
        try:
            n = int(json.loads(call["arguments"] or "{}").get("number"))
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
        return next((j for j in reversed(self.jobs) if j.number == n), None)

    def _build_list(self, jobs) -> str:
        return " and ".join(f"#{j.number} ({j.folder.name})" for j in jobs)

    async def _local(self, name: str, args: dict) -> str:
        if name == "lookup":                                         # FINALv17 K2
            return await asyncio.to_thread(me4_data.lookup, str(args.get("text") or ""))
        if name == "query":
            return await asyncio.to_thread(me4_data.query, str(args.get("sql") or ""))
        if name == "read_document":
            return await asyncio.to_thread(me4_data.read_document, str(args.get("name") or ""))
        if name == "task_status":                                    # every build, with its inputs
            if not self.jobs:
                return "No task has been started."
            return " ".join(f"Build #{j.number} ({j.folder.name}): {j.status_text()} Folder: {self._relative(j.folder)}. "
                            + (f"Published on GitHub Pages: {j.published} " if getattr(j, "published", "") else "")
                            + f"Inputs: {self._inputs_text(j)}." for j in self.jobs)
        if name == "cancel_task":
            running = [j for j in self.jobs if j.result.status == "running"]
            if not running:
                return "No task is running."
            number = args.get("number")
            if number is None:
                if len(running) > 1:                                 # unclear which one: the LLM asks
                    return (f"Not cancelled: {len(running)} builds are running, {self._build_list(running)}. "
                            f"Ask the user which one to cancel.")
                job = running[0]
            else:
                try:
                    job = next((j for j in running if j.number == int(number)), None)
                except (TypeError, ValueError):
                    job = None
                if job is None:
                    return f"Not cancelled: no build #{number} is running. Running: {self._build_list(running)}."
            await job.cancel()
            return (f"Cancelled build #{job.number} ({job.folder.name}). The files written so far stay in "
                    f"{self._relative(job.folder)}. Reply briefly, for example: Cancelled the {job.folder.name.replace('-', ' ')} build.")
        if name == RESTART_TOOL:                                    # only when the number names no build
            return "Not restarted: there is no build with that number."
        if name == "deactivate":
            if self.on_deactivate:
                self.on_deactivate()
            return "The assistant is turning off."
        return f"Unknown tool {name}."

    def _p1_messages(self, req: Request, state: str, context: str = "", retry: tuple | None = None) -> list:
        prefs = "; ".join(load_preferences()) or "none"
        system = f"{P1}\n<device_state>{state}</device_state>\n<user_preferences>{prefs}</user_preferences>"
        if context:                                                  # FINALv17 K2: the documents block
            system += f"\n<documents>\n{context}\n</documents>"
        if unanswered := self._unanswered(req):                     # FINALv11 Basics 3 (E)
            system += "\n<unanswered_inputs>\n" + "\n".join(f"- {t}" for t in unanswered) + "\n</unanswered_inputs>"
        messages = [{"role": "system", "content": system}, *self._history_window(),
                    {"role": "user", "content": req.text}, *req.messages]
        if retry:                                                    # FINALv11 Basics 6 (A): only in this call
            messages += [{"role": "assistant", "content": retry[0]}, {"role": "user", "content": retry[1]}]
        return messages

    def _unanswered(self, req: Request) -> list[str]:
        """FINALv11 Basics 3 (E): the inputs of the other requests in the request queue, oldest first; not qwen
        code tasks (builds and analyze_documents are in the device state)."""
        out = []
        for r in sorted(self.requests, key=lambda r: r.order):
            if r is req or r.qwen or r.from_qwen or r.text == req.text or r.text in out:
                continue
            out.append(r.text)
        return out

    # --- history (FINALv7 Basics 5: the last 2 search results stay, with their tool calls) -------------------

    def _history_window(self) -> list:
        """The last HISTORY_KEEP user / assistant messages, with the tool messages kept between them."""
        users = [i for i, m in enumerate(self.history) if m["role"] == "user"]
        start = users[-(HISTORY_KEEP // 2)] if len(users) > HISTORY_KEEP // 2 else 0
        return self.history[start:]

    def _add_history(self, req: Request, reply: str):
        kept = []
        for m in req.messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                calls = [c for c in m["tool_calls"] if c["function"]["name"] in SEARCH_TOOLS]
                if calls:
                    ids = {c["id"] for c in calls}
                    kept.append({"role": "assistant", "content": None, "tool_calls": calls})
                    kept += [t for t in req.messages if t["role"] == "tool" and t.get("tool_call_id") in ids]
        self.history += [{"role": "user", "content": req.text}, *kept, {"role": "assistant", "content": reply}]
        results = [m for m in self.history if m["role"] == "tool"]
        for old in results[:-SEARCHES_KEPT]:                         # older search results are removed
            self.history.remove(old)
            for m in self.history:
                if m["role"] == "assistant" and m.get("tool_calls"):
                    m["tool_calls"] = [c for c in m["tool_calls"] if c["id"] != old["tool_call_id"]]
            self.history = [m for m in self.history if not (m["role"] == "assistant" and "tool_calls" in m
                                                            and not m["tool_calls"])]

    def _kept_searches(self) -> str:
        """The search results kept in the history, for a build (FINALv7 Basics 5: "From the conversation")."""
        calls = {c["id"]: c["function"] for m in self.history if m.get("tool_calls") for c in m["tool_calls"]}
        out = []
        for m in self.history:
            if m["role"] == "tool" and m["tool_call_id"] in calls:
                f = calls[m["tool_call_id"]]
                out.append(f"{f['name']}({f['arguments']}):\n{m['content']}")
        return "\n\n".join(out)

    def _route(self, req: Request, state: str, docs: bool = False) -> list:
        from router import with_state_tools
        route = self.router.route(req.text, previous=self.last_input or None)
        names, _ = with_state_tools(route.tools, state)
        doc_tools = list(DOC_TOOLS)                                  # FINALv17 K2
        names = [n for n in names if n not in doc_tools] + (doc_tools if docs else [])
        names.append("web_search")                                   # FINALv10 Basics 5: always offered
        names += [m["function"]["name"] for msg in req.messages for m in (msg.get("tool_calls") or [])]
        return [self.tools[n] for n in dict.fromkeys(names) if n in self.tools]

    async def _p1(self, req: Request, retry: tuple | None = None) -> Output:
        """1.1.1: the LLM call with P1; sets the phase as the output streams in (Device States 2).
        retry: (the first output, the note), FINALv11 Basics 6 (A)."""
        self.phase = "analyzing"
        try:
            state = await self.call_tool("device_state", {})
        except Exception:
            state = ""
        state = f"{state} {self._qwen_lines()}".strip()
        state = f"{datetime.now():%A, %-d %B %Y, %-I:%M %p}. {state}"   # FINALv11 Basics 5 (H): today's date first
        try:
            context = me4_data.documents_block()                     # FINALv17 K2
        except Exception as e:                                       # noqa: BLE001
            self._log(f"[documents block failed: {e}]")
            context = ""
        messages, tools = self._p1_messages(req, state, context, retry), self._route(req, state, bool(context))
        if not req.on_tool_result:
            self.last_input = req.text
        self._log(f"[#{req.number or '-'} LLM call ({'tool result' if req.on_tool_result else 'input'}): "
                  f"{req.text!r}; tools {', '.join(t['function']['name'] for t in tools)}]")
        try:
            return await self._stream(messages, tools, req)
        except RateLimitError as e:                       # 7.1: no wait, an error at once
            self._log(f"[LLM refused (rate limit): {str(e)[:300]}]")
            return Output("error")
        except (APIStatusError, Exception) as e:          # 7.2
            if isinstance(e, asyncio.CancelledError):
                raise
            self._log(f"[LLM error: {type(e).__name__}: {str(e)[:200]}]")
            return Output("error")

    async def _stream(self, messages, tools, req: Request) -> Output:
        kw = {"tools": tools} if tools else {}
        if self.args.llm == "openrouter":
            kw["extra_body"] = {"provider": {"order": PROVIDERS, "allow_fallbacks": False}}
        stream = await self.llm.chat.completions.create(model=self.model, messages=messages, stream=True, **kw)
        text, calls, finish = "", {}, None
        async for chunk in stream:
            if not chunk.choices:
                continue
            finish = chunk.choices[0].finish_reason or finish
            d = chunk.choices[0].delta
            if d.tool_calls:
                if self.phase in ("analyzing", "drafting"):
                    self.phase = "calling"
                for tc in d.tool_calls:
                    c = calls.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                    c["id"] = tc.id or c["id"]
                    if tc.function:
                        c["name"] += tc.function.name or ""
                        c["arguments"] += tc.function.arguments or ""
            if d.content:
                text += d.content
                if self.phase == "analyzing" and not self._maybe_ignore(text, req):
                    self.phase = "drafting"
        if calls:
            return Output("tool", calls=[c | {"id": c["id"] or f"call_{i}"} for i, c in sorted(calls.items())])
        cleaned = TRAILING_IGNORE.sub("", text).strip()             # 3.1.2: a trailing IGNORE is not spoken
        raw = f"{text!r} (finish: {finish})"
        if (text.strip() and not cleaned) or (not req.on_tool_result and self._maybe_ignore(text, req)):
            return Output("ignore", raw=raw)
        if not cleaned:                                              # 3.1.2: empty counts as IGNORE
            self._log(f"[empty output: IGNORE] raw: {raw}")
            return Output("ignore", raw=raw)
        return Output("reply", cleaned)

    @staticmethod
    def _maybe_ignore(text: str, req: Request) -> bool:
        t = text.strip().strip(".!\"'").upper()
        return not req.on_tool_result and "IGNORE".startswith(t) if t else True

    async def _text_call(self, system: str, user: str, retry: tuple | None = None) -> str | None:
        """P2-P5 calls (no tools). None on an error; 7.1: a rate limit is an error at once, no wait.
        retry: (the first output, the note), FINALv11 Basics 6 (A)."""
        try:
            kw = {}
            if self.args.llm == "openrouter":
                kw["extra_body"] = {"provider": {"order": PROVIDERS, "allow_fallbacks": False}}
            messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
            if retry:
                messages += [{"role": "assistant", "content": retry[0]}, {"role": "user", "content": retry[1]}]
            res = await self.llm.chat.completions.create(model=self.model, messages=messages, **kw)
            return (res.choices[0].message.content or "").strip()
        except RateLimitError as e:
            self._log(f"[LLM refused (rate limit): {str(e)[:300]}]")
        except Exception as e:
            self._log(f"[LLM error: {type(e).__name__}: {str(e)[:200]}]")
        return None

    # --- 3.2.1 / 4.2 qwen code ------------------------------------------------------------------------

    async def _qwen(self, req: Request, call: dict, questions: bool = True):
        """3.2.1 (questions), then 4.2.2 (acknowledgment), then 4.1 (launch). questions=False: a restart (4.4)."""
        self.phase = None
        self.qwen_stage = req
        self.stage_cancelled = self.stage_added = False
        req.launched.set()
        asked: list[str] = []
        enough = lambda: len(req.inputs) >= QWEN_INPUTS                      # noqa: E731
        if questions:
            self._log(f"[qwen code called; checker: {len(req.inputs)} input(s)]")
        while questions and not enough() and len(asked) < MAX_QUESTIONS and not self.stage_cancelled:   # 3.2.1.b
            await self._hold()
            if enough() or self.stage_cancelled:
                break
            question = await self._clean_text_call(P4, "User inputs so far:\n" + "\n".join(f"- {i}" for i in req.inputs)
                                                    + "\nQuestions already asked:\n"
                                                    + ("\n".join(f"- {q}" for q in asked) or "- none"))
            if question is None:
                self.qwen_stage = None
                await self._fail(req)
                return
            await self._hold()
            if enough() or self.stage_cancelled:                             # 3.2.1.b.4
                break
            asked.append(question)                                           # counts even when interrupted
            await self._say(question, "question", interruptible=True)
            end = time.monotonic() + QUESTION_WAIT                           # 3.2.1.b.3
            while (not enough() and not self.stage_cancelled
                   and (time.monotonic() < end or self.user_talking or self.stage_checking)):
                await asyncio.sleep(0.05)
            self._log(f"[checker: {len(req.inputs)} input(s), {len(asked)} question(s) asked]")
        while not self.stage_cancelled:                                      # 4.2.2: before the launch
            await self._hold()
            if self.stage_cancelled:
                break
            self.stage_added = False
            ack = await self._clean_text_call(P5, req.text)
            await self._hold()
            if self.stage_cancelled:
                break
            if self.stage_added:                                             # Q grew during the P5 call
                continue
            if ack is None:                                                  # 4.2.2: no acknowledgment, launch
                self._log("[P5 failed: launching without an acknowledgment]")
                break
            await self._say(ack, "ack", interruptible=True)
            await self._hold()                                               # wait for the input and its P2 call
            if not self.stage_added:                                         # spoken (a <no> doesn't stop it), or quiet
                break
            self._log("[input added during the acknowledgment: a new acknowledgment]")
        self.qwen_stage = None
        if self.stage_cancelled:                                             # 3.2.1.c.3: <cancel>
            self._log(f"[qwen code task cancelled before launch: {req.text!r}]")
            self._remove(req)
            await self._say(BUILD_CANCELLED, "announce")
            return
        try:
            name = json.loads(call["arguments"] or "{}").get("name", "")
        except json.JSONDecodeError:
            name = ""
        await self._launch(req, call, name)

    async def _launch(self, req: Request, call: dict, name: str):
        """4.1: launch qwen code with Q; 4.2.1: the queue number (a restart keeps its number)."""
        folder = self._task_folder(name)
        call = {**call, "name": QWEN_TOOL, "arguments": json.dumps({"name": folder.name})}  # 3.2.1.d: Q goes to the job
        req.messages.append({"role": "assistant", "content": None, "tool_calls": [
            {"id": call["id"], "type": "function", "function": {"name": QWEN_TOOL, "arguments": call["arguments"]}}]})
        from task_agent import QwenCodeTask
        goal, kept = req.text, self._kept_searches()
        if kept:                                                     # FINALv7 Basics 5
            goal += f"\n\nFrom the conversation:\n{kept}"
        job = QwenCodeTask(folder, goal, RESULTS_DIR / "task_logs" / f"{folder.name}.jsonl",
                           max_minutes=self.args.task_minutes, sandbox=not self.args.no_sandbox,
                           context=me4_data.ME4_DIR if me4_data.ready() else None)   # FINALv17 K3
        try:
            await job.start()                                        # 4.1
        except RuntimeError as e:
            self._log(f"[qwen code could not start: {e}]")
            await self._fail(req)
            return
        self._number(req)                                            # 4.2.1
        job.number, job.inputs, job.request = req.number, list(req.inputs), req
        self.jobs.append(job)
        req.qwen = job
        req.task = "Tool running"
        mode = {"wall": "walled in, shell on", "sandbox": f"own sandbox, no shell; wall: {job.wall_problem}",
                "none": "no sandbox, no shell"}[job.mode]
        self._log(f"[#{req.number} qwen code launched in {self._relative(folder)} ({mode}): {req.text!r}] {self.queues()}")
        asyncio.create_task(self._qwen_done(req, job, call["id"]))

    async def _restart(self, yes: Request, job, call: dict):
        """4.4: the user said yes: cancel the build, then a new acknowledgment, then the build again with
        Q + the change. It keeps its number and gets a new folder. A finished build: a new one with Q + the change."""
        try:
            change = str(json.loads(call["arguments"] or "{}").get("change", "")).strip()
        except json.JSONDecodeError:
            change = ""
        self._remove(yes)                                            # the "yes" itself gets no reply
        self.phase = None
        yes.launched.set()
        old = job.request
        req = Request(list(job.inputs) + ([change] if change else []), number=job.number)
        if job.result.status == "running":
            self._log(f"[#{job.number} restart: cancelling the build, then again with {change!r}]")
            await job.cancel()
            if old is not None:
                self._remove(old)
        else:
            self._log(f"[#{job.number} restart: the build already {job.result.status}; a new build with {change!r}]")
            await self._say(BUILD_DONE_RESTART, "announce")
        await self._qwen(req, {"id": call["id"], "arguments": json.dumps({"name": job.folder.name})}, questions=False)

    @staticmethod
    def _task_folder(name: str) -> Path:
        """Basics 5: tasks/<name>/, the LLM's short name; -2, -3 ... when it is taken."""
        slug = "-".join(re.findall(r"[a-z0-9]+", name.lower()))[:40].strip("-") or "task"
        folder, n = TASKS_DIR / slug, 2
        while folder.exists():
            folder, n = TASKS_DIR / f"{slug}-{n}", n + 1
        return folder

    async def _hold(self):
        """3.2.1.c: while the user talks or an input is being assessed, do and say nothing."""
        while self.user_talking or self.stage_checking:
            await asyncio.sleep(0.05)

    async def _stage_input(self, s: str):
        """3.2.1.c: P2 on an input during the questions or the acknowledgment: <yes>, <no> or <cancel>."""
        req = self.qwen_stage
        self.stage_checking = True
        try:
            out = await self._text_call(P2_BUILD, f"Input 1: {req.text}\nInput 2: {s}")
            if out is None:                                          # 3.2.1.c.4: S fails
                self._log("[P2 (qwen code task) failed: this input fails, the task goes on]")
                await self._say(REQUEST_FAILED, "sorry")
                return
            verdict = "cancel" if "cancel" in out.lower() else "yes" if "yes" in out.lower() else "no"
            self._log(f"[P2 (qwen code task): {dict(yes='yes, added', no='no, IGNORE', cancel='cancel')[verdict]}]")
            if verdict != "no" and self.speech in ("question", "ack"):   # 3.2.1.c: <yes> / <cancel> stop it
                self.stop_speech.set()
                self._log(f"[P2 output: {'question' if self.speech == 'question' else 'acknowledgment'} stopped]")
            if verdict == "yes":
                req.inputs.append(s)
                self.stage_added = True
            elif verdict == "cancel":
                self.stage_cancelled = True
        finally:
            self.stage_checking = False

    async def _qwen_done(self, req: Request, job, call_id: str):
        r = await job.wait()
        files = ", ".join(self._relative(p) for p in r.files_written()) or "none"
        result = (f"The task {r.status}. Report: {r.summary or r.error or 'none'}. Files: {files}. "
                  f"Folder: {self._relative(job.folder)}.")
        if r.status != "cancelled" and not job.analysis and (job.folder / "index.html").is_file():   # GitHub Pages
            result += " " + await self._publish(job)
        req.messages.append({"role": "tool", "tool_call_id": call_id, "content": result})
        req.on_tool_result, req.from_qwen = True, True
        req.from_analysis = bool(job.analysis)
        req.qwen = None
        if r.status != "cancelled":
            req.task = "Pending LLM call"                            # 2.5
        else:
            self._remove(req)
        self._log(f"[#{req.number} qwen code {r.status}{'' if r.status == 'cancelled' else ': Pending LLM call'}] "
                  f"{self.queues()}")
        self._wake()

    async def _publish(self, job) -> str:
        """Every website build goes to GitHub Pages (github_publish.py); the result is added to the tool result."""
        from github_publish import PublishError, publish, save_record
        self._log(f"[#{job.number} publishing {self._relative(job.folder)} to GitHub Pages]")
        try:
            url = await asyncio.wait_for(asyncio.to_thread(publish, job.folder), timeout=120)
        except (PublishError, asyncio.TimeoutError, Exception) as e:   # noqa: BLE001
            why = str(e) or type(e).__name__
            self._log(f"[#{job.number} GitHub publish failed: {why}]")
            save_record(RESULTS_DIR / "task_logs", job.folder.name, error=why)
            return f"Publishing the website to GitHub Pages failed: {why}."
        job.published = url
        self._log(f"[#{job.number} published: {url}]")
        save_record(RESULTS_DIR / "task_logs", job.folder.name, url=url)
        return f"The website was published on GitHub Pages at {url} (it can take a minute or two to appear)."

    # --- 5 reply, speech ----------------------------------------------------------------------------

    async def _reply(self, req: Request, text: str):
        self._number(req)
        req.task = "Reply in script queue"
        if req.detached:                                             # 1.1.2.3
            self.script.append(ScriptItem(req, PREVIOUS_TASK + text, "to be spoken"))
            self.phase = None
            req.drafted.set()
            self._log(f"[#{req.number} to be spoken] {self.queues()}")
            return
        if self.user_talking or self.speech:                         # 5.1: TTS or the user is talking
            self.script.append(ScriptItem(req, text, "to be spoken"))
            self.phase = None
            req.drafted.set()
            self._log(f"[#{req.number} to be spoken (someone is talking)] {self.queues()}")
            return
        item = ScriptItem(req, text, "speaking")
        self.script.append(item)
        self.phase = None
        req.drafted.set()
        await self._speak_item(item)

    async def _speak_item(self, item: ScriptItem, prefix: str = ""):
        async with self.tts_lock:
            if item.status == "paused" and not prefix:
                return
            item.status = "speaking"
            self.speech, self.speaking_item = "script", item
            self.stop_speech.clear()
            parts = sentences(item.text)
            rest = " ".join(parts[item.cursor:])
            said = await self.speaker.speak(prefix + rest, self.stop_speech)
            said = max(0, said - len(prefix.split()))
            self.speech, self.speaking_item = None, None
            done, start = said >= len(rest.split()), item.cursor
            item.reached = max(item.reached, sum(len(p.split()) for p in parts[:start]) + said)
            left = len(item.text.split()) - item.reached
            if not done and not item.stopping and left <= NEAR_END_WORDS:   # 3.1.3.1.2: near the end = spoken
                self._log(f"[#{item.number} interrupted with {left} word(s) left: spoken]")
                done = True
            spoken = " ".join(rest.split()[:said])
            for i in range(start, len(parts)):              # the cursor: the sentence reached
                n = len(parts[i].split())
                if said < n:
                    item.cursor = i
                    break
                said -= n
            self._spoken(f"#{item.number}", prefix + spoken + ("" if done else " —"), done)
            if done:                                         # 5.3
                item.status = "spoken"
                self._remove(item.request)
                self._add_history(item.request, item.text.lstrip("."))
                for job in self.jobs:                        # FINALv9 Basics 5: an analysis's answer was spoken
                    if job.analysis and job.request is item.request and job.result.status != "running":
                        job.answered = True
            elif item.status != "paused":
                item.status = "paused"
        self._wake()

    async def _say(self, text: str, kind: str, interruptible: bool = False):
        """Speech that is no script item (sorry, alert, ack, question); only a question can be interrupted."""
        async with self.tts_lock:
            self.speech = kind
            stop = self.stop_speech if interruptible else asyncio.Event()
            stop.clear()
            said = await self.speaker.speak(text, stop)
            self._spoken(kind, text if said >= len(text.split()) else " ".join(text.split()[:said]) + " —", True)
            self.speech = None
        self._wake()

    def _spoken(self, who: str, text: str, done: bool):
        self._log(f"AGENT ({who}): {text}")
        if self.on_speech:
            self.on_speech(who, text, done)

    async def _fail(self, req: Request):
        self._remove(req)                                            # 7.2
        await self._say(REQUEST_FAILED, "sorry")

    def announce(self, text: str):
        asyncio.create_task(self._say(text, "announce"))

    # --- 2 alerts ------------------------------------------------------------------------------------

    async def _alerts(self):
        while True:
            await asyncio.sleep(1)
            self.alert_checking = True
            try:
                alerts = json.loads(await self.call_tool("poll_due_alerts", {}) or "[]")
            except Exception:
                alerts = []
            finally:
                self.alert_checking = False
            for a in alerts:                                         # 2.4: in the order they fired
                if self.speech == "script" and self.speaking_item:
                    self.speaking_item.status = "paused"
                    self.stop_speech.set()
                    self._log(f"[alert: #{self.speaking_item.number} paused]")
                await self._say(a["message"], "alert")

    # --- 6 end: the queues ---------------------------------------------------------------------------

    def _next(self):
        items = [(s.number, s) for s in self.script if s.status in ("to be spoken", "paused")]
        items += [(r.number, r) for r in self.requests
                  if r.task == "Pending LLM call" or (r.task == "Tool running" and not r.qwen)]
        return max(items, key=lambda x: x[0])[1] if items else None

    async def _scheduler(self):
        while True:
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            await asyncio.sleep(0)
            if self.busy():
                continue
            nxt = self._next()
            if isinstance(nxt, ScriptItem):                          # 6.1.1
                prefix = f"...{random.choice(PAUSED_PREFIXES)}, " if nxt.status == "paused" else ""
                await self._speak_item(nxt, prefix)
            elif isinstance(nxt, Request):                           # 6.1.2
                self._log(f"[next in queue: #{nxt.number} {nxt.task}]")
                self._start(nxt)

    async def idle(self, timeout: float = 600):
        """Until nothing is going on and nothing is left to do but running qwen code."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not self.busy() and self._next() is None:
                await asyncio.sleep(0.6)
                if not self.busy() and self._next() is None:
                    return
            await asyncio.sleep(0.1)
        raise TimeoutError("agent still busy")
