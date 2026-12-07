"""Publishes a finished website build (tasks/<name>/ with an index.html) to GitHub Pages.

Runs in the agent (outside Qwen Code's wall), after the build ends; Qwen Code never sees the token.
One repo for every site (GITHUB_PAGES_REPO=user/repo in .env), each site in its own folder:
    <pages folder>/sites/<name>/   ->   https://<user>.github.io/<repo>/sites/<name>/
"sites/" keeps the builds away from anything else in the repo; publishing a folder again replaces only
that folder (files no longer in the build are removed from it). GitHub Pages is turned on (branch root)
if it isn't yet; if it is, its own branch and folder are used.

Only the GitHub REST API (no git needed), one commit per publish. Needs GITHUB_TOKEN with access to the
repo: classic token with the "repo" scope, or fine-grained (this repo) with Contents: write and Pages: write,
plus Administration: write only if Pages isn't turned on yet. Free GitHub Pages needs a public repo.

    python agent/github_publish.py tasks/<name>      # publish one folder by hand (same code the agent uses)
"""

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

API = os.getenv("GITHUB_API_URL", "https://api.github.com").rstrip("/")
SITES = "sites"
MAX_FILES = 300
MAX_BYTES = 50 * 1024 * 1024
SKIP_NAMES = {"__pycache__", "node_modules", ".git"}


class PublishError(Exception):
    pass


def settings() -> tuple[str, str]:
    token = os.getenv("GITHUB_TOKEN", "").strip().strip('"')
    repo = os.getenv("GITHUB_PAGES_REPO", "").strip().strip('"').strip("/")
    if not token or token.startswith("your-"):
        raise PublishError("GITHUB_TOKEN is missing in .env")
    if not repo or repo.startswith("your-") or repo.count("/") != 1:
        raise PublishError("GITHUB_PAGES_REPO in .env must be user/repo")
    return token, repo


def _call(token: str, method: str, path: str, body: dict | None = None, ok=(200, 201)):
    req = urllib.request.Request(f"{API}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "me3-publish",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            code, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {"message": raw[:200].decode(errors="replace")}
    if code not in ok:
        msg = data.get("message", "") if isinstance(data, dict) else ""
        hint = {401: " (the token is wrong or expired)", 403: " (the token lacks permission for this repo)",
                404: " (no such repo, or the token can't see it)"}.get(code, "")
        raise PublishError(f"GitHub {method} {path.split('?')[0]}: HTTP {code} {msg[:120]}{hint}")
    return code, data


def site_files(folder: Path) -> list[Path]:
    files = []
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if any(part in SKIP_NAMES or part.startswith(".") for part in rel.parts) or not p.is_file() or p.is_symlink():
            continue
        files.append(p)
    if len(files) > MAX_FILES:
        raise PublishError(f"too many files ({len(files)}, at most {MAX_FILES})")
    if sum(p.stat().st_size for p in files) > MAX_BYTES:
        raise PublishError("the build is over 50 MB")
    return files


def _pages(token: str, repo: str, branch: str) -> dict:
    """The Pages site (html_url, source branch / path); turned on from <branch> root if it is off."""
    code, data = _call(token, "GET", f"/repos/{repo}/pages", ok=(200, 404))
    if code == 200:
        return data
    _call(token, "POST", f"/repos/{repo}/pages", {"build_type": "legacy", "source": {"branch": branch, "path": "/"}},
          ok=(201, 409))   # 409: turned on meanwhile
    _, data = _call(token, "GET", f"/repos/{repo}/pages")
    return data


def publish(folder: Path, name: str | None = None) -> str:
    """Pushes folder to the Pages repo; returns the site's URL. Raises PublishError."""
    folder = Path(folder).resolve()
    name = name or folder.name
    if not (folder / "index.html").is_file():
        raise PublishError("there is no index.html")
    token, repo = settings()
    files = site_files(folder)
    _, info = _call(token, "GET", f"/repos/{repo}")
    if info.get("private"):
        raise PublishError(f"{repo} is private; free GitHub Pages needs a public repo")
    default = info.get("default_branch") or "main"
    pages = _pages(token, repo, default)
    branch = (pages.get("source") or {}).get("branch") or default
    base = ((pages.get("source") or {}).get("path") or "/").strip("/")
    prefix = "/".join(p for p in (base, SITES, name) if p)

    _, ref = _call(token, "GET", f"/repos/{repo}/git/ref/heads/{quote(branch)}")
    head = ref["object"]["sha"]
    _, commit = _call(token, "GET", f"/repos/{repo}/git/commits/{head}")
    _, tree = _call(token, "GET", f"/repos/{repo}/git/trees/{commit['tree']['sha']}?recursive=1")
    new_paths = {f"{prefix}/{p.relative_to(folder).as_posix()}" for p in files}
    entries = [{"path": t["path"], "mode": "100644", "type": "blob", "sha": None}       # removed from the build
               for t in tree.get("tree", []) if t.get("type") == "blob"
               and t["path"].startswith(prefix + "/") and t["path"] not in new_paths]
    for p in files:
        _, blob = _call(token, "POST", f"/repos/{repo}/git/blobs",
                        {"content": base64.b64encode(p.read_bytes()).decode(), "encoding": "base64"})
        entries.append({"path": f"{prefix}/{p.relative_to(folder).as_posix()}", "mode": "100644", "type": "blob",
                        "sha": blob["sha"]})
    _, new_tree = _call(token, "POST", f"/repos/{repo}/git/trees", {"base_tree": commit["tree"]["sha"], "tree": entries})
    if new_tree["sha"] != commit["tree"]["sha"]:
        _, new_commit = _call(token, "POST", f"/repos/{repo}/git/commits",
                              {"message": f"Publish {name}", "tree": new_tree["sha"], "parents": [head]})
        _call(token, "PATCH", f"/repos/{repo}/git/refs/heads/{quote(branch)}", {"sha": new_commit["sha"]})
    site = pages.get("html_url") or f"https://{repo.split('/')[0].lower()}.github.io/{repo.split('/')[1]}/"
    return site.rstrip("/") + "/" + "/".join(quote(p) for p in (SITES, name)) + "/"


def save_record(log_dir: Path, name: str, url: str = "", error: str = ""):
    """results/task_logs/<name>.publish.json, for the dashboard."""
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{name}.publish.json").write_text(json.dumps(
        {"url": url, "error": error, "at": time.time()}), encoding="utf-8")


if __name__ == "__main__":
    from dotenv import load_dotenv
    env = Path("/home/heydelta/ME3/.env")
    load_dotenv(env if env.exists() else Path(__file__).resolve().parents[1] / ".env")
    if len(sys.argv) != 2:
        sys.exit("python agent/github_publish.py tasks/<name>")
    try:
        print(publish(Path(sys.argv[1])))
    except PublishError as e:
        sys.exit(f"Not published: {e}")
