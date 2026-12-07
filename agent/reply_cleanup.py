"""Reply cleanup (Basics 6 of docs/ME3 Design - FINALv4.md), for P1 replies, P4 questions and P5
acknowledgments. The rules are reply_guard.py's (the old agent's), as plain functions:
    a plain characters only     b missing space after . ! ?     c closing filler trimmed
    d junk / leaked reasoning   e more than 60 words (100 after a document tool /
                                  web_search, FINALv11)
    (d, e: the caller asks once more with retry_note(); still too long: fit(); still junk / reasoning / empty: "Done.")
    f a "ready" claim while a build runs is dropped             g a Qwen think block is removed
    h an exact repeat is said once
"""

import re
import unicodedata

MAX_WORDS = 60
MAX_WORDS_ANALYSIS = 100   # FINALv10 Basics 6: the reply after a document tool or web_search
FALLBACK = "Done."

_JUNK = re.compile(r"(…|\.{3})\s*(…|\.{3})")
_REASONING_START = re.compile(
    r"(^|[.!?…]\s*)(the user|user (wants|said|asks|is asking)|we need to|we should|we must|we already|"
    r"according to|need to (correct|respond|call)|should (just )?(say|respond))\b", re.I)
_REASONING_ANY = re.compile(r"\b(developer instructions?|system prompt|the guidelines|the instructions|"
                            r"the assistant)\b", re.I)
_MISSING_SPACE = re.compile(r"(?<=[a-z0-9)\]][.!?])(?=[A-Z])")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_CLOSING_OFFER = re.compile(
    r"\banything else\b"
    r"|\blet me know\b.*\b(anything|else|help|need)\b"
    r"|\b(glad|happy|hope)\b.*\bhelp(s|ed|ful)?\b"
    r"|\bfeel free to\b"
    r"|\bhow else can i\b"
    r"|^(we'?re done|all set|all done|enjoy( the music| your music)?|have a (great|good|nice) (day|night|one))"
    r"\s*[.!]?$", re.I)
_READY_CLAIM = re.compile(r"\b(is|are|it's|now)\s+(now\s+)?(ready|done|finished|complete|built)\b"
                          r"|\bopen\b.*\.html\b"
                          r"|\b(i've|i have|has been|have been)\s+(built|finished|completed)\b", re.I)
_NOT_YET = re.compile(r"\b(not|isn't|aren't|won't|until|when|once|after|almost|nearly)\b", re.I)
NOT_READY_REPLY = "It has started, and it will take a few minutes."

ALLOWED_PUNCT = set(" .,?!'\"-:;%()$&/+@")
PLAIN = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'", "`": "'", "´": "'",
    "“": '"', "”": '"', "„": '"', "″": '"', "«": '"', "»": '"',
    "‐": "-", "‑": "-", "‒": "-", "−": "-",
    "…": "...", "×": " x ", "•": ",", "·": ",", "_": " ",
    "\n": " ", "\t": " ", "\r": " ",
}
_DASH = re.compile(r"\s*[–—―]\s*")
_SPACES = re.compile(r"[  -   　]")
_INVISIBLE = re.compile(r"[​-‍⁠﻿]")
_DEGREES = re.compile(r"\s*°\s*([CF](?![a-z]))?")
_PESOS = re.compile(r"₱\s*(\d+(?:[,.]\d+)*)")


def _allowed(c: str) -> bool:
    return c in ALLOWED_PUNCT or unicodedata.category(c)[0] in "LMN" and c != "_"


def plain_text(text: str) -> str:
    """a: only allowed characters (backticks become plain quotes first, then quotes around nothing go)."""
    out = _INVISIBLE.sub("", _SPACES.sub(" ", text))
    out = _DEGREES.sub(lambda m: " degrees" + {"C": " Celsius", "F": " Fahrenheit"}.get(m.group(1) or "", ""), out)
    out = _PESOS.sub(r"\1 pesos", out)
    out = _DASH.sub(lambda m: ", " if m.group(0) != m.group(0).strip() else "-", out)
    out = out.replace("`", "")
    out = "".join(PLAIN.get(c, c) for c in out)
    out = "".join(c for c in out if _allowed(c))
    return re.sub(r" {2,}", " ", re.sub(r" +([.,?!;:])", r"\1", out)).strip()


def without_think(text: str) -> str:
    """g: the part after a Qwen think block."""
    if "</think>" in text:
        return text.rsplit("</think>", 1)[1].strip()
    return re.sub(r"^\s*<think>.*", "", text, flags=re.S).strip()


def once(text: str) -> str:
    """h: the same text twice in a row -> once."""
    t = text.strip()
    half = len(t) // 2
    for k in range(max(1, half - 2), half + 3):
        a, b = t[:k].strip(), t[k:].strip()
        if a and a == b:
            return a
    return t


def trim_closing(text: str) -> str:
    """c: closing filler at the end (never the only sentence)."""
    sentences = _SENTENCE_END.split(text.strip())
    while len(sentences) > 1 and _CLOSING_OFFER.search(sentences[-1].strip()):
        sentences.pop()
    return " ".join(sentences)


def drop_ready_claims(text: str) -> str:
    """f: sentences saying the running build is ready."""
    sentences = _SENTENCE_END.split(text.strip())
    false = [s for s in sentences if not s.endswith("?") and _READY_CLAIM.search(s) and not _NOT_YET.search(s)]
    if not false:
        return text
    return " ".join(s for s in sentences if s not in false) or NOT_READY_REPLY


def problem(text: str, max_words: int = MAX_WORDS) -> str | None:
    """d, e: why the output must be asked for again, or None."""
    if _JUNK.search(text):
        return "junk characters"
    if m := _REASONING_START.search(text) or _REASONING_ANY.search(text):
        return f"reasoning text ({m.group(0).strip(' .!?…')!r})"
    if len(text.split()) > max_words:
        return f"longer than {max_words} words"
    return None


def retry_note(why: str, text: str, max_words: int = MAX_WORDS) -> str:
    """FINALv11 Basics 6 (A): what the second call is told was wrong with the first output."""
    if why.startswith("longer than"):
        return (f"Your reply was {len(text.split())} words; the limit is {max_words}. "
                f"Give the same answer in {max_words} words or fewer.")
    if why.startswith("reasoning"):
        return "Your reply contained your reasoning; give only what is spoken to the user."
    return "Your reply had characters that can't be spoken; give only plain spoken text."


def too_long_only(text: str, max_words: int = MAX_WORDS) -> bool:
    """The only problem is the length (no junk, no reasoning)."""
    return (p := problem(text, max_words)) is not None and p.startswith("longer than")


def fit(text: str, max_words: int = MAX_WORDS) -> str:
    """FINALv11 Basics 6 (B): the whole sentences that fit within the limit, from the start; if the first
    sentence alone is over the limit, its first words up to the limit."""
    out, n = [], 0
    for s in re.split(r"(?<=[.!?])\s+", text.strip()):
        w = len(s.split())
        if n + w > max_words:
            break
        out.append(s)
        n += w
    if out:
        return " ".join(out)
    return " ".join(text.split()[:max_words]).rstrip(",;:") + "."


def clean(text: str, building: bool = False) -> str:
    """a, b, c, f, g, h in order; d and e are checked by the caller with problem()."""
    out = once(without_think(text))
    out = plain_text(out)
    out = _MISSING_SPACE.sub(" ", out)
    out = trim_closing(out)
    if building:
        out = drop_ready_claims(out)
    return once(out)
