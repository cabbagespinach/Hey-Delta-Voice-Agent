"""Shared local sentence-embedding model for the tool router (16a) and command classifier (16b).

Runs on ONNX Runtime via fastembed; the model is downloaded once into /home/heydelta/ME3/models on
the Pi (else the project's models/) (~90 MB for
all-MiniLM-L6-v2). One instance is shared by the router and the classifier, so each
transcript is embedded once.
"""

import time
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
_PI_MODELS = Path("/home/heydelta/ME3/models")  # the Pi: shared by every kit, so it's downloaded once
MODELS_DIR = _PI_MODELS if _PI_MODELS.is_dir() else Path(__file__).resolve().parents[1] / "models"


class Embedder:
    def __init__(self, model: str = DEFAULT_MODEL, threads: int | None = None):
        t0 = time.perf_counter()
        self.name = model
        self.model = TextEmbedding(model, cache_dir=str(MODELS_DIR), threads=threads)
        self.load_secs = time.perf_counter() - t0

    def embed(self, texts: list[str]) -> np.ndarray:
        """Unit-length embeddings, one row per text (so dot product = cosine similarity)."""
        # 16 at a time: fastembed's default (256) took ~1.3 GB on a 382-chunk PDF and the Pi killed the loader
        vecs = np.array(list(self.model.embed(texts, batch_size=16)), dtype=np.float32)
        return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)

    def embed_one(self, text: str) -> np.ndarray:
        return self.embed([text])[0]
