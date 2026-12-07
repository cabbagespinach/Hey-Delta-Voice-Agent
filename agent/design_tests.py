"""The Test Cases of docs/ME3 Design - FINALv14.md (ITEM 1-9), text level: the user's speech arrives as
transcribed words then the full input (like the ASR), replies are "spoken" at --words-per-sec.

    python agent/design_tests.py [--only 1,3] [--llm openrouter|groq]

Saved to results/design_tests_<date>_<time>.txt. Needs Qwen Code (qwen, or QWEN_CODE_BIN) for ITEM 1, 2 and 6.
ITEM 8 and 9 use the prepared ME4 data (data/me4, FINALv17); ITEM 6 and 7 were removed (no other folders).
Keys from /home/heydelta/ME3/.env on the Pi (else the project .env).
"""

import argparse
import asyncio
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
USER_WPS = 3.0


class Tee:
    def __init__(self, path: Path):
        self.file, self.term = open(path, "w", encoding="utf-8"), sys.stdout

    def write(self, s):
        self.term.write(s)
        self.file.write(s)

    def flush(self):
        self.term.flush()
        self.file.flush()


async def until(cond, timeout=180.0, step=0.05):
    end = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > end:
            raise TimeoutError("condition not reached")
        await asyncio.sleep(step)


async def say(agent, text: str, wps: float = USER_WPS):
    for _ in text.split():
        agent.on_words()
        await asyncio.sleep(1 / wps)
    agent.on_input(text)
    await asyncio.sleep(0.05)


def speaking_for(agent, secs: float, item_has: str | None = None):
    """True once a script item has been spoken for `secs`."""
    state = {"since": None, "item": None}

    def cond():
        it = agent.speaking_item if agent.speech == "script" else None
        if it is None or (item_has and item_has.lower() not in it.request.text.lower()):
            state["since"] = None
            return False
        if state["item"] is not it or state["since"] is None:
            state["item"], state["since"] = it, time.monotonic()
        return time.monotonic() - state["since"] >= secs
    return cond


async def item1(agent):
    await say(agent, "Write me a website for my business")
    for line in ["I want the color palette to be black, white, and lilac", "My business is a clothing brand",
                 "Also, make the website targetted towards young professionals"]:
        await until(lambda: agent.phase == "analyzing")
        await say(agent, line, wps=50)       # quick: received before the LLM outputs a tool call
    await until(lambda: agent.jobs and agent.jobs[-1].result.status != "running", timeout=agent.args.task_minutes * 60 + 120)
    await agent.idle()


async def item2(agent):
    spoken = []
    agent.on_speech = lambda who, text, done: spoken.append((who, done))
    await say(agent, "Write me a website for my cat cafe")
    for answer in ["It's in Cebu.", "Use yellow and lilac for the color palette."]:
        n = sum(w == "question" for w, _ in spoken)
        await until(lambda: sum(w == "question" for w, _ in spoken) > n)
        await asyncio.sleep(0.5)
        await say(agent, answer)
    await until(lambda: any(w == "ack" for w, _ in spoken))
    for q in ["Explain to me how Evolution works", "How's my website?",
              "Explain to me how Stardew Valley gameplay works",
              "Explain to me how Fields of Mistria is different from Stardew Valley",
              "Explain to me how the Big Bang Theory works", "Explain to me the plot to the CBS series called Ghosts"]:
        n = len(spoken)
        await asyncio.sleep(0.3)
        await say(agent, q)
        await until(lambda: any(w.startswith("#") and d for w, d in spoken[n:]), timeout=120)
    await until(lambda: agent.jobs and agent.jobs[-1].result.status != "running", timeout=agent.args.task_minutes * 60 + 120)
    await agent.idle()


async def barge_three(agent):
    await say(agent, "What is the difference between Data Science and AI?")
    await until(speaking_for(agent, 2.0, "data science"))
    await say(agent, "What are the things I should bring when hiking?")
    await until(speaking_for(agent, 2.0, "hiking"))
    await say(agent, "Set a timer for 1 minute")


async def item3(agent):
    await barge_three(agent)
    await agent.idle()


async def item4(agent):
    spoken = []
    agent.on_speech = lambda who, text, done: spoken.append(who)
    await barge_three(agent)
    await until(lambda: not any("hiking" in r.text.lower() for r in agent.requests), timeout=180)
    await until(speaking_for(agent, 5.0, "data science"))
    await say(agent, "Explain to me how Evolution works")
    await until(lambda: "alert" in spoken, timeout=120)
    await agent.idle()


