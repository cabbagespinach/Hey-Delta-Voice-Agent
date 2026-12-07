"""Tool-narrowing router (PLAN step 16a).

Embeds each tool's description and example phrasings once at startup. Per user turn it embeds
the transcript (and, for follow-ups, the previous turn + transcript), scores every tool by its
best-matching text, and returns the top-k tools to send to the LLM. If even the best score is
below the threshold, the request is unclear, so it falls back to sending all tools.
The LLM still decides whether and which tool to call.

with_state_tools() adds the tools the device's current state calls for (media_control while
music plays, stop_alarm while an alarm rings, restart_task / cancel_task while there is a build), whatever the scores say: a plain "stop" after an
email question otherwise got only email tools, and the music kept playing.
"""

import time
from dataclasses import dataclass

import numpy as np

from embedder import Embedder


# (words in the device_state line, tool that must be on offer then)
# device_state says "music playing: <song>" / "music paused: <song>", or "no music playing".
# A qwen code build in the device state: restart_task (any build) and cancel_task (a running one), so a
# short answer ("yes", "the clothing one") to the LLM's restart / which-build question still gets them.
STATE_TOOLS = [("an alarm is ringing", "stop_alarm"), ("music playing:", "media_control"),
               ("music paused:", "media_control"), ("qwen code task #", "restart_task"),
               (" building (", "cancel_task")]


def with_state_tools(tools: list[str], state: str) -> tuple[list[str], list[str]]:
    """(tools + the ones the device state needs, the added ones)."""
    added = [t for key, t in STATE_TOOLS if key in state and t not in tools]
    added = list(dict.fromkeys(added))
    return tools + added, added


@dataclass
class Route:
    tools: list[str]            # tool names to give the LLM, best first
    scores: dict[str, float]    # best score per tool (all tools)
    fallback: bool              # True = best score below threshold, all tools sent
    ms: float                   # routing time


class ToolRouter:
    def __init__(self, embedder: Embedder, catalog: dict[str, dict], top_k: int = 4, threshold: float = 0.35):
        self.embedder = embedder
        self.top_k = top_k
        self.threshold = threshold
        self.names = list(catalog)
        texts, owners = [], []
        for i, (name, spec) in enumerate(catalog.items()):
            for text in [spec["description"], *spec.get("examples", [])]:
                texts.append(text)
                owners.append(i)
        self.matrix = embedder.embed(texts)       # (n_texts, dim)
        self.owners = np.array(owners)

    def tool_scores(self, vec: np.ndarray) -> np.ndarray:
        """Best cosine similarity per tool."""
        sims = self.matrix @ vec
        best = np.full(len(self.names), -1.0, dtype=np.float32)
        np.maximum.at(best, self.owners, sims)
        return best

    def route(self, text: str, previous: str | None = None, vec: np.ndarray | None = None) -> Route:
        t0 = time.perf_counter()
        if vec is None:
            vec = self.embedder.embed_one(text)
        scores = self.tool_scores(vec)
        if previous:
            # Follow-ups like "and tomorrow?" only make sense with the previous turn.
            scores = np.maximum(scores, self.tool_scores(self.embedder.embed_one(f"{previous} {text}")))
        order = np.argsort(-scores)
        fallback = bool(scores[order[0]] < self.threshold)
        tools = self.names if fallback else [self.names[i] for i in order[:self.top_k]]
        return Route(tools=tools, scores={self.names[i]: float(scores[i]) for i in order},
                     fallback=fallback, ms=(time.perf_counter() - t0) * 1000)
