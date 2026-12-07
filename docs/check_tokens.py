"""Checks every key / token the ME3 agent (kit 06c) uses, with one tiny request each. Never prints a key.

    python check_tokens.py                 # reads /home/heydelta/ME3/.env
    python check_tokens.py --env other.env

Read-only except the Google token: if it needs a refresh, the refreshed token is saved back to its file
(the agent does the same). Nothing is sent, created or changed anywhere.
Costs: one short LLM reply each from OpenRouter (Cerebras, Groq) and Qwen, one Tavily search (1 credit),
one Places "IDs only" search (free tier). Deepgram, Groq direct and Google: no cost.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = "me3-token-check"
results: list[tuple[str, str, str]] = []  # (name, PASS / FAIL / SKIP, detail)


def say(name: str, status: str, detail: str = ""):
    results.append((name, status, detail))
    print(f"{status:4}  {name:22} {detail}", flush=True)


def key(name: str) -> str:
    v = os.getenv(name, "").strip().strip('"')
    return "" if v.startswith("your-") else v


def http(method: str, url: str, headers: dict, body: dict | None = None, timeout: float = 30):
    """(status code, parsed JSON or text, seconds)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"User-Agent": UA, "Content-Type": "application/json", **headers})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, code = r.read().decode(errors="replace"), r.status
    except urllib.error.HTTPError as e:
        raw, code = e.read().decode(errors="replace"), e.code
    secs = time.perf_counter() - t0
    try:
        return code, json.loads(raw), secs
    except ValueError:
        return code, raw, secs


def error_text(data) -> str:
    if isinstance(data, dict):
        e = data.get("error", data.get("err_msg", data.get("detail", data)))
        if isinstance(e, dict):
            e = e.get("message", e)
        return str(e)[:160]
    return str(data)[:160]


