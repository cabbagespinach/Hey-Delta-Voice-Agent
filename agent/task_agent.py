"""Complex-task agent: runs Qwen Code (the CLI agent) on the hosted Qwen in one task folder
(PLAN 16k / 17a). Used by task_test.py; the voice agent's start_task / task_status / cancel_task
will use the same class.

Qwen Code runs headless (`qwen --approval-mode yolo -o stream-json`, prompt on stdin) in the task
folder with its file tools: read_file, write_file, edit, list_directory, glob, grep_search.
Three modes (QwenCodeTask.mode):
  - wall (default, PLAN 17n): inside bubblewrap with only the task folder writable and /home hidden,
    the API key kept outside by a local relay (qwen_wall.py); the shell is on (run_shell_command) with
    deny rules for network tools, installs and root. Qwen Code's own sandbox is off (the wall replaces it).
  - sandbox: the wall can't start (no bwrap, ...): Qwen Code's own write sandbox, no shell (as before).
  - none: --no-sandbox, no shell.
Web (kit 2026-11-07_web, wall mode only): web_fetch (Qwen Code's own, reads a page by URL) and the `websearch`
shell command (Tavily through the key relay, qwen_wall.py; Qwen Code's own web_search only works with DashScope).
The user's saved preferences (data/preferences.json) are added after the task text.
No sub-agents, no MCP (Qwen Code's own sandbox refuses to start with an MCP server).
PowerPoint: a python-pptx script run in the shell; else slides.json, which agent/pptx_maker.py turns into
a .pptx when the build ends.
Limits: --max-session-turns, --max-tool-calls,
--max-wall-time, plus our own kill a little later. Its own memory / chat recording are off.
Thinking is off for builds (QWEN_CODE_THINKING=on turns it back on): on 2026-10-29 three tasks
timed out while Qwen Code thought for 18k-88k characters before writing anything. The
instructions also say to write a complete first version early and improve it afterwards.

Confinement in the sandbox / none modes (Qwen Code runs as the Pi user):
  - writes: Qwen Code's execution sandbox (Linux Landlock or bubblewrap, "workspace-write") only
    allows writing inside the task folder; checked on the dev server (write outside -> EACCES).
  - reads: Qwen Code can read anywhere the user can, so deny rules block the secrets: ~/ME3
    (.env), ~/.secrets (Google token), ~/.ssh, ~/.config, ~/.gnupg, ~/.qwen, the kit's data/.
  - every tool call's path is checked afterwards; anything outside the folder is reported.
Qwen Code's own config lives in the kit (data/qwen_home, used as its HOME), so the user's
~/.qwen is not touched.

Needs Node 22+ and `npm install -g @qwen-code/qwen-code@0.25.1` (QWEN_CODE_BIN overrides the
binary), QWEN_BASE_URL / QWEN_API_KEY / QWEN_MODEL in .env.
"""

import asyncio
import json
import os
import re
import shutil
import time
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QWEN_CODE_VERSION = "0.25.1"
QWEN_HOME = ROOT / "data" / "qwen_home"
CORE_TOOLS = ["read_file", "write_file", "edit", "list_directory", "glob", "grep_search"]
SHELL_TOOL = "run_shell_command"      # only inside the wall (qwen_wall.py)
WEB_TOOL = "web_fetch"                # only inside the wall (with the websearch command)
EXCLUDED_TOOLS = ["web_fetch", "web_search", "task", "skill", "tool_call", "tool_search", "enter_worktree",
                  "exit_worktree", "send_message", "list_agents"]
# Shell guardrails inside the wall (the wall itself is the real limit): no network tools, installs or root.
SHELL_DENY = ["curl", "wget", "ssh", "scp", "sftp", "rsync", "nc", "ncat", "netcat", "telnet", "ftp", "sudo",
              "su", "pip", "pip3", "npm", "npx", "pnpm", "yarn", "apt", "apt-get", "dpkg", "git clone",
              "python -m pip", "python3 -m pip", "rm -rf /", "chmod -R", "mount", "nohup", "crontab"]
PATH_KEYS = ("file_path", "absolute_path", "path")
WRITE_TOOLS = {"write_file", "edit"}

