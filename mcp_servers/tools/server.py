"""`tools` MCP server (PLAN step 16): the voice agent's task tools.

Tools here: get_datetime, get_weather, set_timer / list_timers / cancel_timer,
add_note / read_notes, set_reminder / list_reminders / cancel_reminder, system_status,
web_search, play_music / media_control / now_playing, set_alarm / list_alarms / cancel_alarm /
stop_alarm, simulated smart home (set_lights / set_light_color / set_temperature / home_status),
set_volume / mute, Google Calendar (calendar_list_events / calendar_create_event), Gmail
(gmail_unread_summary / gmail_read_email, read-only), find_places (Google Places),
remember_preference / list_preferences / forget_preference, plus poll_due_alerts, duck_music and device_state (internal: the agent polls it to announce finished timers and due
reminders, and to start alarms ringing; hide it from the LLM with MCPClient(tools_filter=...)).

Not here yet (need the paired phone): call / send_text.

For the home dashboard (dashboard/server.py), a background thread writes what only this process
knows (music playing / paused and the song, alarm ringing) to data/live.json every second.

Replies are short plain sentences meant to be spoken. Timers, reminders, alarms, notes and the
smart home state are kept in JSON files under data/ (or TOOLS_DATA_DIR), so they survive a
server restart. Music and the alarm ring play from this process, so use ONE server process
(one MCP session) for both the LLM's tool calls and the alert polling.

    python mcp_servers/tools/server.py                  # stdio (the agent launches it)
    python mcp_servers/tools/server.py --http --port 8003
"""

import argparse
import asyncio
import atexit
import json
import logging
import os
import random
import shutil
import subprocess
import threading
import time
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

ENV_FILE = Path("/home/heydelta/ME3/.env")  # the Pi; elsewhere the project .env
load_dotenv(ENV_FILE if ENV_FILE.exists() else Path(__file__).resolve().parents[2] / ".env")  # before the local modules read their settings

import google_api  # noqa: E402
import home  # noqa: E402
import media  # noqa: E402
import volume  # noqa: E402
import web  # noqa: E402
from store import DATA_DIR, JsonStore, new_id, parse_duration, parse_when, say_duration, say_time  # noqa: E402

logging.getLogger("httpx").setLevel(logging.WARNING)  # don't log every weather request

mcp = MCPServer("tools")
timers = JsonStore("timers")
reminders = JsonStore("reminders")
notes = JsonStore("notes")
alarms = JsonStore("alarms")
preferences = JsonStore("preferences")  # the agent also reads this file into its system prompt
MAX_PREFERENCES = 30
music = media.MusicPlayer()
DUCKED_VOLUME = 30  # percent of the music's own volume while someone talks
ringer = media.Ringer(music, ring_secs=float(os.getenv("ALARM_RING_SECS", "60")))
atexit.register(ringer.stop)
atexit.register(music.stop)


# --- Basics -------------------------------------------------------------------------------

@mcp.tool()
def get_datetime() -> str:
    """Get the current local date, time and day of the week."""
    now = datetime.now()
    clock = now.strftime("%I:%M %p").lstrip("0")
    return f"It's {clock} on {now.strftime('%A')}, {now.day} {now.strftime('%B %Y')}."


@mcp.tool()
async def get_weather(location: str = "", day: str = "today") -> str:
    """Get the current weather and forecast for a city.

    location: city name, e.g. "Manila"; leave empty for the user's home city.
    day: "today", "tomorrow", a weekday like "friday", or a date "2026-10-24" (up to 7 days ahead).
    """
    try:
        return await web.weather(location or None, day)
    except Exception as e:
        return f"I couldn't get the weather right now ({type(e).__name__})."