async def item5(agent):
    await say(agent, "Explain to me how Evolution works")
    await until(speaking_for(agent, 2.0, "evolution"))
    await say(agent, "Did you feed the dog already?")
    await until(lambda: agent.fg is None and agent.phase is None)
    await until(speaking_for(agent, 1.0, "evolution"))
    await say(agent, "What are the things I should bring when hiking?")
    await until(speaking_for(agent, 2.0, "hiking"))
    await say(agent, "Quiet")
    await agent.idle()


async def ask(agent, spoken, text: str, timeout: float = 120):
    """Say it, then wait until a reply has been spoken to the end."""
    n = len(spoken)
    await asyncio.sleep(0.3)
    await say(agent, text)
    await until(lambda: any(w.startswith("#") and d for w, d in spoken[n:]), timeout=timeout)


async def item8(agent, question="Who manages the 7-Eleven store in the inventory workbook?", name="ITEM 8"):
    """FINALv12 ITEM 8: contradicting documents (the workbook says Maria Santos, the directory Glenn Borja)."""
    import me4_data
    spoken = []
    agent.on_speech = lambda who, text, done: spoken.append((who, text, done))
    if not me4_data.ready():                                         # FINALv17 K1: shipped in the kit
        print(f"  SKIPPED: no prepared ME4 data at {me4_data.DB}", flush=True)
        return
    n = len(spoken)
    await asyncio.sleep(0.3)
    await say(agent, question)
    await until(lambda: any(w.startswith("#") and d for w, _, d in spoken[n:]), timeout=180)
    await agent.idle()
    replies = " ".join(t for w, t, d in spoken[n:] if w.startswith("#"))
    print(f"[{name} check] Maria Santos: {'yes' if 'Maria Santos' in replies else 'no'}; Glenn Borja: "
          f"{'yes' if 'Borja' in replies else 'no'} (expected both, and that the files disagree)", flush=True)


async def item9(agent):
    """FINALv13 ITEM 9: the same contradiction, file not named (the code adds the workbook's Store Info)."""
    await item8(agent, "Who is the store manager of 7-Eleven San Juan Corner?", "ITEM 9")


ITEMS = {"1": ("Consecutive inputs", item1, 20), "2": ("Multi tasking", item2, 70),
         "3": ("2 barge-ins", item3, 0), "4": ("An alert comes in while device is talking", item4, 0),
         "5": ("Talking through chatter, then quiet", item5, 0),
         "8": ("Contradicting documents", item8, 0),
         "9": ("Contradicting documents, file not named", item9, 0)}


async def main(args):
    # The tests' own timers, alarms and preferences, so the device's are not touched.
    os.environ.setdefault("TOOLS_DATA_DIR", str(ROOT / "results" / "design_test_data"))
    Path(os.environ["TOOLS_DATA_DIR"]).mkdir(parents=True, exist_ok=True)
    from me3_agent import Agent
    path = ROOT / "results" / f"design_tests_{datetime.now():%Y-%m-%d_%H%M}.txt"
    path.parent.mkdir(exist_ok=True)
    tee = Tee(path)
    sys.stdout = tee
    try:
        for key in args.only.split(","):
            title, fn, qwen_secs = ITEMS[key]
            print(f"\n{'=' * 70}\nITEM {key}: {title}\n{'=' * 70}", flush=True)
            os.environ["FAKE_QWEN_SECS"] = str(qwen_secs)
            data = Path(os.environ["TOOLS_DATA_DIR"])
            for f in ("timers.json", "alarms.json", "reminders.json"):
                (data / f).unlink(missing_ok=True)
            agent = Agent(args, log=lambda m: print(m, flush=True))
            try:
                await agent.start()
                await fn(agent)
            except TimeoutError as e:
                print(f"  TIMEOUT: {e}", flush=True)
            except Exception:
                import traceback
                traceback.print_exc(file=sys.stdout)
            finally:
                await agent.close()
    finally:
        sys.stdout = tee.term
        tee.file.close()
        print(f"Saved to {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="1,2,3,4,5,8,9")
    ap.add_argument("--llm", default="openrouter", choices=["groq", "openrouter", "qwen"])
    ap.add_argument("--model", default="openai/gpt-oss-120b")
    ap.add_argument("--words-per-sec", type=float, default=2.5)
    ap.add_argument("--top-k", type=int, default=4)
    ap.add_argument("--threshold", type=float, default=0.35)
    ap.add_argument("--task-minutes", type=float, default=14.0)
    ap.add_argument("--no-sandbox", action="store_true")
    env = Path("/home/heydelta/ME3/.env")
    load_dotenv(env if env.exists() else ROOT / ".env")
    asyncio.run(main(ap.parse_args()))
    os._exit(0)
