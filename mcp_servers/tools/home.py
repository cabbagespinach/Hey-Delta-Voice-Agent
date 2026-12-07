"""Simulated smart home for the tools server: lights per room (on/off, color) and one thermostat.

No real devices. The state is kept in data/home.json, so it survives a restart and can be
watched while testing: python mcp_servers/tools/home.py --watch
Rooms come from HOME_ROOMS in .env (comma-separated), default below.
"""

import argparse
import json
import os
import time

from store import JsonStore

ROOMS = [r.strip().lower() for r in (os.getenv("HOME_ROOMS") or
                                     "living room,bedroom,kitchen,bathroom,dining room,office").split(",") if r.strip()]
ALL_WORDS = {"", "all", "every", "everywhere", "house", "whole house", "home", "all rooms"}
COLORS = {"white", "warm white", "cool white", "red", "orange", "yellow", "green", "blue", "purple",
          "violet", "pink", "cyan", "teal", "magenta", "lavender", "amber", "gold"}
MIN_TEMP, MAX_TEMP = 16, 30
store = JsonStore("home")


def default_state() -> dict:
    return {"lights": {r: {"on": False, "color": "warm white"} for r in ROOMS}, "thermostat": 24}


def load() -> dict:
    data = store.load()
    state = data if isinstance(data, dict) and data else default_state()
    for r in ROOMS:  # rooms added to HOME_ROOMS later
        state["lights"].setdefault(r, {"on": False, "color": "warm white"})
    return state


def resolve_rooms(room: str) -> list[str] | None:
    want = room.strip().lower().removesuffix(" lights").removesuffix(" light").removeprefix("the ").strip()
    if want in ALL_WORDS:
        return list(ROOMS)
    if want in ROOMS:
        return [want]
    near = [r for r in ROOMS if want in r or r in want or want.replace(" ", "") == r.replace(" ", "")]
    return near or None


def say_rooms(rooms: list[str]) -> str:
    if len(rooms) == len(ROOMS) and len(rooms) > 1:
        return "all the lights"
    return " and ".join(f"the {r} light" for r in rooms)


def unknown_room(room: str) -> str:
    return f"There's no {room} here. The rooms are: {', '.join(ROOMS)}."


def set_lights(on: bool, room: str = "") -> str:
    rooms = resolve_rooms(room)
    if rooms is None:
        return unknown_room(room)
    with store.lock:
        state = load()
        for r in rooms:
            state["lights"][r]["on"] = on
        store.save(state)
    return f"Turned {'on' if on else 'off'} {say_rooms(rooms)}."


def set_light_color(color: str, room: str = "") -> str:
    c = color.strip().lower().removesuffix(" color").removesuffix(" colour").strip()
    if c not in COLORS:
        return f"I can't make the lights {color}. Try red, blue, green, purple, pink, or warm white."
    rooms = resolve_rooms(room)
    if rooms is None:
        return unknown_room(room)
    with store.lock:
        state = load()
        for r in rooms:
            state["lights"][r] = {"on": True, "color": c}
        store.save(state)
    text = say_rooms(rooms)
    return f"{text[0].upper()}{text[1:]} {'is' if len(rooms) == 1 else 'are'} now {c}."


def set_temperature(degrees: float = 0, change: float = 0) -> str:
    with store.lock:
        state = load()
        target = degrees if degrees else state["thermostat"] + change
        if not degrees and not change:
            return f"The thermostat is at {state['thermostat']:g} degrees."
        if not MIN_TEMP <= target <= MAX_TEMP:
            return f"I can only set the temperature between {MIN_TEMP} and {MAX_TEMP} degrees."
        state["thermostat"] = round(target * 2) / 2
        store.save(state)
    return f"The thermostat is now set to {state['thermostat']:g} degrees."


def home_status(room: str = "") -> str:
    state = load()
    rooms = resolve_rooms(room)
    if rooms is None:
        return unknown_room(room)
    lights = state["lights"]
    on = [r for r in rooms if lights[r]["on"]]
    if len(rooms) == 1:
        r = rooms[0]
        light = f"The {r} light is on, {lights[r]['color']}." if on else f"The {r} light is off."
    elif not on:
        light = "All the lights are off."
    else:
        light = "Lights on: " + ", ".join(f"{r} ({lights[r]['color']})" for r in on) + "; the rest are off."
    return f"{light} The thermostat is set to {state['thermostat']:g} degrees."


def watch():
    """Print the house state whenever it changes (for testing in a second terminal)."""
    last = None
    print(f"Watching {store.path} (Ctrl+C to stop)")
    while True:
        state = load()
        if state != last:
            print(time.strftime("[%H:%M:%S]"), f"thermostat {state['thermostat']:g} C | " + " | ".join(
                f"{r}: {('ON ' + s['color']) if s['on'] else 'off'}" for r, s in state["lights"].items()), flush=True)
            last = json.loads(json.dumps(state))
        time.sleep(0.5)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Show the simulated smart home state.")
    ap.add_argument("--watch", action="store_true", help="keep printing changes")
    ap.add_argument("--reset", action="store_true", help="all lights off, thermostat 24")
    a = ap.parse_args()
    if a.reset:
        store.save(default_state())
    if a.watch:
        try:
            watch()
        except KeyboardInterrupt:
            pass
    else:
        print(home_status())
