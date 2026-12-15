"""Embedders turn text into a vector so that similar MEANING -> nearby vectors.

* OpenAIEmbedder : the real thing (text-embedding-3-small, 1536 numbers). Needs OPENAI_API_KEY.
* HashEmbedder   : no network, no key. Hashes words (and word pairs) into 1536
                   buckets. It only knows "same words", not "same meaning", but it
                   lets the whole pipeline and the tests run offline.

Never mix models in one search: vectors from different models are not comparable.
That's why every chunk stores `embed_model`.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Protocol

import numpy as np

DIM = 1536


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[np.ndarray]: ...


class HashEmbedder:
    name = "hash-1536"

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        out = []
        for t in texts:
            words = re.findall(r"[a-z0-9.]+", t.lower())
            v = np.zeros(DIM, dtype=np.float32)
            for tok in words + [a + "_" + b for a, b in zip(words, words[1:])]:
                h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "little")
                v[h % DIM] += 1.0 if (h >> 63) & 1 else -1.0
            n = np.linalg.norm(v)
            out.append(v / n if n else v)
        return out


class OpenAIEmbedder:
    def __init__(self, model: str = "text-embedding-3-small", client=None, batch: int = 100):
        from openai import OpenAI  # imported here so offline use doesn't need the package configured
        self.client = client or OpenAI()
        self.model, self.batch, self.name = model, batch, model

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        out: list[np.ndarray] = []
        for i in range(0, len(texts), self.batch):
            resp = self.client.embeddings.create(model=self.model, input=texts[i:i + self.batch], dimensions=DIM)
            out.extend(np.asarray(d.embedding, dtype=np.float32) for d in resp.data)
        return out


def default_embedder() -> Embedder:
    """OpenAI if a key is set, otherwise the offline hash embedder."""
    if os.environ.get("OPENAI_API_KEY") and os.environ.get("KX_EMBEDDER", "openai") == "openai":
        return OpenAIEmbedder()
    return HashEmbedder()
