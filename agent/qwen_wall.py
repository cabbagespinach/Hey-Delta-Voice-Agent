"""The wall around Qwen Code (PLAN 17n): bubblewrap + a key relay.

Qwen Code runs inside bubblewrap (`bwrap`, no sudo). Inside the wall it sees:
  - read-only: /usr (and the /bin, /lib ... links), the few /etc files a program needs (DNS, SSL
    certificates, users), Node, the Qwen Code install and the agent's Python (for python-pptx scripts)
  - writable: only its build folder, tasks/<name>/
  - a throwaway HOME and /tmp (gone after the build); Qwen Code's settings.json is mounted read-only
  - nothing else: /home (the keys in /home/heydelta/ME3), /mnt, /root, /srv and the rest of the kit
    are not there. New PID / IPC / UTS namespaces; it dies with the agent.
  - an empty environment except PATH, HOME, LANG and what Qwen Code needs.

Key relay: Qwen Code gets OPENAI_BASE_URL = http://127.0.0.1:<port> and a dummy key. The relay runs in
the agent process (outside the wall), adds QWEN_API_KEY and forwards to QWEN_BASE_URL only, so the key
never enters the wall. The network is still shared (Qwen Code needs the relay); shell deny rules block
the network tools.

Web search (kit 2026-11-07_web): the relay also answers POST /__websearch {"query", "max_results"}: it adds
TAVILY_API_KEY and calls Tavily (outside the wall). Inside the wall the `websearch` command
(agent/wall_tools/websearch, mounted read-only on PATH) calls it; the Tavily key never enters the wall.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

HOME_IN_WALL = "/tmp/qhome"
WALL_TOOLS = Path(__file__).resolve().parent / "wall_tools"
TOOLS_IN_WALL = f"{HOME_IN_WALL}/bin"
SEARCH_PATH = "/__websearch"
DUMMY_KEY = "no-key-inside-the-wall"
HOP = {"connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade", "te", "trailer",
       "host", "content-length", "authorization"}
ETC = ["/etc/resolv.conf", "/etc/hosts", "/etc/nsswitch.conf", "/etc/host.conf", "/etc/gai.conf", "/etc/ssl",
       "/etc/ca-certificates", "/etc/pki", "/etc/alternatives", "/etc/localtime", "/etc/passwd", "/etc/group",
       "/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/etc/os-release", "/etc/mime.types"]


def bwrap_bin() -> str | None:
    return os.getenv("BWRAP_BIN") or shutil.which("bwrap")


def _under(path: Path, root: str) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _install_dirs(qwen_bin: str) -> list[tuple[str, str]]:
    """(source, path in the wall) for Node, the Qwen Code install and the agent's Python, when they are not
    under /usr already. A folder reached through a symlink is mounted at both its paths."""
    dirs = []
    real = Path(os.path.realpath(qwen_bin))
    nm = next((p for p in real.parents if p.name == "node_modules"), real.parent)
    dirs.append(nm)
    node = shutil.which("node")
    if node:
        dirs.append(Path(os.path.realpath(node)).parent.parent)       # <prefix>/bin/node -> <prefix>
    for prefix in {sys.prefix, sys.base_prefix}:
        dirs.append(Path(prefix))
    exe = Path(os.path.realpath(sys.executable))
    dirs.append(exe.parent.parent)
    out = []
    for d in dirs:
        real = d.resolve()
        for dest in dict.fromkeys([str(d.absolute()), str(real)]):
            if not _under(Path(dest), "/usr") and dest != "/" and (str(real), dest) not in out:
                out.append((str(real), dest))
    return out


def _base() -> list[str]:
    """/usr read-only and the /bin, /lib ... links or folders."""
    a = ["--ro-bind", "/usr", "/usr"]
    for name in ("bin", "sbin", "lib", "lib32", "lib64"):
        p = Path("/" + name)
        if p.is_symlink():
            a += ["--symlink", os.readlink(p), str(p)]
        elif p.exists():
            a += ["--ro-bind", str(p), str(p)]
    return a


def path_in_wall(qwen_bin: str) -> str:
    parts = [TOOLS_IN_WALL, str(Path(sys.prefix) / "bin")]   # websearch; python3 = the agent's Python (python-pptx)
    node = shutil.which("node")
    if node:
        parts.append(str(Path(node).parent))
    parts.append(str(Path(qwen_bin).parent))
    parts += ["/usr/local/bin", "/usr/bin", "/bin"]
    return ":".join(dict.fromkeys(parts))


def wall_args(folder: Path, settings: Path, qwen_bin: str, env: dict, context: Path | None = None,
              previous: Path | None = None) -> list[str]:
    """The bwrap command line (without the program to run) for a build in `folder`. context: the prepared ME4 data
    (data/me4), shown read-only as <folder>/context (FINALv17 K3). previous: the tasks folder (every build),
    shown read-only as <folder>/previous (FINALv18 B2)."""
    a = [bwrap_bin(), "--die-with-parent", "--new-session", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
         "--unshare-cgroup-try", *_base()]
    for e in ETC:
        if os.path.exists(e):
            a += ["--ro-bind", os.path.realpath(e), e]
    a += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home", "--tmpfs", "/run",
          "--tmpfs", "/var"]
    for src, dest in _install_dirs(qwen_bin):
        a += ["--ro-bind", src, dest]
    a += ["--dir", TOOLS_IN_WALL]
    for tool in sorted(WALL_TOOLS.glob("*")) if WALL_TOOLS.is_dir() else []:
        a += ["--ro-bind", str(tool), f"{TOOLS_IN_WALL}/{tool.name}"]
    a += ["--dir", f"{HOME_IN_WALL}/.qwen", "--ro-bind", str(settings), f"{HOME_IN_WALL}/.qwen/settings.json",
          "--bind", str(folder), str(folder)]
    if context and context.is_dir():                         # FINALv17 K3: the prepared ME4 data, read-only
        a += ["--ro-bind", str(context), str(folder / "context")]
    if previous and previous.is_dir():                       # FINALv18 B2: earlier builds, read-only
        a += ["--ro-bind", str(previous), str(folder / "previous")]
    a += ["--chdir", str(folder), "--clearenv"]
    for k, v in env.items():
        a += ["--setenv", k, v]
    return a


_probe: tuple[bool, str] | None = None


def wall_ok() -> tuple[bool, str]:
    """(the wall can start here, why not). Checked once: bwrap present and a test run succeeds."""
    global _probe
    if _probe is None:
        b = bwrap_bin()
        if not b:
            _probe = (False, "bwrap not found (sudo apt install bubblewrap)")
        else:
            try:
                r = subprocess.run([b, "--die-with-parent", "--unshare-pid", *_base(),
                                    "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/home", "/bin/sh", "-c", "true"],
                                   capture_output=True, text=True, timeout=10)
                _probe = (r.returncode == 0, (r.stderr or f"exit {r.returncode}").strip()[:300])
            except Exception as e:  # noqa: BLE001
                _probe = (False, f"{type(e).__name__}: {e}")
    return _probe


class KeyRelay:
    """Local HTTP relay: adds QWEN_API_KEY and forwards to QWEN_BASE_URL (only there). One per agent."""

    def __init__(self):
        self.server = None
        self.port = 0
        self.client: httpx.AsyncClient | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def start(self):
        if self.server:
            return
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=20.0))
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def _read_body(self, reader, headers: dict) -> bytes:
        if "content-length" in headers:
            return await reader.readexactly(int(headers["content-length"]))
        if "chunked" in headers.get("transfer-encoding", ""):
            body = b""
            while True:
                size = int((await reader.readline()).split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    await reader.readline()
                    return body
                body += await reader.readexactly(size)
                await reader.readline()
        return b""

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            line = (await reader.readline()).decode("latin-1").strip()
            if not line:
                return
            method, path, _ = line.split(" ", 2)
            headers = {}
            while (h := await reader.readline()) not in (b"\r\n", b"\n", b""):
                k, _, v = h.decode("latin-1").partition(":")
                headers[k.strip().lower()] = v.strip()
            body = await self._read_body(reader, headers)
            if method == "POST" and path == SEARCH_PATH:
                code, text = await self._search(body)
                data = text.encode()
                writer.write(f"HTTP/1.1 {code} {'OK' if code == 200 else 'Error'}\r\ncontent-type: text/plain; "
                             f"charset=utf-8\r\ncontent-length: {len(data)}\r\nconnection: close\r\n\r\n".encode() + data)
                await writer.drain()
                return
            base = os.getenv("QWEN_BASE_URL", "").rstrip("/")
            if not base or not path.startswith("/"):
                raise ValueError("no QWEN_BASE_URL")
            up = {k: v for k, v in headers.items() if k not in HOP}
            up["authorization"] = f"Bearer {os.getenv('QWEN_API_KEY', '')}"
            async with self.client.stream(method, base + path, headers=up, content=body) as r:
                head = [f"HTTP/1.1 {r.status_code} {r.reason_phrase}"]
                head += [f"{k}: {v}" for k, v in r.headers.multi_items() if k.lower() not in HOP]
                head += ["transfer-encoding: chunked", "connection: close"]
                writer.write(("\r\n".join(head) + "\r\n\r\n").encode("latin-1"))
                async for chunk in r.aiter_raw():
                    if chunk:
                        writer.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                        await writer.drain()
                writer.write(b"0\r\n\r\n")
                await writer.drain()
        except Exception as e:  # noqa: BLE001 - report to Qwen Code as a gateway error
            msg = f"relay error: {type(e).__name__}: {e}".encode()
            try:
                writer.write(b"HTTP/1.1 502 Bad Gateway\r\ncontent-type: text/plain\r\nconnection: close\r\n"
                             + f"content-length: {len(msg)}\r\n\r\n".encode() + msg)
                await writer.drain()
            except Exception:  # noqa: BLE001
                pass
        finally:
            writer.close()

    async def _search(self, body: bytes) -> tuple[int, str]:
        """Tavily search with the key added here; plain text back (answer + top results)."""
        key = os.getenv("TAVILY_API_KEY", "").strip().strip('"')
        if not key or key.startswith("your-"):
            return 503, "web search isn't set up (no TAVILY_API_KEY)"
        try:
            q = json.loads(body or b"{}")
            query = str(q.get("query", "")).strip()[:400]
            n = max(1, min(int(q.get("max_results", 5)), 8))
        except (ValueError, TypeError):
            return 400, "bad request"
        if not query:
            return 400, "empty query"
        try:
            r = await self.client.post("https://api.tavily.com/search", headers={"Authorization": f"Bearer {key}"},
                                       json={"query": query, "max_results": n, "include_answer": True}, timeout=30)
        except Exception as e:  # noqa: BLE001
            return 502, f"web search failed: {type(e).__name__}"
        if r.status_code != 200:
            return 502, f"web search failed: Tavily HTTP {r.status_code}"
        d = r.json()
        out = [f"Answer: {d['answer']}"] if d.get("answer") else []
        for res in d.get("results", [])[:n]:
            text = " ".join((res.get("content") or "").split())[:600]
            out.append(f"- {res.get('title', '')}\n  {res.get('url', '')}\n  {text}")
        return 200, "\n".join(out) or f"No results for {query!r}."

    async def close(self):
        if self.server:
            self.server.close()
            await self.client.aclose()
            self.server = None


relay = KeyRelay()
