"""Saved user preferences, added to the system prompt every turn (they survive restarts).

The tools server writes them (remember_preference / forget_preference) to
data/preferences.json (or TOOLS_DATA_DIR); the agent only reads the file.
"""

import json
import os
from pathlib import Path

DATA_DIR = Path(os.getenv("TOOLS_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))


def load_preferences() -> list[str]:
    try:
        return [p["text"] for p in json.loads((DATA_DIR / "preferences.json").read_text())]
    except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
        return []


def with_preferences(system_prompt: str, prefs: list[str]) -> str:
    if not prefs:
        return system_prompt
    return system_prompt + "\nWhat you know about the user (saved preferences):\n" + "\n".join(f"- {p}" for p in prefs)
