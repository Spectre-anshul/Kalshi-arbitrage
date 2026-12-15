"""Score OPEN markets with the latest model and store the predictions.

    python -m kxp.ml.predict --series KXHIGHNY

Shows two edges:
  * fair edge       = model_prob - market mid      (is the market "wrong"?)
  * executable edge = what you'd keep after paying the ask/bid and the fee
Only the second one is money. Statistical edge is NOT arbitrage: you can be
right on average and still lose any single trade.
"""
from __future__ import annotations

import argparse
import datetime as dt
from decimal import Decimal

import joblib
import pandas as pd
import psycopg

from .. import db
from ..rest import KalshiREST
from .features import features_from_candles
from .metrics import taker_fee


def latest_model(conn: psycopg.Connection):
    r = conn.execute("SELECT model_id, path, metrics FROM model_runs ORDER BY created_at DESC LIMIT 1").fetchone()
    if not r:
        raise SystemExit("no model yet: run python -m kxp.ml.train first")
    return r["model_id"], joblib.load(r["path"]), r["metrics"]


def candles_df(raw: list[dict]) -> pd.DataFrame:
    def f(x):
        return float(x) if x not in (None, "") else None
    return pd.DataFrame([{
        "end_ts": dt.datetime.fromtimestamp(c["end_period_ts"], dt.timezone.utc),
        "yes_bid_close": f((c.get("yes_bid") or {}).get("close_dollars")),
        "yes_ask_close": f((c.get("yes_ask") or {}).get("close_dollars")),
        "volume": f(c.get("volume_fp")), "open_interest": f(c.get("open_interest_fp")),
    } for c in raw], columns=["end_ts", "yes_bid_close", "yes_ask_close", "volume", "open_interest"])


def score_market(model, market: dict, candles: pd.DataFrame, now: dt.datetime) -> dict | None:
    ts = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))  # noqa: E731
    f = features_from_candles(candles, now, ts(market["open_time"]), ts(market["close_time"]))
    if f is None:
        return None
    p = float(model.predict(pd.DataFrame([f]))[0])
    bid, ask = f["_bid"], f["_ask"]
    yes_edge = p - ask - taker_fee(ask)
    no_edge = (1 - p) - (1 - bid) - taker_fee(1 - bid)
    return {"ticker": market["ticker"], "title": market.get("title", ""), "model_prob": p, "mid": f["mid"],
            "bid": bid, "ask": ask, "fair_edge": p - f["mid"],
            "best_side": "YES" if yes_edge >= no_edge else "NO", "exec_edge": max(yes_edge, no_edge)}


def store(conn, model_id: str, rows: list[dict], now: dt.datetime) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO predictions (model_id, ticker, asof, model_prob, market_mid, yes_ask, yes_bid)
               VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            [(model_id, r["ticker"], now, Decimal(f"{r['model_prob']:.4f}"), Decimal(f"{r['mid']:.4f}"),
              Decimal(f"{r['ask']:.4f}"), Decimal(f"{r['bid']:.4f}")) for r in rows])
    conn.commit()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--series", required=True)
    ap.add_argument("--limit", type=int, default=50)
    a = ap.parse_args()
    api = KalshiREST()
    now = dt.datetime.now(dt.timezone.utc)
    with db.connect() as conn:
        model_id, model, m = latest_model(conn)
        print(f"model {model_id}: test brier skill vs market {m['brier_skill_vs_market']:+.2%}")
        out = []
        for mk in list(api.markets(series_ticker=a.series, status="open"))[: a.limit]:
            raw = api.candlesticks(a.series, mk["ticker"], int((now - dt.timedelta(days=7)).timestamp()),
                                   int(now.timestamp()), 60)
            r = score_market(model, mk, candles_df(raw), now)
            if r:
                out.append(r)
        store(conn, model_id, out, now)
    out.sort(key=lambda r: -r["exec_edge"])
    print(f"{'ticker':34s} {'model':>6s} {'mid':>6s} {'fair':>7s} {'side':>4s} {'exec':>7s}")
    for r in out:
        print(f"{r['ticker'][:34]:34s} {r['model_prob']:6.3f} {r['mid']:6.3f} {r['fair_edge']:+7.3f} "
              f"{r['best_side']:>4s} {r['exec_edge']:+7.3f}")


if __name__ == "__main__":
    main()