@mcp.tool()
def system_status() -> str:
    """Report the device's health: CPU temperature, load, memory, disk space, uptime and Wi-Fi network."""
    parts = []
    try:
        temp = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
        parts.append(f"CPU temperature is {temp:.0f} degrees")
    except OSError:
        pass
    load1, _, _ = os.getloadavg()
    parts.append(f"load is {load1:.1f} across {os.cpu_count()} cores")
    try:
        mem = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
        total = int(mem["MemTotal"].split()[0]) / 1024**2
        avail = int(mem["MemAvailable"].split()[0]) / 1024**2
        parts.append(f"{avail:.1f} of {total:.1f} gigabytes of memory free")
    except (OSError, KeyError, ValueError):
        pass
    disk = shutil.disk_usage("/")
    parts.append(f"{disk.free / 1024**3:.0f} gigabytes of disk free")
    try:
        up = float(Path("/proc/uptime").read_text().split()[0])
        parts.append(f"up for {say_duration(up - up % 60 if up > 3600 else up)}")
    except OSError:
        pass
    if shutil.which("iwgetid"):
        ssid = subprocess.run(["iwgetid", "-r"], capture_output=True, text=True).stdout.strip()
        parts.append(f"connected to Wi-Fi {ssid}" if ssid else "not on Wi-Fi")
    return ", ".join(parts).capitalize() + "."


@mcp.tool()
async def web_search(query: str) -> str:
    """Search the web for current information (news, facts, prices, anything not known offline).

    query: what to search for, as a short search phrase.
    """
    try:
        return await web.web_search(query)
    except Exception as e:
        return f"Web search failed ({type(e).__name__})."


# --- Timers -------------------------------------------------------------------------------

@mcp.tool()
def set_timer(duration: str, label: str = "") -> str:
    """Start a countdown timer.

    duration: e.g. "10 minutes", "1 hour 30 minutes", "90 seconds".
    label: optional name, e.g. "pasta".
    """
    secs = parse_duration(duration)
    if not secs:
        return f"I didn't understand the duration {duration!r}."
    with timers.lock:
        items = timers.load()
        items.append({"id": new_id(), "label": label.strip(), "seconds": secs, "fire_at": time.time() + secs})
        timers.save(items)
    name = f"{label.strip()} timer" if label.strip() else "timer"
    return f"{name[0].upper()}{name[1:]} set for {say_duration(secs)}."


@mcp.tool()
def list_timers() -> str:
    """List the running timers and how much time is left on each."""
    now = time.time()
    items = sorted((t for t in timers.load() if t["fire_at"] > now), key=lambda t: t["fire_at"])
    if not items:
        return "No timers are running."
    lines = [f"{t['label'] or 'unnamed'} timer: {say_duration(t['fire_at'] - now)} left" for t in items]
    return f"{len(items)} timer{'s' if len(items) != 1 else ''} running. " + "; ".join(lines) + "."


@mcp.tool()
def cancel_timer(label: str = "") -> str:
    """Cancel a running timer.

    label: the timer's name; "all" cancels every timer; empty cancels the only (or most recent) timer.
    """
    now = time.time()
    with timers.lock:
        items = [t for t in timers.load() if t["fire_at"] > now]
        if not items:
            return "No timers are running."
        want = label.strip().lower()
        if want == "all":
            gone = items
        elif want:
            gone = [t for t in items if want in t["label"].lower()]
            if not gone:
                return f"There's no {label} timer."
        else:
            gone = [max(items, key=lambda t: t["fire_at"] - t["seconds"])]
        timers.save([t for t in items if t not in gone])
    names = ", ".join(f"{t['label'] or 'unnamed'} timer" for t in gone)
    return f"Cancelled the {names}."


# --- Notes --------------------------------------------------------------------------------

@mcp.tool()
def add_note(text: str) -> str:
    """Save a short note, e.g. a shopping item or an idea.

    text: the note's content.
    """
    with notes.lock:
        items = notes.load()
        items.append({"id": new_id(), "text": text.strip(), "created": datetime.now().isoformat(timespec="seconds")})
        notes.save(items)
    return f"Noted: {text.strip()}."


@mcp.tool()
def read_notes(count: int = 5) -> str:
    """Read back the most recent saved notes.

    count: how many of the newest notes to read (default 5).
    """
    items = notes.load()
    if not items:
        return "You have no notes."
    recent = items[-max(1, count):]
    body = "; ".join(f"{i}. {n['text']}" for i, n in enumerate(reversed(recent), 1))
    return f"You have {len(items)} note{'s' if len(items) != 1 else ''}. Most recent: {body}."


# --- Reminders ----------------------------------------------------------------------------

