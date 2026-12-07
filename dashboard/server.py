"""Home dashboard (PLAN 16l, updated 2026-11-06): a live, read-only web page with the device state and the
Qwen Code builds.

Open http://<pi-ip>:8080 on the Pi or on a laptop on the same Wi-Fi (http://localhost:8080 on the
Pi itself). The page updates every second without reloading: thermostat, lights per room (in their
color), speaker volume / mute, music (playing / paused, the song), alarms (set / ringing), timers
with time left, reminders, saved preferences, and the builds in tasks/ (with their GitHub Pages link once published) (newest first, building / finished /
failed / cancelled, from results/task_logs/) with their files as links: an index.html opens in a new tab.
Only files inside tasks/ are served, read-only; nothing else on the Pi can be reached through it.

FINALv17 K5: the context folder card (uploads, links, Clear) was removed; the documents are the prepared ME4
data in data/me4/.

Everything is read-only: no LLM calls, nothing loaded from the internet (works offline). It reads
the same files the tools server and the agent write, under data/ (or TOOLS_DATA_DIR):
home.json, timers.json, alarms.json, reminders.json, preferences.json and live.json (music and alarm
ringing, written every second by the tools server while it runs). The volume is read
from wpctl / pactl directly.

    python dashboard/server.py                  # http://0.0.0.0:8080 (the whole local network)
    python dashboard/server.py --port 8090
    python dashboard/server.py --host 127.0.0.1 # only this machine
"""

import argparse
import ipaddress
import json
import mimetypes
import os
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "mcp_servers" / "tools"
ENV_FILE = Path("/home/heydelta/ME3/.env")  # the Pi; elsewhere the project .env
load_dotenv(ENV_FILE if ENV_FILE.exists() else ROOT / ".env")  # HOME_ROOMS, TOOLS_DATA_DIR, VOLUME_BACKEND
sys.path.insert(0, str(TOOLS))

import home  # noqa: E402
import volume  # noqa: E402
from store import DATA_DIR, JsonStore, say_time  # noqa: E402


PAGE = Path(__file__).resolve().parent / "index.html"
TASKS_DIR = (ROOT / "tasks").resolve()
TASK_LOGS = ROOT / "results" / "task_logs"
LIVE_MAX_AGE = 5  # seconds; older live.json = the tools server isn't running
STALE_SECS = 20 * 60  # no result and no change in the log for this long: "stopped"


