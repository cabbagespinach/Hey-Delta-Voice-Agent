"""The live transcript, on its own, in a second terminal while --voice runs (PLAN step 18).

Shows what the device hears as it happens: the loudness against the gate, the speech probability,
the words as they are recognized, what was dropped for being too quiet, and the queue. The thinking and the replies stay in the
first terminal. Reads results/live_hearing.jsonl, which voice_agent.py rewrites on every run.

    python agent/live_view.py
"""

import json
import sys
import time
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "results" / "live_hearing.jsonl"
BAR_FROM, BAR_TO, BAR_WIDTH = -70.0, -10.0, 30


def bar(level: float, gate: float | None) -> str:
    def place(db):
        return round((min(max(db, BAR_FROM), BAR_TO) - BAR_FROM) / (BAR_TO - BAR_FROM) * BAR_WIDTH)
    cells = ["#"] * place(level) + ["."] * (BAR_WIDTH - place(level))
    if gate is not None:
        cells[min(place(gate), BAR_WIDTH - 1)] = "|"
    return "".join(cells)


def show(event: dict, gate: float | None) -> float | None:
    kind = event["type"]
    if kind == "start":
        gate = event.get("gate")
        print(f"--- new run, loudness gate {f'{gate:.0f} dBFS' if gate is not None else 'off'} "
              "(| on the bar) ---")
    elif kind == "queue":
        print(f"\r\033[KQUEUE: {event['text']}")
    elif kind == "state":
        print(f"\r\033[K[{event['text']}]")
    elif kind == "live":
        verdict = {True: "SENDING", False: "too quiet", None: "checking"}[event["passed"]]
        print(f"\r\033[K{event['level']:4.0f} dBFS [{bar(event['level'], gate)}] {verdict}  {event.get('text', '')}",
              end="", flush=True)
    elif kind == "idle":
        print(f"\r\033[K{event['level']:4.0f} dBFS [{bar(event['level'], gate)}] not speech "
              f"(probability {event['speech']:.2f}, needs {event['needs']:.2f})", end="", flush=True)
    elif kind == "dropped":
        against = f" (gate {gate:.0f})" if gate is not None else ""
        print(f"\r\033[KDROPPED, {event.get('why', 'too quiet')}: {event['level']:.0f} dBFS{against}, not transcribed")
    elif kind == "pause":
        print(f"\r\033[KPAUSED by {event['why']}: {event['text']}")
    elif kind == "late":
        print(f"\r\033[KLATE WORDS? {event['why']}: {event['text']}")
    elif kind == "final":
        print(f"\r\033[KYOU ({event['level']:.0f} dBFS): {event['text'] or '(no words)'}")
    return gate


def main():
    print(f"Waiting for {PATH.name}. Start the agent with --voice in another terminal. Ctrl+C to stop.")
    gate, position, partial = None, 0, ""
    try:
        while True:
            if PATH.exists():
                if PATH.stat().st_size < position:  # a new run
                    position, partial = 0, ""
                with open(PATH, encoding="utf-8") as f:
                    f.seek(position)
                    chunk = f.read()
                    position = f.tell()
                lines = (partial + chunk).split("\n")
                partial = lines.pop()
                for line in lines:
                    if line.strip():
                        gate = show(json.loads(line), gate)
            time.sleep(0.05)
    except KeyboardInterrupt:
        print()
        sys.exit(0)


if __name__ == "__main__":
    main()