@mcp.tool()
def set_reminder(text: str, when: str) -> str:
    """Set a reminder that will be announced at a given time.

    text: what to remind about, e.g. "take out the trash".
    when: "in 20 minutes", "9:30 pm", "tomorrow 8 am", or an ISO time "2026-10-24T09:00".
    """
    at = parse_when(when)
    if not at:
        return f"I didn't understand the time {when!r}."
    if at <= datetime.now():
        return "That time has already passed."
    with reminders.lock:
        items = reminders.load()
        items.append({"id": new_id(), "text": text.strip(), "when": at.isoformat(timespec="seconds"), "done": False})
        reminders.save(items)
    return f"I'll remind you to {text.strip()} {say_time(at)}."


@mcp.tool()
def list_reminders() -> str:
    """List upcoming reminders."""
    items = sorted((r for r in reminders.load() if not r["done"]), key=lambda r: r["when"])
    if not items:
        return "You have no upcoming reminders."
    body = "; ".join(f"{r['text']} {say_time(datetime.fromisoformat(r['when']))}" for r in items)
    return f"{len(items)} upcoming reminder{'s' if len(items) != 1 else ''}: {body}."


@mcp.tool()
def cancel_reminder(text: str) -> str:
    """Cancel an upcoming reminder.

    text: words from the reminder, e.g. "trash"; "all" cancels every upcoming reminder.
    """
    want = text.strip().lower()
    with reminders.lock:
        items = reminders.load()
        pending = [r for r in items if not r["done"]]
        gone = pending if want == "all" else [r for r in pending if want and want in r["text"].lower()]
        if not gone:
            return f"I couldn't find a reminder about {text}."
        reminders.save([r for r in items if r not in gone])
    return f"Cancelled {len(gone)} reminder{'s' if len(gone) != 1 else ''}: " + "; ".join(r["text"] for r in gone) + "."


# --- Music and media control --------------------------------------------------------------

@mcp.tool()
async def play_music(query: str = "", shuffle: bool = True) -> str:
    """Play music from YouTube Music. Vague requests are fine: just pick something.

    query: artist, song, album or genre, e.g. "Taylor Swift", "love story", "jazz";
           leave empty for popular songs ("play some music").
    shuffle: shuffle the matching songs (default true); the best match for a song name still plays first.
    """
    if media.music_source() == "youtube":
        try:
            found = await asyncio.to_thread(media.search_youtube, query)
        except Exception:  # no internet / ytmusicapi missing: use the local folder below
            found = []
        if found:
            ringer.stop()
            if shuffle and len(found) > 1:  # keep the best match first, shuffle the rest
                found = [found[0]] + random.sample(found[1:], len(found) - 1)
            try:
                music.play(found, shuffle=False)
            except RuntimeError as e:
                return f"I can't play music: {e}."
            return f"Playing {found[0].spoken()}, then {len(found) - 1} more."
    library = media.scan_library()
    if not library:
        return f"Your music folder is empty. Add songs to {media.MUSIC_DIR}."
    tracks = media.find_tracks(library, query)
    if not tracks:
        artists = sorted({t.artist for t in library if t.artist})[:3]
        hint = f" You have music by {', '.join(artists)}." if artists else ""
        return f"I couldn't find {query} in your music.{hint}"
    ringer.stop()
    try:
        music.play(tracks, shuffle)
    except RuntimeError as e:
        return f"I can't play music: {e}."
    more = f", then {len(tracks) - 1} more" if len(tracks) > 1 else ""
    return f"Playing {music.queue[0].spoken()}{more}."


@mcp.tool()
def media_control(action: str) -> str:
    """Control the music that is playing.

    action: "pause", "resume", "next", "previous", or "stop".
    """
    a = action.strip().lower()
    if a in ("pause",):
        return "Paused." if music.pause() else "Nothing is playing."
    if a in ("resume", "play", "continue", "unpause"):
        return "Resuming." if music.resume() else ("It's already playing." if music.playing() else "Nothing is paused.")
    if a in ("next", "skip"):
        t = music.skip(+1)
        return f"Next: {t.spoken()}." if t else "That was the last song."
    if a in ("previous", "back", "prev"):
        t = music.skip(-1)
        return f"Back to {t.spoken()}." if t else "This is the first song."
    if a == "stop":
        return "Stopped the music." if music.stop() else "Nothing is playing."
    return f"I can't {action} the music. Try pause, resume, next, previous or stop."


@mcp.tool()
def now_playing() -> str:
    """Say which song is playing right now."""
    t = music.current()
    if not t:
        return "Nothing is playing."
    left = len(music.queue) - music.index - 1
    return f"{'Paused on' if music.paused else 'This is'} {t.spoken()}" + (f", {left} more after this." if left else ".")


