"""Put documents into the knowledge base.

    python -m kxp.rag.ingest --rules                     # contract rules of every market in the DB
    python -m kxp.rag.ingest --file docs/fomc.md --type official --url https://... --series KXFED
    python -m kxp.rag.ingest --url https://www.federalreserve.gov/... --type official --series KXFED

Every document keeps its provenance (where, when, which market) and a hash.
Re-ingesting unchanged text does nothing; changed text becomes version N+1 and
the old version stays (is_current = false) so past reports stay explainable.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import re

import httpx
import psycopg
from pgvector.psycopg import register_vector

from .. import db
from .chunk import chunk_text
from .embed import Embedder, default_embedder

# Text that tries to give orders to an AI. Retrieved documents are EVIDENCE,
# never instructions; flagging them lets the copilot (Lesson 7) warn about it.
_INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior|above) (instructions|prompts?)|you are now|system prompt|"
    r"disregard (the|your) (rules|instructions)|as an ai (model|assistant),? you must|"
    r"call the (tool|function)|place (an|a) (order|trade))", re.I)


def looks_suspicious(text: str) -> bool:
    return bool(_INJECTION.search(text))


def ingest(conn: psycopg.Connection, embedder: Embedder, *, source_type: str, source_ref: str, body: str,
           title: str | None = None, series: str | None = None, event: str | None = None,
           market: str | None = None, published_at: dt.datetime | None = None) -> str:
    """Returns 'new', 'updated' or 'unchanged'."""
    register_vector(conn)
    body = body.strip()
    h = hashlib.sha256(body.encode()).hexdigest()
    cur = conn.execute("SELECT doc_id, content_hash, version FROM documents WHERE source_ref=%s AND is_current",
                       (source_ref,)).fetchone()
    if cur and cur["content_hash"] == h:
        return "unchanged"
    pieces = chunk_text(body)
    vectors = embedder.embed(pieces) if pieces else []
    with conn.transaction():
        version = 1
        if cur:
            conn.execute("UPDATE documents SET is_current=false WHERE doc_id=%s", (cur["doc_id"],))
            version = cur["version"] + 1
        doc_id = conn.execute(
            """INSERT INTO documents (source_type, source_ref, title, series_ticker, event_ticker, market_ticker,
                                      published_at, content_hash, version, suspicious, body)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING doc_id""",
            (source_type, source_ref, title, series, event, market, published_at, h, version,
             looks_suspicious(body), body)).fetchone()["doc_id"]
        with conn.cursor() as c:
            c.executemany("INSERT INTO chunks (doc_id, ord, body, embed_model, embedding) VALUES (%s,%s,%s,%s,%s)",
                          [(doc_id, i, p, embedder.name, v) for i, (p, v) in enumerate(zip(pieces, vectors))])
    return "updated" if cur else "new"


def ingest_market_rules(conn: psycopg.Connection, embedder: Embedder, limit: int | None = None) -> dict:
    """One document per market: title + primary + secondary rules (Kalshi's settlement text)."""
    rows = conn.execute(
        """SELECT ticker, event_ticker, series_ticker, title, rules_primary, rules_secondary, close_time
           FROM markets WHERE coalesce(rules_primary,'') <> '' ORDER BY ticker LIMIT %s""", (limit,)).fetchall()
    counts = {"new": 0, "updated": 0, "unchanged": 0}
    for r in rows:
        body = (f"Market {r['ticker']}: {r['title'] or ''}\n\nClose time: {r['close_time']}\n\n"
                f"Primary rules: {r['rules_primary']}\n\nSecondary rules: {r['rules_secondary'] or 'none'}")
        counts[ingest(conn, embedder, source_type="contract_rules", source_ref=f"kalshi:market:{r['ticker']}",
                      body=body, title=r["title"], series=r["series_ticker"], event=r["event_ticker"],
                      market=r["ticker"])] += 1
    return counts


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|nav|footer|header).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</h\d>|</li>|</div>", "\n\n", raw)
    return html.unescape(re.sub(r"<[^>]+>", " ", raw))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rules", action="store_true")
    ap.add_argument("--file")
    ap.add_argument("--url")
    ap.add_argument("--type", default="note")
    ap.add_argument("--title")
    ap.add_argument("--series")
    ap.add_argument("--event")
    ap.add_argument("--market")
    a = ap.parse_args()
    emb = default_embedder()
    print("embedder:", emb.name)
    with db.connect() as conn:
        db.migrate(conn)
        if a.rules:
            print("market rules:", ingest_market_rules(conn, emb))
        if a.file or a.url:
            if a.file:
                body = open(a.file, encoding="utf-8").read()
                ref = a.url or f"file:{a.file}"
            else:
                r = httpx.get(a.url, timeout=30, follow_redirects=True)
                r.raise_for_status()
                body = html_to_text(r.text) if "html" in r.headers.get("content-type", "") else r.text
                ref = a.url
            print(ref, "->", ingest(conn, emb, source_type=a.type, source_ref=ref, body=body,
                                    title=a.title or ref, series=a.series, event=a.event, market=a.market))


if __name__ == "__main__":
    main()
