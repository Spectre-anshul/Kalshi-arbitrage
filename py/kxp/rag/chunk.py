"""Split a document into overlapping chunks.

Why chunk? Embeddings of a whole 20-page document blur everything together,
and an LLM's context window is limited. ~800 characters is about one rule or
one paragraph: specific enough to retrieve, big enough to make sense alone.

Why overlap? A sentence cut in half at a boundary still appears whole in the
neighbouring chunk.
"""
from __future__ import annotations

import re


def chunk_text(text: str, target: int = 800, overlap: int = 150) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    # Break oversized paragraphs at sentence ends.
    pieces: list[str] = []
    for p in paras:
        if len(p) <= target:
            pieces.append(p)
            continue
        sent = re.split(r"(?<=[.!?])\s+", p)
        cur = ""
        for s in sent:
            if cur and len(cur) + len(s) + 1 > target:
                pieces.append(cur)
                cur = s
            else:
                cur = f"{cur} {s}".strip()
        if cur:
            pieces.append(cur)
    # Pack pieces into chunks, carrying `overlap` characters forward.
    chunks: list[str] = []
    cur = ""
    for p in pieces:
        if cur and len(cur) + len(p) + 2 > target:
            chunks.append(cur)
            tail = cur[-overlap:]
            tail = tail[tail.find(" ") + 1:] if " " in tail else tail
            cur = f"{tail}\n\n{p}"
        else:
            cur = f"{cur}\n\n{p}".strip()
    if cur:
        chunks.append(cur)
    return chunks