# --- Alarms -------------------------------------------------------------------------------

@mcp.tool()
def set_alarm(time: str, label: str = "") -> str:
    """Set an alarm that rings through the speaker at a given time.

    time: "6:30 am", "7 am", "tomorrow 5:45", "in 8 hours", or ISO "2026-10-28T06:30".
    label: optional name, e.g. "work".
    """
    at = parse_when(time)
    if not at:
        return f"I didn't understand the time {time!r}."
    if at <= datetime.now():
        return "That time has already passed."
    with alarms.lock:
        items = alarms.load()
        items.append({"id": new_id(), "label": label.strip(), "when": at.isoformat(timespec="seconds")})
        alarms.save(items)
    return f"Alarm set {say_time(at)}" + (f" for {label.strip()}." if label.strip() else ".")


@mcp.tool()
def list_alarms() -> str:
    """List the alarms that are set."""
    items = sorted(alarms.load(), key=lambda a: a["when"])
    if not items:
        return "You have no alarms set."
    body = "; ".join((f"{a['label']} " if a["label"] else "") + say_time(datetime.fromisoformat(a["when"]))
                     for a in items)
    return f"{len(items)} alarm{'s' if len(items) != 1 else ''}: {body}."


@mcp.tool()
def cancel_alarm(which: str = "") -> str:
    """Cancel an alarm that is set (not one that is ringing; use stop_alarm for that).

    which: the alarm's label or time, e.g. "work" or "6:30"; "all" cancels every alarm;
           empty cancels the next one.
    """
    want = which.strip().lower()
    with alarms.lock:
        items = sorted(alarms.load(), key=lambda a: a["when"])
        if not items:
            return "You have no alarms set."
        if want == "all":
            gone = items
        elif want:
            at = parse_when(which)
            gone = [a for a in items if (want in a["label"].lower()) or
                    (at and datetime.fromisoformat(a["when"]).strftime("%H:%M") == at.strftime("%H:%M"))]
            if not gone:
                return f"I couldn't find an alarm for {which}."
        else:
            gone = items[:1]
        alarms.save([a for a in items if a not in gone])
    body = "; ".join(say_time(datetime.fromisoformat(a["when"])) for a in gone)
    return f"Cancelled the alarm{'s' if len(gone) != 1 else ''} {body}."


@mcp.tool()
def stop_alarm() -> str:
    """Stop the alarm that is ringing right now."""
    return "Alarm stopped." if ringer.stop() else "No alarm is ringing."


# --- Smart home (simulated) ---------------------------------------------------------------

@mcp.tool()
def set_lights(on: bool, room: str = "") -> str:
    """Turn the lights on or off.

    on: true to turn on, false to turn off.
    room: e.g. "living room", "bedroom", "kitchen"; empty or "all" for every room.
    """
    return home.set_lights(on, room)


@mcp.tool()
def set_light_color(color: str, room: str = "") -> str:
    """Change the color of the lights (this also turns them on).

    color: e.g. "red", "blue", "green", "purple", "pink", "warm white".
    room: e.g. "bedroom"; empty or "all" for every room.
    """
    return home.set_light_color(color, room)


@mcp.tool()
def set_temperature(degrees: float = 0, change: float = 0) -> str:
    """Set the air conditioner / thermostat temperature in degrees Celsius.

    degrees: the target, e.g. 24. Leave 0 to change it relative to now instead.
    change: relative change, e.g. 2 for "two degrees warmer", -1 for "a bit cooler".
    """
    return home.set_temperature(degrees, change)


@mcp.tool()
def home_status(room: str = "") -> str:
    """Report which lights are on, their colors, and the thermostat setting.

    room: one room, or empty for the whole house.
    """
    return home.home_status(room)


# --- Volume -------------------------------------------------------------------------------

@mcp.tool()
def set_volume(level: int = -1, change: int = 0) -> str:
    """Set the speaker volume (music and the assistant's voice), in percent.

    level: the target, 0 to 100, e.g. 50. Leave -1 to change it relative to now instead.
    change: relative change, e.g. 10 for "louder", -10 for "quieter", -20 for "much quieter".
    """
    try:
        now, muted = volume.get()
        target = level if level >= 0 else now + (change or 10)
        volume.set_percent(target)
        if muted:
            volume.set_muted(False)
        new, _ = volume.get()
    except Exception as e:
        return f"I couldn't change the volume ({e})."
    return f"Volume is now {new} percent."


