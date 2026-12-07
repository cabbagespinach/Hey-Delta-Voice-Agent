"""JSON-file storage and time parsing for the tools server (timers, reminders, notes).

State lives on disk so a restarted server (stdio servers restart with the agent) keeps
pending timers and reminders.
"""

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

DATA_DIR = Path(os.getenv("TOOLS_DATA_DIR", Path(__file__).resolve().parents[2] / "data"))


class JsonStore:
    """A list of dicts persisted to one JSON file."""

    def __init__(self, name: str):
        self.path = DATA_DIR / f"{name}.json"
        self.lock = threading.Lock()

    def load(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def save(self, items: list[dict]):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2))
        tmp.replace(self.path)


def new_id() -> str:
    return f"{int(time.time() * 1000) % 10**9:09d}"


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_UNITS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600, "day": 86400}


def parse_duration(text: str) -> int | None:
    """'10 minutes', '1 hour 30 minutes', '90 seconds', '1.5 hours' -> seconds."""
    total = 0.0
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|hr|day)s?\b", text.lower()):
        total += float(num) * _UNITS[unit]
    return int(total) if total > 0 else None


def parse_when(text: str, now: datetime | None = None) -> datetime | None:
    """Parse a reminder time.

    Accepts: 'in 20 minutes', 'in 2 hours', ISO '2026-10-23T09:00' or '2026-10-23 09:00',
    clock times '9:30', '9:30 pm', '21:00', '9 am' (today, or tomorrow if already past),
    'tomorrow 9 am' / 'tomorrow at 9:30', and weekdays 'friday 3 pm' / 'on next monday at 10'
    (the next such day; today's weekday means next week).
    """
    now = now or datetime.now()
    t = text.strip().lower()
    if t.startswith("in "):
        secs = parse_duration(t)
        return now + timedelta(seconds=secs) if secs else None
    try:
        return datetime.fromisoformat(text.strip())
    except ValueError:
        pass
    day = now.date()
    fixed_day = False
    t = t.removeprefix("on ").removeprefix("next ").strip()
    if t.startswith("tomorrow"):
        day += timedelta(days=1)
        fixed_day = True
        t = t.removeprefix("tomorrow").strip().removeprefix("at").strip()
    for i, name in enumerate(WEEKDAYS):
        if t.startswith(name):
            day += timedelta(days=(i - now.weekday()) % 7 or 7)
            fixed_day = True
            t = t.removeprefix(name).strip().removeprefix("at").strip()
            break
    t = {"noon": "12 pm", "midnight": "12 am"}.get(t, t)
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", t)
    if not m:
        return None
    hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    when = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    if when <= now and not fixed_day:
        when += timedelta(days=1)
    return when


def say_duration(seconds: float) -> str:
    """Spoken form: 600 -> '10 minutes', 5400 -> '1 hour 30 minutes', 45 -> '45 seconds'."""
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if s and not h:
        parts.append(f"{s} second{'s' if s != 1 else ''}")
    return " ".join(parts) or "0 seconds"


def say_time(dt: datetime, now: datetime | None = None) -> str:
    """Spoken form: 'at 9:30 PM today', 'at 9 AM tomorrow', 'at 3 PM on Friday, 24 October'."""
    now = now or datetime.now()
    clock = dt.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    if dt.date() == now.date():
        return f"at {clock} today"
    if dt.date() == now.date() + timedelta(days=1):
        return f"at {clock} tomorrow"
    return f"at {clock} on {dt.strftime('%A, %d %B').replace(' 0', ' ')}"
