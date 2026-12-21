"""Build the training table from Postgres: one row per (market, horizon).

For each settled market and each horizon h (e.g. 24h, 72h before close) we
compute features AS OF close - h, and the label = 1 if it resolved YES.
"""
from __future__ import annotations

from datetime import timedelta

import pandas as pd
import psycopg

from .features import features_from_candles

DEFAULT_HORIZONS_H = (6, 24, 72)


def load_candles(conn: psycopg.Connection, period_min: int) -> pd.DataFrame:
    rows = conn.execute(
        """SELECT ticker, end_ts, yes_bid_close::float8 AS yes_bid_close, yes_ask_close::float8 AS yes_ask_close,
                  volume::float8 AS volume, open_interest::float8 AS open_interest
           FROM candles WHERE period_min = %s ORDER BY ticker, end_ts""", (period_min,)).fetchall()
    return pd.DataFrame(rows, columns=["ticker", "end_ts", "yes_bid_close", "yes_ask_close", "volume", "open_interest"])


def build(conn: psycopg.Connection, period_min: int = 60, horizons_h=DEFAULT_HORIZONS_H) -> pd.DataFrame:
    markets = conn.execute(
        """SELECT m.ticker, m.series_ticker, m.event_ticker, m.open_time, m.close_time, m.result,
                  coalesce(e.mutually_exclusive, false) AS exclusive,
                  coalesce(s.taker_mult_milli, 1000) / 1000.0 AS fee_mult,
                  m.raw->>'strike_type' AS strike_type,
                  (m.raw->>'floor_strike')::float8 AS floor_strike, (m.raw->>'cap_strike')::float8 AS cap_strike
           FROM markets m
           LEFT JOIN events e ON e.event_ticker = m.event_ticker
           LEFT JOIN series s ON s.series_ticker = m.series_ticker
           WHERE m.result IN ('yes','no') AND m.open_time IS NOT NULL AND m.close_time IS NOT NULL""").fetchall()
    candles = load_candles(conn, period_min)
    by_ticker = {t: g for t, g in candles.groupby("ticker")}
    out = []
    for m in markets:
        c = by_ticker.get(m["ticker"])
        if c is None:
            continue
        for h in horizons_h:
            asof = m["close_time"] - timedelta(hours=h)
            if asof <= m["open_time"]:
                continue
            f = features_from_candles(c, asof, m["open_time"], m["close_time"])
            if f is None:
                continue
            f.update(ticker=m["ticker"], series=m["series_ticker"], event=m["event_ticker"], horizon_h=h,
                     exclusive=bool(m["exclusive"]), fee_mult=float(m["fee_mult"]),
                     strike_type=m["strike_type"], floor_strike=m["floor_strike"], cap_strike=m["cap_strike"],
                     asof=asof, close_time=m["close_time"], y=1 if m["result"] == "yes" else 0)
            out.append(f)
    return pd.DataFrame(out)


def time_split(df: pd.DataFrame, test_frac: float = 0.25, valid_frac: float = 0.2):
    """Split by CLOSE TIME, never randomly. Train on the past, test on the future,
    exactly like live use. A whole event stays on one side (its markets share one outcome)."""
    ev_close = df.groupby("event")["close_time"].max().sort_values()
    n = len(ev_close)
    test_events = set(ev_close.index[int(n * (1 - test_frac)):])
    rest = ev_close[~ev_close.index.isin(test_events)]
    valid_events = set(rest.index[int(len(rest) * (1 - valid_frac)):])
    test = df[df["event"].isin(test_events)]
    valid = df[df["event"].isin(valid_events)]
    train = df[~df["event"].isin(test_events | valid_events)]
    return train, valid, test


def ladder_rows(df: pd.DataFrame) -> pd.Series:
    """True for rows that belong to a COMPLETE, ordered bracket ladder: the brackets of one
    exclusive event at one horizon, running 'less' -> 'between'... -> 'greater' with no
    missing bracket in between. Only such groups form a full probability distribution,
    which the ranked probability score (metrics.rps) needs. Uses strikes only, never outcomes."""
    need = {"exclusive", "strike_type", "floor_strike", "cap_strike", "event", "horizon_h"}
    if df.empty or not need <= set(df.columns):
        return pd.Series(False, index=df.index)
    ok = pd.Series(False, index=df.index)
    for _, g in df[df["exclusive"]].groupby(["event", "horizon_h"]):
        g = g.sort_values("floor_strike", na_position="first")
        types = list(g["strike_type"])
        if len(g) < 2 or types[0] != "less" or types[-1] != "greater" or any(t != "between" for t in types[1:-1]):
            continue
        caps, floors = list(g["cap_strike"])[:-1], list(g["floor_strike"])[1:]
        # neighbours touch: next floor = previous cap (e.g. <47 | 47-48) or +1 (48 | 49-50, whole degrees)
        if all(c is not None and f is not None and 0 <= f - c <= 1 for c, f in zip(caps, floors)):
            ok[g.index] = True
    return ok