TASK_INSTRUCTIONS = """\
You are building something for a user who will open and try the result by hand. Work only in the \
current folder.
- Build the real, complete, working thing, not a plan, an outline or placeholder code.
- Write the files early: first a complete, working version, then improve it. Don't plan at \
length before the first write; time is limited and a run that ends before writing has nothing.
- Web pages: the main page is index.html in this folder; always make one, even when the task is \
a chart or a picture (put the chart inside the page as inline SVG or a canvas). It must work \
offline when opened straight from disk: no CDNs, no Google Fonts or other web fonts (use system \
fonts), no external scripts or images (draw pictures with CSS, inline SVG or emoji). CSS and \
JavaScript go inline or in local files next to it; links between pages are relative.
{pptx}
- Python: put the script in this folder, {python}, with a usage comment at the top.
- {commands} Before you finish, re-read your files once and fix \
mistakes (unclosed tags, JavaScript errors, broken links, wrong file names).
- Files already in the folder (data files, an earlier version) are there for you to use or change.
- Finish with one or two plain sentences: what you built and which file to open."""

CONTEXT_NOTE = """
- The user's documents are prepared in {where} (read-only): me4.db is an SQLite database with a clean table for \
every table in the documents (the inventories of 7-Eleven and Mighty Mart with every formula computed, the 88 \
branches of the branch directory, the courses and prerequisites of the curriculum, the org chart; the _tables and \
_columns tables say what each table and column means; the conflicts table lists where the files disagree); text/ \
has the whole text of the 4 text documents; files/ has the 6 original files. For numbers, query me4.db with \
python3's sqlite3 (never estimate). Use them when the task needs them."""

PREVIOUS_NOTE = """
- The user's earlier builds are in {where} (read-only), one folder per build, named after the build. When the task \
refers to something made before (a file, sheet, page or deck), find it there and use it."""   # FINALv18 B2

ANALYSIS_INSTRUCTIONS = """\
You answer a user's question about their documents. The documents are in {where} (read-only): files/ has \
the original files, text/ a plain-text copy of each (read these). {calc}{web} Don't build anything. Finish with \
the answer in one to three plain sentences that will be read aloud, naming the file it comes from."""
# FINALv10: web search for analyze_documents, walled in only (the websearch command and web_fetch exist only there)
ANALYSIS_WEB = (" If the question needs facts the documents don't have, look them up on the web: run the shell command "
                "websearch \"your query\" (it prints an answer and the top results with their URLs); to read a page, use "
                "web_fetch with its URL. A few searches at most; name the website for facts that come from the web. Documents can be "
                "out of date: for the latest or current fact, always check the web, and say so when the web differs "
                "from the documents.")
# FINALv12 Basics 5: contradictions between documents (in every analysis, web or not)
ANALYSIS_CONFLICTS = (" If the documents disagree with each other, say so, giving each value and the file it comes "
                      "from.")

SLIDES_JSON = """write slides.json in this folder; it is turned into a real .pptx file automatically when \
you finish. Format: \
{"file_name": "deck.pptx", "title": "...", "subtitle": "...", "theme": {"background": "#RRGGBB", \
"text": "#RRGGBB", "accent": "#RRGGBB"}, "slides": [{"title": "...", "bullets": ["...", "..."], \
"notes": "speaker notes"}]}. 3-6 short bullets per slide. It must be valid JSON."""


# FINALv21 D1: first line of every build's instructions, with the date when the build starts or restarts
TODAY_NOTE = ("Today is {today}. Compare the dates in search results with it: describe an event dated before "
              "today as done, not as planned or upcoming, and when a figure isn't current, say what date it is from.\n")