def run(name: str, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001  network down, DNS, timeout...
        say(name, "FAIL", f"{type(e).__name__}: {str(e)[:150]}")


# --- the checks ---------------------------------------------------------------------------------

def deepgram():
    k = key("DEEPGRAM_API_KEY")
    if not k:
        return say("Deepgram (ASR)", "FAIL", "DEEPGRAM_API_KEY missing (the agent can't hear without it)")
    code, data, s = http("GET", "https://api.deepgram.com/v1/projects", {"Authorization": f"Token {k}"})
    if code == 200:
        say("Deepgram (ASR)", "PASS", f"{len(data.get('projects', []))} project(s), {s:.1f} s")
    else:
        say("Deepgram (ASR)", "FAIL", f"HTTP {code}: {error_text(data)}")


def openrouter_key():
    k = key("OPENROUTER_API_KEY")
    if not k:
        return say("OpenRouter key", "FAIL", "OPENROUTER_API_KEY missing (the default LLM)")
    code, data, s = http("GET", "https://openrouter.ai/api/v1/key", {"Authorization": f"Bearer {k}"})
    if code != 200:
        return say("OpenRouter key", "FAIL", f"HTTP {code}: {error_text(data)}")
    d = data.get("data", {})
    left = d.get("limit_remaining")
    credit = "no limit set" if left is None else f"${left:.2f} left of ${d.get('limit') or 0:.2f}"
    say("OpenRouter key", "PASS", f"used ${d.get('usage', 0):.4f}, {credit}")


def openrouter_provider(provider: str):
    name = f"OpenRouter -> {provider}"
    k = key("OPENROUTER_API_KEY")
    if not k:
        return say(name, "SKIP", "no OPENROUTER_API_KEY")
    model = key("LLM_MODEL") or "openai/gpt-oss-120b"
    code, data, s = http("POST", (key("LLM_BASE_URL") or "https://openrouter.ai/api/v1") + "/chat/completions",
                         {"Authorization": f"Bearer {k}"},
                         {"model": model, "messages": [{"role": "user", "content": "Reply with the word OK."}],
                          "max_tokens": 300, "provider": {"order": [provider], "allow_fallbacks": False}})
    if code != 200:
        return say(name, "FAIL", f"HTTP {code}: {error_text(data)}")
    reply = (data["choices"][0]["message"].get("content") or "").strip()
    say(name, "PASS", f"{model} via {data.get('provider', provider)}, {s:.1f} s, reply {reply[:20]!r}")


def groq_direct():
    k = key("GROQ_API_KEY")
    if not k:
        return say("Groq direct", "SKIP", "no GROQ_API_KEY (only needed for --llm groq)")
    base = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
    code, data, s = http("GET", base + "/models", {"Authorization": f"Bearer {k}"})
    if code == 200:
        ids = [m["id"] for m in data.get("data", [])]
        note = "gpt-oss-120b available" if "openai/gpt-oss-120b" in ids else "gpt-oss-120b NOT listed"
        say("Groq direct", "PASS", f"{note}, {s:.1f} s (backup for --llm groq)")
    else:
        say("Groq direct", "FAIL", f"HTTP {code}: {error_text(data)}")


def qwen():
    k, base, model = key("QWEN_API_KEY"), key("QWEN_BASE_URL"), key("QWEN_MODEL")
    missing = [n for n, v in (("QWEN_API_KEY", k), ("QWEN_BASE_URL", base), ("QWEN_MODEL", model)) if not v]
    if missing:
        return say("Qwen (builds)", "FAIL", f"missing {', '.join(missing)} (Qwen Code builds won't run)")
    code, data, s = http("POST", base.rstrip("/") + "/chat/completions", {"Authorization": f"Bearer {k}"},
                         {"model": model, "messages": [{"role": "user", "content": "Reply with the word OK."}],
                          "max_tokens": 300}, timeout=60)
    if code != 200:
        return say("Qwen (builds)", "FAIL", f"HTTP {code}: {error_text(data)}")
    reply = (data["choices"][0]["message"].get("content") or "").strip()
    say("Qwen (builds)", "PASS", f"{model}, {s:.1f} s, reply {reply[:20]!r}")


def tavily():
    k = key("TAVILY_API_KEY")
    if not k:
        return say("Tavily (web search)", "FAIL", "TAVILY_API_KEY missing (web_search won't work)")
    code, data, s = http("POST", "https://api.tavily.com/search", {"Authorization": f"Bearer {k}"},
                         {"query": "weather Manila", "max_results": 1})
    if code == 200:
        say("Tavily (web search)", "PASS", f"{len(data.get('results', []))} result(s), {s:.1f} s")
    else:
        say("Tavily (web search)", "FAIL", f"HTTP {code}: {error_text(data)}")


def places():
    k = key("GOOGLE_MAPS_API_KEY")
    if not k:
        return say("Google Places", "FAIL", "GOOGLE_MAPS_API_KEY missing (find_places won't work)")
    code, data, s = http("POST", "https://places.googleapis.com/v1/places:searchText",
                         {"X-Goog-Api-Key": k, "X-Goog-FieldMask": "places.id"},
                         {"textQuery": "coffee shop Manila", "maxResultCount": 1})
    if code == 200:
        say("Google Places", "PASS", f"{len(data.get('places', []))} place(s), {s:.1f} s")
    else:
        say("Google Places", "FAIL", f"HTTP {code}: {error_text(data)}")


def google_token():
    name = "Google token (Cal/Gmail)"
    tok = Path(os.path.expanduser(os.getenv("GOOGLE_TOKEN_FILE", "~/.secrets/google_token.json")))
    if not tok.exists():
        return say(name, "FAIL", f"no token at {tok}")
    try:
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError:
        return say(name, "FAIL", "pip install google-api-python-client google-auth")
    creds = Credentials.from_authorized_user_file(str(tok))
    refreshed = ""
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            return say(name, "FAIL", f"refresh rejected ({str(e)[:80]}): expired (7 days in Testing mode) or "
                                     f"revoked; re-run make_google_token.py on the laptop")
        tok.write_text(creds.to_json())
        refreshed = "refreshed and saved, "
    scopes = {s.rsplit("/", 1)[-1] for s in (creds.scopes or [])}
    problems = []
    try:
        build("calendar", "v3", credentials=creds, cache_discovery=False).events().list(
            calendarId="primary", maxResults=1).execute()
    except Exception as e:  # noqa: BLE001
        problems.append(f"Calendar: {str(e)[:80]}")
    try:
        build("gmail", "v1", credentials=creds, cache_discovery=False).users().getProfile(userId="me").execute()
    except Exception as e:  # noqa: BLE001
        problems.append(f"Gmail: {str(e)[:80]}")
    if problems:
        say(name, "FAIL", "; ".join(problems))
    else:
        say(name, "PASS", f"{refreshed}Calendar and Gmail OK, scopes: {', '.join(sorted(scopes))}")


def github():
    name = "GitHub Pages"
    k, repo = key("GITHUB_TOKEN"), key("GITHUB_PAGES_REPO").strip("/")
    if not k or repo.count("/") != 1:
        return say(name, "SKIP", "no GITHUB_TOKEN / GITHUB_PAGES_REPO (only kit 2026-11-07_github publishes)")
    h = {"Authorization": f"Bearer {k}", "Accept": "application/vnd.github+json"}
    code, data, s = http("GET", f"https://api.github.com/repos/{repo}", h)
    if code != 200:
        return say(name, "FAIL", f"{repo}: HTTP {code}: {error_text(data)}")
    problems = []
    if data.get("private"):
        problems.append("the repo is private (free Pages needs public)")
    if not (data.get("permissions") or {}).get("push"):
        problems.append("the token can't push to it (needs Contents: write / classic 'repo')")
    pcode, pages, _ = http("GET", f"https://api.github.com/repos/{repo}/pages", h)
    where = (pages.get("html_url", "") if pcode == 200 else
             "Pages off (it is turned on at the first publish; needs Administration + Pages: write)"
             if pcode == 404 else f"can't read Pages (HTTP {pcode}: needs Pages: read/write)")
    if problems:
        say(name, "FAIL", f"{repo}: " + "; ".join(problems))
    else:
        say(name, "PASS", f"{repo}, push OK, {where}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="/home/heydelta/ME3/.env")
    args = ap.parse_args()
    env = Path(args.env)
    if not env.exists():
        sys.exit(f"No .env at {env} (use --env <path>)")
    from dotenv import load_dotenv
    load_dotenv(env, override=True)
    print(f"Keys from {env}\n")
    run("Deepgram (ASR)", deepgram)
    run("OpenRouter key", openrouter_key)
    run("OpenRouter -> cerebras", lambda: openrouter_provider("cerebras"))
    run("OpenRouter -> groq", lambda: openrouter_provider("groq"))
    run("Groq direct", groq_direct)
    run("Qwen (builds)", qwen)
    run("Tavily (web search)", tavily)
    run("Google Places", places)
    run("Google token (Cal/Gmail)", google_token)
    run("GitHub Pages", github)
    fails = [r for r in results if r[1] == "FAIL"]
    print(f"\n{'ALL PASS' if not fails else f'{len(fails)} FAILED: ' + ', '.join(r[0] for r in fails)}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
