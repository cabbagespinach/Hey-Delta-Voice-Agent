"""Google Calendar and Gmail for the tools server.

Uses the OAuth token in GOOGLE_TOKEN_FILE (made once on a laptop with make_google_token.py;
scopes calendar.events + gmail.readonly), refreshing and saving it when needed. Gmail is
read-only: nothing is sent or deleted. The Google client is blocking, so the server calls
these functions in a worker thread.
"""

import base64
import html
import os
import re
from datetime import datetime, timedelta
from email.utils import parseaddr
from pathlib import Path

from store import say_time

_services: dict[str, object] = {}
_last_unread: list[str] = []  # message IDs from the last gmail_unread_summary, for "read the second one"


class NotSetUp(Exception):
    pass


def _service(name: str, version: str):
    if name in _services:
        return _services[name]
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError:
        raise NotSetUp("the Google client isn't installed (pip install google-api-python-client google-auth)")
    tok = Path(os.path.expanduser(os.getenv("GOOGLE_TOKEN_FILE", "~/.secrets/google_token.json")))
    if not tok.exists():
        raise NotSetUp(f"there's no Google token at {tok}")
    creds = Credentials.from_authorized_user_file(str(tok))
    if not creds.valid:
        creds.refresh(Request())  # RefreshError = token expired (Testing mode: 7 days) or revoked
        tok.write_text(creds.to_json())
    _services[name] = build(name, version, credentials=creds, cache_discovery=False)
    return _services[name]


# --- Calendar -------------------------------------------------------------------------------

def _event_start(e: dict) -> tuple[datetime, bool]:
    """(local start time, all-day?)."""
    s = e["start"]
    if "dateTime" in s:
        return datetime.fromisoformat(s["dateTime"]).astimezone().replace(tzinfo=None), False
    return datetime.fromisoformat(s["date"]), True


def list_events(first_day: datetime, days: int) -> str:
    cal = _service("calendar", "v3")
    start = first_day.replace(hour=0, minute=0, second=0, microsecond=0)
    if start.date() == datetime.now().date():
        start = datetime.now()  # today: only what's still coming
    end = first_day.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=days)
    items = cal.events().list(calendarId="primary", timeMin=start.astimezone().isoformat(),
                              timeMax=end.astimezone().isoformat(), singleEvents=True,
                              orderBy="startTime", maxResults=10).execute().get("items", [])
    span = "today" if days == 1 and first_day.date() == datetime.now().date() else \
        "tomorrow" if days == 1 and first_day.date() == datetime.now().date() + timedelta(days=1) else \
        f"on {first_day.strftime('%A')}" if days == 1 else f"in the next {days} days"
    if not items:
        return f"You have nothing on your calendar {span}."
    parts = []
    for e in items:
        at, all_day = _event_start(e)
        title = e.get("summary", "an untitled event")
        if all_day:
            parts.append(f"{title} all day" + ("" if days == 1 else f" on {at.strftime('%A')}"))
        else:
            when = say_time(at)
            parts.append(f"{title} {when.removesuffix(' today').removesuffix(' tomorrow') if days == 1 else when}")
    return f"{len(items)} event{'s' if len(items) != 1 else ''} {span}: " + "; ".join(parts) + "."


def create_event(title: str, start: datetime, minutes: int, location: str = "") -> str:
    cal = _service("calendar", "v3")
    body = {"summary": title,
            "start": {"dateTime": start.astimezone().isoformat()},
            "end": {"dateTime": (start + timedelta(minutes=minutes)).astimezone().isoformat()}}
    if location:
        body["location"] = location
    cal.events().insert(calendarId="primary", body=body).execute()
    return f"Added {title} to your calendar {say_time(start)}."


# --- Gmail ----------------------------------------------------------------------------------

def _sender(raw: str) -> str:
    name, addr = parseaddr(raw)
    return name or addr.split("@")[0]


def unread_summary(count: int) -> str:
    gm = _service("gmail", "v1")
    res = gm.users().messages().list(userId="me", q="is:unread in:inbox", maxResults=count).execute()
    msgs = res.get("messages", [])
    _last_unread[:] = [m["id"] for m in msgs]
    if not msgs:
        return "You have no unread emails."
    lines = []
    for i, m in enumerate(msgs, 1):
        meta = gm.users().messages().get(userId="me", id=m["id"], format="metadata",
                                         metadataHeaders=["Subject", "From"]).execute()
        h = {x["name"]: x["value"] for x in meta["payload"]["headers"]}
        lines.append(f"{i}. from {_sender(h.get('From', 'someone'))}: {h.get('Subject') or 'no subject'}")
    total = res.get("resultSizeEstimate", len(msgs))
    head = f"You have about {total} unread emails. The newest {len(msgs)}" if total > len(msgs) else \
        f"You have {len(msgs)} unread email{'s' if len(msgs) != 1 else ''}"
    return f"{head}: " + "; ".join(lines) + "."


def _body_text(payload: dict) -> str:
    """Plain text of a message: the text/plain part, else text/html with tags stripped."""
    parts, plain, rich = [payload], [], []
    while parts:
        p = parts.pop(0)
        parts.extend(p.get("parts", []))
        data = p.get("body", {}).get("data")
        if not data:
            continue
        text = base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
        if p.get("mimeType") == "text/plain":
            plain.append(text)
        elif p.get("mimeType") == "text/html":
            rich.append(html.unescape(re.sub(r"(?s)<(style|script).*?</\1>|<[^>]+>", " ", text)))
    text = "\n".join(plain or rich)
    text = re.sub(r"https?://\S+", "(link)", text)  # never read URLs aloud
    return re.sub(r"\s+", " ", text).strip()


def read_email(which: str, max_chars: int = 1200) -> str:
    gm = _service("gmail", "v1")
    w = which.strip().lower()
    numbers = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": -1, "latest": 1, "newest": 1}
    idx = int(w) if w.isdigit() else numbers.get(w)
    if idx is not None and _last_unread:
        try:
            msg_id = _last_unread[idx - 1 if idx > 0 else idx]
        except IndexError:
            return f"There are only {len(_last_unread)} emails in the list."
    else:
        query = "in:inbox" if (idx is not None or not w) else f"in:inbox {which}"
        found = gm.users().messages().list(userId="me", q=query, maxResults=1).execute().get("messages", [])
        if not found:
            return f"I couldn't find an email matching {which}."
        msg_id = found[0]["id"]
    msg = gm.users().messages().get(userId="me", id=msg_id, format="full").execute()
    h = {x["name"]: x["value"] for x in msg["payload"]["headers"]}
    body = _body_text(msg["payload"]) or msg.get("snippet", "")
    if len(body) > max_chars:
        body = body[:max_chars].rsplit(" ", 1)[0] + " ... (cut off)"
    return (f"Email from {_sender(h.get('From', 'someone'))}, subject {h.get('Subject') or 'none'}. "
            f"Content: {body}")
