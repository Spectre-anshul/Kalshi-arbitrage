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

from .. import collect, db
from ..rest import KalshiREST
from .features import features_from_candles
from .metrics import taker_fee
from .model import normalize_exclusive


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


def _with_edges(r: dict, p: float, fee_mult: float) -> dict:
    """Fill in model_prob and both edges. Only the executable edge (after the ask/bid AND the
    fee) is money; fair_edge just says whether the market looks wrong."""
    bid, ask = r["bid"], r["ask"]
    yes_edge = p - ask - taker_fee(ask, fee_mult)
    no_edge = (1 - p) - (1 - bid) - taker_fee(1 - bid, fee_mult)
    return dict(r, model_prob=p, fair_edge=p - r["mid"],
                best_side="YES" if yes_edge >= no_edge else "NO", exec_edge=max(yes_edge, no_edge))


def score_market(model, market: dict, candles: pd.DataFrame, now: dt.datetime, fee_mult: float = 1.0) -> dict | None:
    ts = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))  # noqa: E731
    f = features_from_candles(candles, now, ts(market["open_time"]), ts(market["close_time"]))
    if f is None:
        return None
    p = float(model.predict(pd.DataFrame([f]))[0])
    r = {"ticker": market["ticker"], "event_ticker": market.get("event_ticker"), "title": market.get("title", ""),
         "mid": f["mid"], "bid": f["_bid"], "ask": f["_ask"]}
    return _with_edges(r, p, fee_mult)


def make_exclusive_consistent(rows: list[dict], exclusive_events: set[str], fee_mult: float = 1.0) -> list[dict]:
    """Scale the brackets of each mutually exclusive event so their probabilities sum to 1
    (same rule the model was evaluated with in train.py), then recompute the edges."""
    p = normalize_exclusive([r["model_prob"] for r in rows], [r["event_ticker"] for r in rows],
                            [r["event_ticker"] in exclusive_events for r in rows])
    return [_with_edges(r, float(pi), fee_mult) for r, pi in zip(rows, p)]


def whole_events(markets: list[dict], limit: int) -> list[dict]:
    """Take markets event by event, so --limit never cuts an event's brackets in half
    (a partial event can't be made to sum to 1). Always keeps at least one event."""
    by_event: dict[str, list[dict]] = {}
    for m in markets:
        by_event.setdefault(m.get("event_ticker"), []).append(m)
    out: list[dict] = []
    for ms in by_event.values():
        if out and len(out) + len(ms) > limit:
            break
        out.extend(ms)
    return out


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
        series = api.series(a.series)
        collect.upsert_series(conn, series)
        fee_mult = float(series["fee_multiplier"]) if series.get("fee_multiplier") is not None else 1.0  # 0 = no fee
        markets = whole_events(list(api.markets(series_ticker=a.series, status="open")), a.limit)
        exclusive = set()
        for ev in {mk.get("event_ticker") for mk in markets} - {None}:
            e = api.event(ev)["event"]
            collect.upsert_event(conn, e)
            if e.get("mutually_exclusive"):
                exclusive.add(ev)
        out = []
        for mk in markets:
            collect.upsert_market(conn, mk, a.series)  # so the dashboard's Markets page can show it
            raw = api.candlesticks(a.series, mk["ticker"], int((now - dt.timedelta(days=7)).timestamp()),
                                   int(now.timestamp()), 60)
            r = score_market(model, mk, candles_df(raw), now, fee_mult)
            if r:
                out.append(r)
        out = make_exclusive_consistent(out, exclusive, fee_mult)
        store(conn, model_id, out, now)
    out.sort(key=lambda r: -r["exec_edge"])
    print(f"{'ticker':34s} {'model':>6s} {'mid':>6s} {'fair':>7s} {'side':>4s} {'exec':>7s}")
    for r in out:
        print(f"{r['ticker'][:34]:34s} {r['model_prob']:6.3f} {r['mid']:6.3f} {r['fair_edge']:+7.3f} "
              f"{r['best_side']:>4s} {r['exec_edge']:+7.3f}")


if __name__ == "__main__":
    main()