@mcp.tool()
def mute(on: bool = True) -> str:
    """Mute or unmute the speaker.

    on: true to mute, false to unmute.
    """
    try:
        volume.set_muted(on)
    except Exception as e:
        return f"I couldn't {'mute' if on else 'unmute'} the speaker ({e})."
    return "Muted." if on else "Sound is back on."


# --- Google Calendar and Gmail ------------------------------------------------------------

async def _google(fn, *args) -> str:
    try:
        return await asyncio.to_thread(fn, *args)
    except google_api.NotSetUp as e:
        return f"Google isn't set up: {e}."
    except Exception as e:
        if type(e).__name__ == "RefreshError":
            return "My Google sign-in expired. Re-create the token with make_google_token.py."
        return f"Google didn't answer ({type(e).__name__})."


@mcp.tool()
async def calendar_list_events(day: str = "today", days: int = 1) -> str:
    """List events on the user's Google Calendar.

    day: first day to check: "today", "tomorrow", a weekday like "friday", or "2026-10-30".
    days: how many days from there, e.g. 1 for one day, 7 for "this week".
    """
    first = web._resolve_day(day, date.today())
    if first is None:
        return f"I didn't understand the day {day!r}."
    return await _google(google_api.list_events, datetime.combine(first, datetime.min.time()), max(1, min(days, 31)))


@mcp.tool()
async def calendar_create_event(title: str, start: str, duration_minutes: int = 60, location: str = "") -> str:
    """Create an event on the user's Google Calendar. Read the details back and get a yes first.

    title: e.g. "Lunch with Ana".
    start: e.g. "tomorrow 12 pm", "friday 3 pm", "in 2 hours", or "2026-10-30 15:00".
    duration_minutes: length, default 60.
    location: optional place.
    """
    at = parse_when(start)
    if not at:
        return f"I didn't understand the time {start!r}. Use a date like 2026-10-30 15:00."
    if at <= datetime.now():
        return "That time has already passed."
    return await _google(google_api.create_event, title.strip(), at, max(5, duration_minutes), location.strip())


@mcp.tool()
async def gmail_unread_summary(count: int = 5) -> str:
    """List the newest unread emails in the inbox: who sent each one and the subject.

    count: how many to list (default 5).
    """
    return await _google(google_api.unread_summary, max(1, min(count, 10)))


@mcp.tool()
async def gmail_read_email(which: str = "1") -> str:
    """Read one email's content.

    which: its number from the last unread summary ("1", "2", "last"), or words to find it,
           e.g. a sender's name or subject words like "professor" or "invoice".
    """
    return await _google(google_api.read_email, which)


# --- Places -------------------------------------------------------------------------------

@mcp.tool()
async def find_places(query: str, near: str = "") -> str:
    """Find restaurants, shops and other places near a location, with ratings and whether they're open now.

    query: what to look for, e.g. "ramen", "coffee shop", "pharmacy open now".
    near: the area or city, e.g. "Imus, Cavite"; empty for the user's home city.
    """
    try:
        return await web.find_places(query, near or None)
    except Exception as e:
        return f"Place search failed ({type(e).__name__})."


# --- Preferences --------------------------------------------------------------------------

@mcp.tool()
def remember_preference(text: str) -> str:
    """Save a lasting preference the user stated, so it's used from now on (survives restarts).

    text: the preference as a short sentence, e.g. "Likes OPM and lo-fi music",
          "Prefers the aircon at 23 degrees". Not for one-off requests.
    """
    text = text.strip().rstrip(".")
    with preferences.lock:
        items = preferences.load()
        if any(p["text"].lower() == text.lower() for p in items):
            return f"I already know that: {text}."
        items.append({"id": new_id(), "text": text, "created": datetime.now().isoformat(timespec="seconds")})
        preferences.save(items[-MAX_PREFERENCES:])
    return f"Got it, I'll remember: {text}."


@mcp.tool()
def list_preferences() -> str:
    """Say which preferences about the user are saved."""
    items = preferences.load()
    if not items:
        return "I haven't saved any preferences yet."
    return f"{len(items)} saved preference{'s' if len(items) != 1 else ''}: " + "; ".join(p["text"] for p in items) + "."


