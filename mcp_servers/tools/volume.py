"""Speaker volume and mute for the tools server.

Controls the default output (which should be the echo-cancel sink, so speech and music both
follow it). Backend: wpctl (PipeWire, Raspberry Pi OS Bookworm) if installed, else pactl
(PulseAudio). VOLUME_BACKEND=fake (tests) keeps the volume in data/volume.json instead.
"""

import os
import re
import shutil
import subprocess

from store import JsonStore

MAX_PERCENT = 100
_fake = JsonStore("volume")


def _backend() -> str:
    choice = os.getenv("VOLUME_BACKEND", "")
    if choice == "fake":
        return "fake"
    if choice in ("", "wpctl") and shutil.which("wpctl"):
        return "wpctl"
    if choice in ("", "pactl") and shutil.which("pactl"):
        return "pactl"
    raise RuntimeError("no volume control found: install pipewire (wpctl) or pulseaudio-utils (pactl)")


def _run(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=True).stdout


def get() -> tuple[int, bool]:
    """(volume percent, muted)."""
    b = _backend()
    if b == "fake":
        state = (_fake.load() or [{"percent": 50, "muted": False}])[0]
        return state["percent"], state["muted"]
    if b == "wpctl":
        out = _run("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")  # "Volume: 0.40 [MUTED]"
        return round(float(re.search(r"[\d.]+", out).group()) * 100), "MUTED" in out
    vol = _run("pactl", "get-sink-volume", "@DEFAULT_SINK@")
    mute = _run("pactl", "get-sink-mute", "@DEFAULT_SINK@")
    return int(re.search(r"(\d+)%", vol).group(1)), "yes" in mute


def set_percent(percent: int):
    percent = max(0, min(MAX_PERCENT, percent))
    b = _backend()
    if b == "fake":
        _fake.save([{"percent": percent, "muted": get()[1]}])
    elif b == "wpctl":
        _run("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{percent / 100:.2f}")
    else:
        _run("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent}%")


def set_muted(muted: bool):
    b = _backend()
    if b == "fake":
        _fake.save([{"percent": get()[0], "muted": muted}])
    elif b == "wpctl":
        _run("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0")
    else:
        _run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0")
