"""Music player (YouTube Music or a local folder) and alarm ringer for the tools server.

MUSIC_SOURCE=youtube (default): songs are found with ytmusicapi (search only, no account) and
streamed by mpv, which needs yt-dlp installed (pip install yt-dlp). If the search fails (no
internet, ytmusicapi missing) the local folder is used instead. MUSIC_SOURCE=local: folder only.

Local music comes from a folder (MUSIC_DIR, default /home/heydelta/Music). Organize it any way
you like; artist / album / genre are matched against folder and file names, and against the
file's tags when `mutagen` is installed. e.g. music/pop/Taylor Swift/Love Story.mp3

Playback runs a command-line player in a subprocess (mpv if installed, else ffplay), one track
at a time; this module keeps the queue. Pause / resume = SIGSTOP / SIGCONT on the player, so
any player works. Audio goes to the default output, which should be the echo-cancel sink so
the mic doesn't hear the music. MEDIA_PLAYER=fake (tests) runs a silent stand-in.
"""

import json
import socket
import tempfile
import math
import os
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import wave
from pathlib import Path

from store import DATA_DIR

MUSIC_DIR = Path(os.getenv("MUSIC_DIR", "/home/heydelta/Music"))
AUDIO_EXT = {".mp3", ".flac", ".ogg", ".opus", ".wav", ".m4a", ".aac"}
FILLER = {"play", "some", "music", "song", "songs", "track", "tracks", "by", "the", "a", "an", "me", "please",
          "something", "anything", "put", "on", "listen", "to", "from", "of", "my", "playlist", "album"}


def player_command(path: Path | str) -> list[str]:
    choice = os.getenv("MEDIA_PLAYER", "")
    stream = str(path).startswith("http")
    if stream and choice != "fake" and not shutil.which("yt-dlp"):
        raise RuntimeError("streaming needs yt-dlp: pip install yt-dlp (inside the venv)")
    if choice == "fake":
        return [sys.executable, "-c", "import time; time.sleep(30)", str(path)]
    if choice in ("", "mpv") and shutil.which("mpv"):
        return ["mpv", "--no-video", "--really-quiet"] + (["--ytdl-format=bestaudio/best"] if stream else []) + [str(path)]
    if stream:
        raise RuntimeError("streaming needs mpv and yt-dlp: sudo apt install mpv, pip install yt-dlp")
    if choice in ("", "ffplay") and shutil.which("ffplay"):
        return ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)]
    raise RuntimeError("no audio player found: install mpv (sudo apt install mpv)")


class Track:
    def __init__(self, path: Path):
        self.path = path
        rel = path.relative_to(MUSIC_DIR)
        self.title = re.sub(r"^\d+[\s._-]+", "", path.stem).replace("_", " ").strip()  # drop "01 - "
        self.artist = ""
        self.search = " ".join(rel.parts).lower()
        try:
            from mutagen import File
            tags = File(path, easy=True) or {}
            self.title = (tags.get("title") or [self.title])[0]
            self.artist = (tags.get("artist") or [""])[0]
            self.search += " " + " ".join(v for k in ("title", "artist", "album", "genre") for v in tags.get(k, []))
            self.search = self.search.lower()
        except Exception:  # no mutagen or unreadable tags: names only
            pass
        if not self.artist and len(rel.parts) >= 2:
            self.artist = rel.parts[-2]  # parent folder, e.g. "Taylor Swift"

    def spoken(self) -> str:
        return f"{self.title} by {self.artist}" if self.artist else self.title


class StreamTrack:
    """A YouTube Music song; `path` is its URL, which mpv plays through yt-dlp."""

    def __init__(self, video_id: str, title: str, artist: str):
        self.path = f"https://music.youtube.com/watch?v={video_id}"
        self.title, self.artist = title, artist

    def spoken(self) -> str:
        return f"{self.title} by {self.artist}" if self.artist else self.title


def music_source() -> str:
    return "local" if os.getenv("MUSIC_SOURCE", "youtube").strip().lower() == "local" else "youtube"


def search_youtube(query: str, limit: int = 20) -> list[StreamTrack]:
    """Songs matching the query; a vague request ("play some music") gets current hits.

    Raises on no internet or missing ytmusicapi, so the caller can fall back to local files.
    """
    from ytmusicapi import YTMusic
    words = [w for w in re.findall(r"[\w']+", query.lower()) if w not in FILLER]
    q = query.strip() if words else os.getenv("MUSIC_DEFAULT_QUERY", "top hits")  # YouTube handles "the", "by"
    tracks = []
    for r in YTMusic().search(q, filter="songs", limit=limit):
        if r.get("videoId"):
            artist = ", ".join(a["name"] for a in r.get("artists") or [])
            tracks.append(StreamTrack(r["videoId"], r.get("title", "a song"), artist))
    return tracks


def scan_library() -> list[Track]:
    if not MUSIC_DIR.is_dir():
        return []
    return [Track(p) for p in sorted(MUSIC_DIR.rglob("*")) if p.suffix.lower() in AUDIO_EXT]