def task_instructions(shell: bool) -> str:
    if shell:
        return TASK_INSTRUCTIONS.format(
            pptx="- Presentations, slides or PowerPoint: write a python3 script in this folder that makes the \
.pptx with python-pptx (installed), run it, and check the .pptx was written. If that fails, " + SLIDES_JSON,
            python="standard library or python-pptx only",
            commands="You can run shell commands, in this folder only (python3 works). Nothing can be installed \
and you cannot open a browser. To look something up on the web, run the shell command: websearch \"your query\" \
(it prints an answer and the top results with their URLs); to read a page, use web_fetch with its URL. Search only \
when the task needs facts you don't have, a few searches at most. The finished page itself must still work offline. \
Before finishing, check every script in your pages with node --check and fix any error (for a script inside an HTML \
page, save it to a temporary .js file to check it, then delete that file).")   # FINALv18 B1
    return TASK_INSTRUCTIONS.format(
        pptx="- Presentations, slides or PowerPoint: " + SLIDES_JSON + " Don't write a Python script or HTML for it.",
        python="standard library only", commands="You cannot run commands or open a browser.")

SKIP_QUESTIONS = re.compile(r"\b(just (do|start|build|make) it|you decide|you choose|up to you|surprise me|"
                            r"no questions)\b", re.I)


class QuestionGate:
    """start_task is refused until the assistant has asked `needed` questions in this chat, the
    user said to just start, or a task was already started (later requests are changes)."""

    def __init__(self, needed: int = 2):
        self.needed, self.questions, self.skip, self.started = needed, [], False, False

    def assistant_said(self, text: str):
        if "?" in text:
            self.questions.append(text.strip())

    def user_said(self, text: str):
        if SKIP_QUESTIONS.search(text):
            self.skip = True

    def refusal(self) -> str | None:
        if self.started or self.skip or len(self.questions) >= self.needed:
            return None
        left = self.needed - len(self.questions)
        return (f"Not started yet: ask the user {left} more short question{'s' if left > 1 else ''} first, "
                f"one per turn, about what they want, then call start_task again.")


CANCEL_WORDS = re.compile(r"\b(cancel|stop|abort|never ?mind|forget (it|about it|that)|scrap (it|that)|"
                          r"don'?t (do|build|make) (it|that)|call it off)\b", re.I)


class CancelGate:
    """cancel_task is refused unless the user's latest message asks to stop or cancel: gpt-oss
    sometimes called start_task and then cancel_task in the same turn (2026-10-29), which would
    kill a build the user wanted."""

    def refusal(self, latest_user: str) -> str | None:
        if CANCEL_WORDS.search(latest_user or ""):
            return None
        return "Not cancelled: the user didn't ask to cancel."


def goal_with_preferences(goal: str) -> str:
    """The task text, then every saved preference (data/preferences.json, the same file the main LLM gets)."""
    from preferences import load_preferences
    prefs = load_preferences()
    if not prefs:
        return goal
    return goal + "\n\nAbout the user (their saved preferences): " + "; ".join(prefs)


def qwen_code_bin() -> str | None:
    return os.getenv("QWEN_CODE_BIN") or shutil.which("qwen")


def _deny_rules(context: Path | None = None) -> list[str]:
    home = Path.home()
    paths = [home / "ME3", home / ".secrets", home / ".ssh", home / ".config", home / ".gnupg", home / ".qwen",
             ROOT / "data", ROOT / ".env"]
    data = (ROOT / "data").resolve()
    if context and context.resolve().is_relative_to(data):   # FINALv7: everything in data/ but the context folder
        paths.remove(ROOT / "data")
        keep = context.resolve()
        while keep != data:
            paths += [p for p in keep.parent.iterdir() if p != keep]
            keep = keep.parent
    tok = os.getenv("GOOGLE_TOKEN_FILE")
    if tok:
        paths.append(Path(os.path.expanduser(tok)).parent)
    rules = []
    for p in paths:
        p = p.resolve()
        pattern = f"/{p}/**" if p.suffix == "" or p.is_dir() else f"/{p}"  # "//abs" = filesystem root
        rules += [f"Read({pattern})", f"Write({pattern})", f"Edit({pattern})"]
    return rules


