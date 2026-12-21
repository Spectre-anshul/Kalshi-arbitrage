"""Collect settled markets + daily/hourly candles for one series into Postgres.

    python -m kxp.collect --series KXHIGHNY --period 60 --max-markets 300

Why settled markets? Lesson 5 trains a model on "what did the price look like
before settlement, and what actually happened". You need the answer (result)
to learn from it.

Every write is an UPSERT (INSERT ... ON CONFLICT DO UPDATE), so running the
collector twice is safe: it refreshes rows instead of duplicating them.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from decimal import Decimal
from typing import Iterable

import psycopg
from psycopg.types.json import Jsonb

from . import db
from .rest import KalshiREST


def _ts(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def _dec(x) -> Decimal | None:
    return None if x in (None, "") else Decimal(str(x))


def upsert_series(conn: psycopg.Connection, s: dict) -> None:
    mult = s.get("fee_multiplier")
    conn.execute(
        """INSERT INTO series (series_ticker, title, category, taker_mult_milli)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (series_ticker) DO UPDATE
             SET title = EXCLUDED.title, category = EXCLUDED.category,
                 taker_mult_milli = EXCLUDED.taker_mult_milli, updated_at = now()""",
        (s["ticker"], s.get("title"), s.get("category"), round(float(mult) * 1000) if mult is not None else 1000),
    )


def upsert_event(conn: psycopg.Connection, e: dict) -> None:
    """Events say whether their markets are mutually exclusive (exactly one bracket wins).
    The model uses that to make bracket probabilities add up to 1."""
    conn.execute(
        """INSERT INTO events (event_ticker, series_ticker, title, mutually_exclusive)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (event_ticker) DO UPDATE
             SET title = EXCLUDED.title, mutually_exclusive = EXCLUDED.mutually_exclusive, updated_at = now()""",
        (e["event_ticker"], e.get("series_ticker"), e.get("title"), e.get("mutually_exclusive")),
    )


def collect_events(conn: psycopg.Connection, api: KalshiREST, event_tickers: Iterable[str], log=print) -> int:
    """Fetch each event once. Skips events already stored and events the API won't return."""
    have = {r["event_ticker"] for r in conn.execute("SELECT event_ticker FROM events WHERE mutually_exclusive IS NOT NULL")}
    n = 0
    for t in sorted(set(event_tickers) - have - {None}):
        try:
            ev = api.event(t)["event"]
        except Exception as e:  # noqa: BLE001  (old events can 404; they just stay "unknown")
            log(f"  (event {t} unavailable: {e})")
            continue
        upsert_event(conn, ev)
        n += 1
    conn.commit()
    return n


def upsert_market(conn: psycopg.Connection, m: dict, series_ticker: str | None = None) -> None:
    conn.execute(
        """INSERT INTO markets (ticker, event_ticker, series_ticker, title, status, result,
                                open_time, close_time, settlement_ts, rules_primary, rules_secondary, raw)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (ticker) DO UPDATE SET
             status = EXCLUDED.status, result = EXCLUDED.result, close_time = EXCLUDED.close_time,
             settlement_ts = EXCLUDED.settlement_ts, rules_primary = EXCLUDED.rules_primary,
             rules_secondary = EXCLUDED.rules_secondary, raw = EXCLUDED.raw, updated_at = now()""",
        (m["ticker"], m.get("event_ticker"), series_ticker, m.get("title"), m.get("status"), m.get("result", ""),
         _ts(m.get("open_time")), _ts(m.get("close_time")), _ts(m.get("settlement_ts")),
         m.get("rules_primary"), m.get("rules_secondary"), Jsonb(m)),
    )


def upsert_candles(conn: psycopg.Connection, ticker: str, period_min: int, candles: Iterable[dict]) -> int:
    rows = []
    for c in candles:
        rows.append((
            ticker, period_min, dt.datetime.fromtimestamp(c["end_period_ts"], dt.timezone.utc),
            _dec((c.get("yes_bid") or {}).get("close_dollars")),
            _dec((c.get("yes_ask") or {}).get("close_dollars")),
            _dec((c.get("price") or {}).get("close_dollars")),
            _dec(c.get("volume_fp")), _dec(c.get("open_interest_fp")),
        ))
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO candles (ticker, period_min, end_ts, yes_bid_close, yes_ask_close,
                                    price_close, volume, open_interest)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (ticker, period_min, end_ts) DO UPDATE SET
                 yes_bid_close = EXCLUDED.yes_bid_close, yes_ask_close = EXCLUDED.yes_ask_close,
                 price_close = EXCLUDED.price_close, volume = EXCLUDED.volume,
                 open_interest = EXCLUDED.open_interest""",
            rows,
        )
    return len(rows)


def collect_series(conn: psycopg.Connection, api: KalshiREST, series_ticker: str,
                   period_min: int = 1440, max_markets: int = 200, log=print) -> dict:
    upsert_series(conn, api.series(series_ticker))
    seen: dict[str, dict] = {}
    for m in api.markets(series_ticker=series_ticker, status="settled"):
        seen[m["ticker"]] = m
    try:
        for m in api.historical_markets(series_ticker=series_ticker):
            seen.setdefault(m["ticker"], m)
    except Exception as e:  # older accounts/environments may not have /historical
        log(f"  (historical markets unavailable: {e})")

    settled = [m for m in seen.values() if m.get("result") in ("yes", "no")]
    settled.sort(key=lambda m: m.get("close_time") or "", reverse=True)  # newest first
    settled = settled[:max_markets]
    collect_events(conn, api, [m.get("event_ticker") for m in settled], log)

    n_candles = 0
    for i, m in enumerate(settled, 1):
        upsert_market(conn, m, series_ticker)
        start, end = _ts(m.get("open_time")), _ts(m.get("close_time"))
        if start and end:
            # Kalshi caps one request at 5000 periods: clip the start if needed.
            start = max(start, end - dt.timedelta(minutes=period_min * 4999))
            cs = api.candlesticks(series_ticker, m["ticker"], int(start.timestamp()), int(end.timestamp()), period_min)
            n_candles += upsert_candles(conn, m["ticker"], period_min, cs)
        conn.commit()  # commit per market: a crash halfway keeps what we have
        if i % 25 == 0:
            log(f"  {i}/{len(settled)} markets")
    return {"markets": len(settled), "candles": n_candles}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--series", required=True, nargs="+")
    ap.add_argument("--period", type=int, default=1440, choices=[1, 60, 1440])
    ap.add_argument("--max-markets", type=int, default=200)
    a = ap.parse_args()
    api = KalshiREST()
    with db.connect() as conn:
        db.migrate(conn)
        for s in a.series:
            print(f"{s}: collecting")
            print(f"{s}: {json.dumps(collect_series(conn, api, s, a.period, a.max_markets))}")


if __name__ == "__main__":
    main()