def find_tracks(library: list[Track], query: str) -> list[Track]:
    words = [w for w in re.findall(r"[a-z0-9']+", query.lower()) if w not in FILLER]
    if not words:
        return list(library)
    exact = [t for t in library if all(w in t.search for w in words)]
    if exact:
        return exact
    best = max((sum(w in t.search for w in words) for t in library), default=0)
    if best * 2 < len(words) or best == 0:  # need at least half the words to match
        return []
    return [t for t in library if sum(w in t.search for w in words) == best]


class MusicPlayer:
    def __init__(self):
        self.lock = threading.RLock()
        self.queue: list[Track | StreamTrack] = []
        self.index = 0
        self.proc: subprocess.Popen | None = None
        self.paused = False
        self.generation = 0  # bumps on every track change so old watchers exit quietly
        self.volume = 100     # mpv's own volume: lowered while someone talks; the speaker volume is untouched
        self.ipc = str(Path(tempfile.gettempdir()) / f"heydelta_mpv_{os.getpid()}.sock")

    def playing(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def current(self) -> Track | StreamTrack | None:
        return self.queue[self.index] if self.playing() and self.queue else None

    def play(self, tracks: list, shuffle: bool):
        with self.lock:
            self.queue = random.sample(tracks, len(tracks)) if shuffle else list(tracks)
            self._start(0)

    def _start(self, index: int):
        self._kill()
        self.index, self.paused = index, False
        self.generation += 1
        command = player_command(self.queue[index].path)
        if command[0] == "mpv":
            command[1:1] = [f"--input-ipc-server={self.ipc}", f"--volume={self.volume}"]
        self.proc = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        threading.Thread(target=self._watch, args=(self.proc, self.generation), daemon=True).start()

    def _watch(self, proc: subprocess.Popen, generation: int):
        proc.wait()
        with self.lock:  # track ended by itself: go on to the next one
            if generation == self.generation and self.index + 1 < len(self.queue):
                self._start(self.index + 1)

    def _kill(self):
        if self.playing():
            self.generation += 1
            if self.paused:
                self.proc.send_signal(signal.SIGCONT)
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def set_volume(self, volume: int) -> bool:
        """Music only (mpv; ffplay can't change it while playing). Also applies to the next tracks."""
        with self.lock:
            self.volume = volume
            if not self.playing():
                return False
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(0.2)
                    s.connect(self.ipc)
                    s.sendall(json.dumps({"command": ["set_property", "volume", volume]}).encode() + b"\n")
                return True
            except OSError:
                return False

    def pause(self) -> bool:
        with self.lock:
            if not self.playing() or self.paused:
                return False
            self.proc.send_signal(signal.SIGSTOP)
            self.paused = True
            return True

    def resume(self) -> bool:
        with self.lock:
            if not self.playing() or not self.paused:
                return False
            self.proc.send_signal(signal.SIGCONT)
            self.paused = False
            return True

    def skip(self, step: int) -> Track | StreamTrack | None:
        with self.lock:
            if not self.queue:
                return None
            index = self.index + step
            if not 0 <= index < len(self.queue):
                return None
            self._start(index)
            return self.queue[index]

    def stop(self) -> bool:
        with self.lock:
            was = self.playing()
            self._kill()
            self.queue = []
            return was


def ring_sound() -> Path:
    """A 2 s two-tone beep pattern (WAV, made once), looped while an alarm rings."""
    path = DATA_DIR / "alarm_ring.wav"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        rate, frames = 22050, bytearray()
        for i in range(2 * rate):
            t = i / rate
            on = (t % 0.5) < 0.25 and t < 1.5  # three beeps, then a pause
            tone = 880 if (t % 0.5) < 0.125 else 1175
            frames += struct.pack("<h", int(0.4 * 32767 * math.sin(2 * math.pi * tone * t)) if on else 0)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(frames))
    return path


class Ringer:
    """Loops the ring sound until stop() or `ring_secs`; pauses the music while ringing."""

    def __init__(self, music: MusicPlayer, ring_secs: float = 60):
        self.music, self.ring_secs = music, ring_secs
        self.lock = threading.Lock()
        self.label = ""
        self.stop_event: threading.Event | None = None
        self.paused_music = False

    def ringing(self) -> bool:
        return self.stop_event is not None and not self.stop_event.is_set()

    def start(self, label: str):
        with self.lock:
            if self.ringing():
                return
            self.label = label
            self.paused_music = self.music.pause()
            self.stop_event = threading.Event()
            threading.Thread(target=self._loop, args=(self.stop_event,), daemon=True).start()

    def _loop(self, stop: threading.Event):
        sound = ring_sound()
        deadline = threading.Timer(self.ring_secs, stop.set)
        deadline.daemon = True
        deadline.start()
        while not stop.is_set():
            proc = subprocess.Popen(player_command(sound), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            while proc.poll() is None:
                if stop.wait(0.1):
                    proc.terminate()
                    break
        deadline.cancel()
        with self.lock:
            if self.paused_music:
                self.music.resume()
                self.paused_music = False

    def stop(self) -> bool:
        with self.lock:
            if not self.ringing():
                return False
            self.stop_event.set()
            return True