def read_json(name: str):
    try:
        return json.loads((DATA_DIR / name).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def build_status(name: str) -> str:
    """building / finished / failed / cancelled / stopped, from the build's Qwen Code log."""
    log = TASK_LOGS / f"{name}.jsonl"
    if not log.exists():
        return "stopped"
    status = "building"
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        if '"type"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "cancelled":
            status = "cancelled"
        elif d.get("type") == "result":
            status = "finished" if d.get("subtype") == "success" and not d.get("is_error") else "failed"
    if status == "building" and time.time() - log.stat().st_mtime > STALE_SECS:
        status = "stopped"
    return status


def builds() -> list[dict]:
    if not TASKS_DIR.is_dir():
        return []
    out = []
    for d in sorted((p for p in TASKS_DIR.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True):
        files = [f for f in d.rglob("*") if f.is_file()
                 and not any(part.startswith(".") for part in f.relative_to(d).parts)]
        files = sorted(files, key=lambda f: (f.relative_to(d).as_posix() != "index.html", f.suffix != ".pptx",
                                             f.relative_to(d).as_posix()))[:60]
        out.append({"name": d.name, "status": build_status(d.name), "changed": d.stat().st_mtime,
                    "github": published(d.name),
                    "files": [{"path": str(f.relative_to(TASKS_DIR)), "name": str(f.relative_to(d)),
                               "size": f.stat().st_size} for f in files]})
    return out


def published(name: str) -> dict | None:
    """results/task_logs/<name>.publish.json (written by agent/github_publish.py): {"url", "error"} or None."""
    try:
        d = json.loads((TASK_LOGS / f"{name}.publish.json").read_text())
    except (OSError, ValueError):
        return None
    url = str(d.get("url") or "")
    return {"url": url if url.startswith("https://") else "", "error": str(d.get("error") or "")[:200]}


def task_file(rel: str) -> Path | None:
    """A file inside tasks/ (an index.html for a folder), or None: nothing outside tasks/ is ever served."""
    from urllib.parse import unquote
    p = (TASKS_DIR / unquote(rel)).resolve()
    try:
        rel_parts = p.relative_to(TASKS_DIR).parts
    except ValueError:
        return None
    if any(part.startswith(".") for part in rel_parts):
        return None
    if p.is_dir():
        p = p / "index.html"
    return p if p.is_file() else None


def state() -> dict:
    now = time.time()
    h = home.load()
    try:
        pct, muted = volume.get()
        vol = {"percent": pct, "muted": muted}
    except Exception as e:
        vol = {"error": str(e)[:120]}
    live = read_json("live.json")
    live_ok = bool(live) and now - live.get("updated", 0) < LIVE_MAX_AGE
    timers = sorted(({"label": t.get("label") or "", "fire_at": t["fire_at"], "seconds": t["seconds"]}
                     for t in JsonStore("timers").load() if t["fire_at"] > now), key=lambda t: t["fire_at"])
    alarms = []
    for a in sorted(JsonStore("alarms").load(), key=lambda a: a["when"]):
        when = datetime.fromisoformat(a["when"])
        alarms.append({"label": a.get("label") or "", "when": say_time(when).removeprefix("at "),
                       "ts": when.timestamp()})
    reminders = []
    for r in sorted(JsonStore("reminders").load(), key=lambda r: r["when"]):
        if not r.get("done"):
            reminders.append({"text": r["text"], "when": say_time(datetime.fromisoformat(r["when"])).removeprefix("at ")})
    return {
        "now": now,
        "thermostat": h["thermostat"],
        "lights": [{"room": room, "on": s["on"], "color": s["color"]} for room, s in h["lights"].items()],
        "volume": vol,
        "tools_server": live_ok,
        "music": live.get("music") if live_ok else None,
        "alarm_ringing": bool(live_ok and live.get("alarm_ringing")),
        "alarm_label": live.get("alarm_label", "") if live_ok else "",
        "alarms": alarms,
        "timers": timers,
        "reminders": reminders,
        "preferences": [p["text"] for p in (JsonStore("preferences").load() or [])],
        "builds": builds(),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # no line per request (the page asks every second)
        pass

    def _send(self, code: int, body: bytes, kind: str):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/state":
            try:
                self._send(200, json.dumps(state()).encode(), "application/json")
            except Exception as e:  # a half-written file: the page shows the error and tries again
                self._send(500, json.dumps({"error": str(e)}).encode(), "application/json")
        elif path.startswith("/tasks/"):
            f = task_file(path[len("/tasks/"):])
            if f is None:
                self._send(404, b"not found", "text/plain")
            else:
                kind = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if kind.startswith("text/") or kind in ("application/javascript", "application/json"):
                    kind += "; charset=utf-8"
                self._send(200, f.read_bytes(), kind)
        else:
            self._send(404, b"not found", "text/plain")

def lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packet is sent; picks the outgoing interface
            return s.getsockname()[0]
    except OSError:
        return "localhost"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = reachable from the local network (default)")
    ap.add_argument("--port", type=int, default=int(os.getenv("DASHBOARD_PORT", "8080")))
    args = ap.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    where = f"http://{lan_ip() if args.host == '0.0.0.0' else args.host}:{args.port}"
    print(f"Home dashboard: {where}  (on the Pi: http://localhost:{args.port}; Ctrl+C to stop)\n"
          f"Reading {DATA_DIR}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