@mcp.tool()
def forget_preference(text: str) -> str:
    """Delete a saved preference.

    text: words from it, e.g. "music"; "all" deletes every preference.
    """
    want = text.strip().lower()
    with preferences.lock:
        items = preferences.load()
        gone = items if want == "all" else [p for p in items if want and want in p["text"].lower()]
        if not gone:
            return f"I don't have a saved preference about {text}."
        preferences.save([p for p in items if p not in gone])
    return f"Forgot {len(gone)} preference{'s' if len(gone) != 1 else ''}: " + "; ".join(p["text"] for p in gone) + "."


# --- Internal: live state for the agent's system prompt ------------------------------------

@mcp.tool()
def device_state() -> str:
    """Internal (not for the LLM): one spoken-style line about what's happening right now.

    The agent adds it to the system prompt every turn, so a plain "stop" means the music (or a
    ringing alarm) even after the "play music" turn was trimmed from the history.
    """
    parts = []
    t = music.current()
    parts.append(f"music {'paused' if music.paused else 'playing'}: {t.spoken()}" if t else "no music playing")
    if ringer.ringing():
        parts.append("an alarm is ringing now")
    now = time.time()
    n = sum(1 for x in timers.load() if x["fire_at"] > now)
    if n:
        parts.append(f"{n} timer{'s' if n != 1 else ''} running")
    try:
        pct, muted = volume.get()
        parts.append(f"volume {pct} percent" + (", muted" if muted else ""))
    except Exception:
        pass
    return "; ".join(parts) + "."


# --- Internal: live state for the home dashboard -------------------------------------------

LIVE_FILE = DATA_DIR / "live.json"


def write_live_state():
    """Every second: music and alarm state to data/live.json (read-only use by the dashboard)."""
    while True:
        try:
            t = music.current()
            state = {"updated": time.time(), "pid": os.getpid(),
                     "music": {"state": "paused" if music.paused else "playing", "title": t.title,
                               "artist": t.artist, "queue_left": len(music.queue) - music.index - 1} if t else None,
                     "alarm_ringing": ringer.ringing(), "alarm_label": ringer.label if ringer.ringing() else ""}
            LIVE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = LIVE_FILE.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(state))
            tmp.replace(LIVE_FILE)
        except Exception:  # never let the dashboard file break the tools
            pass
        time.sleep(1)


# --- Internal: alerts for the agent ---------------------------------------------------------

@mcp.tool()
def duck_music(on: bool) -> str:
    """Internal (not for the LLM): lower the music while someone talks (on=true), or restore it."""
    return "lowered" if music.set_volume(DUCKED_VOLUME if on else 100) else "no music to change"


@mcp.tool()
def poll_due_alerts() -> str:
    """Internal (not for the LLM): return finished timers, due reminders and alarms as JSON, and clear them.

    A due alarm also starts ringing here (until stop_alarm, or ALARM_RING_SECS).
    """
    now = time.time()
    alerts = []
    with timers.lock:
        items = timers.load()
        for t in items:
            if t["fire_at"] <= now:
                alerts.append({"kind": "timer", "id": t["id"],
                               "message": f"Your timer for {say_duration(t['seconds'])} ended."})
        if alerts:
            timers.save([t for t in items if t["fire_at"] > now])
    with reminders.lock:
        items = reminders.load()
        changed = False
        for r in items:
            if not r["done"] and datetime.fromisoformat(r["when"]).timestamp() <= now:
                r["done"] = changed = True
                alerts.append({"kind": "reminder", "id": r["id"], "message": f"Reminder: {r['text']}."})
        if changed:
            reminders.save(items)
    with alarms.lock:
        items = alarms.load()
        due = [a for a in items if datetime.fromisoformat(a["when"]).timestamp() <= now]
        if due:
            alarms.save([a for a in items if a not in due])
    for a in due:
        clock = datetime.fromisoformat(a["when"]).strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
        alerts.append({"kind": "alarm", "id": a["id"], "message": f"Your alarm for {clock} is ringing."})
        ringer.start(a["label"])
    return json.dumps(alerts)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    ap.add_argument("--port", type=int, default=8003)
    args = ap.parse_args()
    threading.Thread(target=write_live_state, daemon=True).start()
    if args.http:
        mcp.run(transport="streamable-http", host="127.0.0.1", port=args.port)
    else:
        mcp.run()