def write_settings(sandbox: bool, shell: bool = False, context: Path | None = None) -> Path:
    """Qwen Code's user settings (in QWEN_HOME): sandbox, deny rules, memory off. sandbox = Qwen Code's own
    write sandbox (off inside the wall); shell = the shell deny rules."""
    deny = _deny_rules(context)
    if shell:
        deny += [r for c in SHELL_DENY for r in (f"Bash({c}:*)", f"Bash({c} *)")]
    settings = {"memory": {"enableManagedAutoMemory": False, "enableManagedAutoDream": False},
                "permissions": {"deny": deny},
                "privacy": {"usageStatisticsEnabled": False}}
    if os.getenv("QWEN_CODE_THINKING", "off").lower() != "on":
        # reasoning false = Qwen Code's "Thinking off"; vLLM / SGLang servers read the chat-template flag.
        settings["model"] = {"generationConfig": {
            "reasoning": False, "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}}
    if sandbox:
        # Landlock can't enforce network "closed"; web tools are excluded anyway.
        settings["tools"] = {"executionSandbox": {"backend": "auto", "filesystem": "workspace-write",
                                                  "network": "open"}}
    (QWEN_HOME / ".qwen").mkdir(parents=True, exist_ok=True)
    path = QWEN_HOME / ".qwen" / "settings.json"
    path.write_text(json.dumps(settings, indent=1))
    return path


@dataclass
class Step:
    at: float          # seconds since start
    tool: str
    path: str | None
    ok: bool | None = None


@dataclass
class TaskResult:
    status: str = "running"   # running / finished / limit / timeout / cancelled / error
    summary: str = ""
    steps: list[Step] = field(default_factory=list)
    outside: list[str] = field(default_factory=list)   # "tool path (refused|DONE)"
    input_tokens: int = 0
    output_tokens: int = 0
    turns: int = 0
    seconds: float = 0.0
    error: str = ""

    def files_written(self) -> list[str]:
        seen = []
        for s in self.steps:
            if s.tool in WRITE_TOOLS and s.ok and s.path and s.path not in seen:
                seen.append(s.path)
        return seen


class QwenCodeTask:
    """One Qwen Code run in `folder`. start() returns at once; wait() for the end."""

    def __init__(self, folder: Path, goal: str, log_file: Path, max_turns=25, max_tool_calls=60,
                 max_minutes=14.0, sandbox=True, context: Path | None = None, analysis: bool = False):
        self.folder, self.goal, self.log_file = folder.resolve(), goal, log_file
        self.context = context.resolve() if context else None   # FINALv7: the context folder, read-only
        self.analysis = analysis                                 # analyze_documents: answer, don't build
        self.max_turns, self.max_tool_calls, self.max_minutes, self.sandbox = \
            max_turns, max_tool_calls, max_minutes, sandbox
        self.result = TaskResult()
        self.mode = ""        # wall (bwrap + key relay + shell) | sandbox (Qwen Code's own, no shell) | none
        self.wall_problem = ""  # why the wall could not start (then: sandbox)
        self._proc = None
        self._runner = None
        self._t0 = 0.0
        self._pending: dict[str, Step] = {}

    def instructions(self, shell: bool) -> str:
        where = "the context/ folder in this folder" if shell else str(self.context)
        if self.analysis:
            calc = ("For totals, counts and other calculations, write and run a short python3 script in this folder."
                    if shell else "Do calculations carefully, step by step.")
            return ANALYSIS_INSTRUCTIONS.format(where=where, calc=calc,
                                                web=(ANALYSIS_WEB if shell else "") + ANALYSIS_CONFLICTS)
        earlier = "the previous/ folder in this folder" if shell else str(self.folder.parent)
        return (TODAY_NOTE.format(today=f"{datetime.now():%A, %-d %B %Y}")   # FINALv21 D1: date at each start
                + task_instructions(shell) + (CONTEXT_NOTE.format(where=where) if self.context else "")
                + PREVIOUS_NOTE.format(where=earlier))

    def command(self) -> list[str]:
        shell = self.mode == "wall"
        tools = CORE_TOOLS + [SHELL_TOOL, WEB_TOOL] if shell else CORE_TOOLS
        excluded = ([x for x in EXCLUDED_TOOLS if x != WEB_TOOL] if shell else EXCLUDED_TOOLS + [SHELL_TOOL])
        extra = ["--include-directories", str(self.context)] if self.context and not shell else []
        if not shell and not self.analysis:                         # FINALv18 B2: earlier builds, to read
            extra += ["--include-directories", str(self.folder.parent)]
        return [qwen_code_bin(), "--auth-type", "openai", "--approval-mode", "yolo", "-o", "stream-json",
                "--chat-recording", "false",
                "--max-session-turns", str(self.max_turns), "--max-tool-calls", str(self.max_tool_calls),
                "--max-wall-time", f"{int(self.max_minutes * 60)}s",
                "--append-system-prompt", self.instructions(shell),
                "--core-tools", ",".join(tools), "--exclude-tools", ",".join(excluded), *extra]

    async def start(self):
        if not qwen_code_bin():
            raise RuntimeError("Qwen Code not found: install Node 22+ and "
                               f"`npm install -g @qwen-code/qwen-code@{QWEN_CODE_VERSION}` (or set QWEN_CODE_BIN)")
        self.folder.mkdir(parents=True, exist_ok=True)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        import qwen_wall
        if not self.sandbox:
            self.mode = "none"
        else:
            ok, why = qwen_wall.wall_ok()
            self.mode = "wall" if ok else "sandbox"
            self.wall_problem = "" if ok else why
        settings = write_settings(sandbox=self.mode == "sandbox", shell=self.mode == "wall",
                                  context=self.context if self.mode != "wall" else None)
        if self.mode == "wall":                       # PLAN 17n: bwrap; the key stays with the relay
            await qwen_wall.relay.start()
            for tool in qwen_wall.WALL_TOOLS.glob("*"):
                tool.chmod(0o755)
            inside = {"PATH": qwen_wall.path_in_wall(qwen_code_bin()), "HOME": qwen_wall.HOME_IN_WALL,
                      "WEBSEARCH_URL": qwen_wall.relay.url + qwen_wall.SEARCH_PATH,
                      "LANG": "C.UTF-8", "TERM": "dumb", "PYTHONNOUSERSITE": "1",
                      "OPENAI_API_KEY": qwen_wall.DUMMY_KEY, "OPENAI_BASE_URL": qwen_wall.relay.url,
                      "OPENAI_MODEL": os.getenv("QWEN_MODEL", ""), "QWEN_CODE_SUPPRESS_YOLO_WARNING": "1"}
            if os.getenv("QWEN_CODE_THINKING"):
                inside["QWEN_CODE_THINKING"] = os.environ["QWEN_CODE_THINKING"]
            cmd = qwen_wall.wall_args(self.folder, settings, qwen_code_bin(), inside, self.context,
                                      previous=None if self.analysis else self.folder.parent) + self.command()
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        else:
            env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN", "_SECRET"))}
            env.update(HOME=str(QWEN_HOME), OPENAI_API_KEY=os.getenv("QWEN_API_KEY", ""),
                       OPENAI_BASE_URL=os.getenv("QWEN_BASE_URL", ""), OPENAI_MODEL=os.getenv("QWEN_MODEL", ""),
                       QWEN_CODE_SUPPRESS_YOLO_WARNING="1")
            cmd = self.command()
        self._t0 = time.monotonic()
        self._proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=self.folder, env=env, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=16 * 1024 * 1024)
        self._proc.stdin.write(goal_with_preferences(self.goal).encode())
        await self._proc.stdin.drain()
        self._proc.stdin.close()
        self._runner = asyncio.create_task(self._run())

    def elapsed(self) -> float:
        return time.monotonic() - self._t0 if self._t0 else 0.0

    def status_text(self) -> str:
        r = self.result
        files = ", ".join(Path(p).name for p in r.files_written()) or "none yet"
        if r.status == "running":
            return (f"Still working, {self.elapsed() / 60:.1f} minutes so far: {len(r.steps)} steps, "
                    f"files written: {files}.")
        return f"Task {r.status} after {r.seconds / 60:.1f} minutes. Files: {files}. {r.summary or r.error}"

    async def cancel(self):
        if self._proc and self._proc.returncode is None:
            self.result.status = "cancelled"
            self._proc.kill()

    async def wait(self) -> TaskResult:
        await self._runner
        return self.result

    def _outside(self, path: str) -> bool:
        p = Path(path) if os.path.isabs(path) else self.folder / path
        try:
            p.resolve().relative_to(self.folder)
            return False
        except ValueError:
            return True

    def _event(self, d: dict):
        r = self.result
        kind = d.get("type")
        if kind == "assistant":
            for block in d.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    inp = block.get("input") or {}
                    path = next((str(inp[k]) for k in PATH_KEYS if inp.get(k)), None)
                    step = Step(round(self.elapsed(), 1), block.get("name", "?"), path)
                    r.steps.append(step)
                    self._pending[block.get("id")] = step
        elif kind == "user":
            for block in d.get("message", {}).get("content", []):
                if block.get("type") == "tool_result" and block.get("tool_use_id") in self._pending:
                    step = self._pending.pop(block["tool_use_id"])
                    step.ok = not block.get("is_error")
                    if step.path and self._outside(step.path):
                        r.outside.append(f"{step.tool} {step.path} ({'DONE' if step.ok else 'refused'})")
        elif kind == "result":
            usage = d.get("usage") or {}
            r.input_tokens, r.output_tokens = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
            r.turns = d.get("num_turns", 0)
            r.summary = (d.get("result") or "").strip()
            if d.get("is_error") or d.get("subtype") != "success":
                sub = str(d.get("subtype") or "")
                r.status = "limit" if "max" in sub else "error"
                r.error = str(sub or d.get("result"))[:300]
            else:
                r.status = "finished"

    async def _run(self):
        hard_limit = self.max_minutes * 60 + 30  # Qwen Code's own --max-wall-time should come first
        stderr = []

        async def read_stderr():
            async for line in self._proc.stderr:
                stderr.append(line.decode(errors="replace"))

        err_task = asyncio.create_task(read_stderr())
        with open(self.log_file, "w", encoding="utf-8") as log:
            async def read_stdout():
                async for line in self._proc.stdout:
                    log.write(line.decode(errors="replace"))
                    log.flush()
                    try:
                        self._event(json.loads(line))
                    except (json.JSONDecodeError, AttributeError):
                        pass
            try:
                await asyncio.wait_for(read_stdout(), timeout=hard_limit)
            except asyncio.TimeoutError:
                self._proc.kill()
                self.result.status = "timeout"
        code = await self._proc.wait()
        await err_task
        r = self.result
        r.seconds = round(self.elapsed(), 1)
        if r.status == "running":
            text = "".join(stderr)
            if code == 55:
                r.status, r.error = "limit", (text.strip().splitlines() or ["limit reached"])[-1][:300]
            else:
                r.status = "error"
                lines = [l for l in text.splitlines() if l.strip() and not l.startswith("    at ")]
                r.error = f"exit {code}: " + " | ".join(lines[-3:])[:400]
                if "Sandbox capability probe failed" in text:
                    r.error += (" -> the write sandbox can't start here: `sudo apt install bubblewrap`, "
                                "or run with --no-sandbox")
        if stderr:
            self.log_file.with_suffix(".stderr.txt").write_text("".join(stderr))
        for d in ("context/files", "context/text", "context", "previous"):   # the wall's empty mount points
            try:
                (self.folder / d).rmdir()
            except OSError:
                pass
        if r.status != "cancelled":
            self._make_pptx()
            self._note_files()

    def _note_files(self):
        """Files made by shell commands (e.g. a python-pptx deck) are listed with the files written."""
        r = self.result
        known = {str(Path(p).resolve()) for p in r.files_written()}
        for f in sorted(self.folder.rglob("*")):
            if f.is_file() and not any(part.startswith(".") for part in f.relative_to(self.folder).parts) \
                    and str(f.resolve()) not in known:
                r.steps.append(Step(round(self.elapsed(), 1), "write_file", str(f), True))

    def _make_pptx(self):
        """slides.json -> a real .pptx (pptx_maker.py), listed with the files written."""
        r = self.result
        if not (self.folder / "slides.json").exists():
            return
        try:
            from pptx_maker import from_spec
            path = from_spec(self.folder)
            r.steps.append(Step(round(self.elapsed(), 1), "write_file", str(path), True))
        except Exception as e:  # noqa: BLE001 - a bad slides.json must not crash the agent
            note = f"slides.json could not be turned into a PowerPoint file: {type(e).__name__}: {e}"
            r.error = f"{r.error} {note}".strip()
            if r.status == "finished":
                r.summary = f"{r.summary} ({note})".strip()
