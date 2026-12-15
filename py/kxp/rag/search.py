"""Hybrid search: keywords AND meaning, fused with Reciprocal Rank Fusion.

* Full-text (Postgres tsvector): great at exact things like tickers, "CPI",
  "4.25%", names. Bad at synonyms ("rate cut" vs "lower the target range").
* Vector (pgvector cosine): great at meaning and paraphrase. Bad at exact
  numbers and rare codes.

RRF: score = sum over the two lists of 1 / (60 + rank). Items near the top of
EITHER list rise; items in both rise most. No score scaling to tune.

    python -m kxp.rag.search "what happens if the data release is delayed" --series KXCPI
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass

import psycopg
from pgvector.psycopg import register_vector

from .. import db
from .embed import Embedder, default_embedder

RRF_K = 60


@dataclass
class Hit:
    chunk_id: int
    doc_id: int
    score: float
    text: str
    source_type: str
    source_ref: str
    title: str | None
    market_ticker: str | None
    published_at: object
    retrieved_at: object
    version: int
    suspicious: bool
    matched_by: str  # 'keyword', 'vector' or 'both'

    def citation(self) -> str:
        return f"[doc {self.doc_id} v{self.version}] {self.title or ''} ({self.source_ref}, retrieved {self.retrieved_at:%Y-%m-%d})"


_FILTERS = {"series": "d.series_ticker", "event": "d.event_ticker", "market": "d.market_ticker",
            "source_type": "d.source_type"}


def _where(filters: dict) -> tuple[str, list]:
    sql, args = ["d.is_current"], []
    for k, v in filters.items():
        if v is not None:
            sql.append(f"{_FILTERS[k]} = %s")
            args.append(v)
    return " AND ".join(sql), args


def search(conn: psycopg.Connection, query: str, k: int = 6, embedder: Embedder | None = None,
           pool: int = 30, **filters) -> list[Hit]:
    register_vector(conn)
    embedder = embedder or default_embedder()
    where, args = _where(filters)
    kw = conn.execute(
        f"""SELECT c.chunk_id FROM chunks c JOIN documents d USING (doc_id)
            WHERE {where} AND c.tsv @@ websearch_to_tsquery('english', %s)
            ORDER BY ts_rank_cd(c.tsv, websearch_to_tsquery('english', %s)) DESC LIMIT %s""",
        (*args, query, query, pool)).fetchall()
    qv = embedder.embed([query])[0]
    vec = conn.execute(
        f"""SELECT c.chunk_id FROM chunks c JOIN documents d USING (doc_id)
            WHERE {where} AND c.embed_model = %s
            ORDER BY c.embedding <=> %s LIMIT %s""",
        (*args, embedder.name, qv, pool)).fetchall()

    scores: dict[int, float] = {}
    via: dict[int, set] = {}
    for name, rows in (("keyword", kw), ("vector", vec)):
        for rank, r in enumerate(rows, 1):
            scores[r["chunk_id"]] = scores.get(r["chunk_id"], 0.0) + 1.0 / (RRF_K + rank)
            via.setdefault(r["chunk_id"], set()).add(name)
    top = sorted(scores, key=scores.get, reverse=True)[:k]
    if not top:
        return []
    rows = {r["chunk_id"]: r for r in conn.execute(
        """SELECT c.chunk_id, c.doc_id, c.body, d.source_type, d.source_ref, d.title, d.market_ticker,
                  d.published_at, d.retrieved_at, d.version, d.suspicious
           FROM chunks c JOIN documents d USING (doc_id) WHERE c.chunk_id = ANY(%s)""", (top,)).fetchall()}
    return [Hit(cid, rows[cid]["doc_id"], scores[cid], rows[cid]["body"], rows[cid]["source_type"],
                rows[cid]["source_ref"], rows[cid]["title"], rows[cid]["market_ticker"], rows[cid]["published_at"],
                rows[cid]["retrieved_at"], rows[cid]["version"], rows[cid]["suspicious"],
                "both" if len(via[cid]) == 2 else next(iter(via[cid]))) for cid in top]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("-k", type=int, default=5)
    for f in _FILTERS:
        ap.add_argument(f"--{f.replace('_', '-')}", dest=f)
    a = ap.parse_args()
    with db.connect() as conn:
        for h in search(conn, a.query, a.k, **{f: getattr(a, f) for f in _FILTERS}):
            flag = "  !! SUSPICIOUS SOURCE" if h.suspicious else ""
            print(f"\n{h.score:.4f} via {h.matched_by:7s} {h.citation()}{flag}\n  {h.text[:300]}")


if __name__ == "__main__":
    main()
