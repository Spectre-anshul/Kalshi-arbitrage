"""Features: turn a market's candle history, as of ONE moment, into numbers.

THE rule of this file: a feature may only use candles that ended at or before
`asof`. Using anything later is "look-ahead leakage": the model would look
brilliant in testing and be useless live. `test_no_lookahead` guards this.

The same function is used for training (asof = some time before close) and
live prediction (asof = now), so the model sees identical inputs in both.
"""
from __future__ import annotations

import math
from datetime import datetime

import pandas as pd

FEATURES = [
    "mid",            # (bid + ask) / 2: the market's own probability
    "spread",         # ask - bid: how uncertain / illiquid the market is
    "mid_logit",      # log(mid / (1-mid)): lets linear models treat 0.02->0.04 like 0.50->0.67
    "chg_24h",        # mid now - mid 24h ago: momentum
    "chg_72h",
    "vol_24h_log",    # log(1 + contracts traded in the last 24h)
    "oi_log",         # log(1 + open interest)
    "hours_to_close",
    "age_hours",      # how long the market has been open
    "longshot",       # 1 if mid < 0.15: lets trees spot the favourite-longshot bias quickly
]


def _mid_at(c: pd.DataFrame, t: datetime) -> float | None:
    rows = c[c["end_ts"] <= t]
    if rows.empty:
        return None
    r = rows.iloc[-1]
    return (r["yes_bid_close"] + r["yes_ask_close"]) / 2


def features_from_candles(candles: pd.DataFrame, asof: datetime, open_time: datetime,
                          close_time: datetime) -> dict | None:
    """candles: columns end_ts, yes_bid_close, yes_ask_close, volume, open_interest (floats).
    Returns None if there isn't enough clean data at `asof`."""
    c = candles[candles["end_ts"] <= asof].dropna(subset=["yes_bid_close", "yes_ask_close"])
    c = c[(c["yes_bid_close"] > 0) & (c["yes_ask_close"] < 1) & (c["yes_ask_close"] >= c["yes_bid_close"])]
    if c.empty:
        return None
    last = c.iloc[-1]
    bid, ask = float(last["yes_bid_close"]), float(last["yes_ask_close"])
    mid = (bid + ask) / 2
    m24 = _mid_at(c, asof - pd.Timedelta(hours=24))
    m72 = _mid_at(c, asof - pd.Timedelta(hours=72))
    vol24 = float(c[c["end_ts"] > asof - pd.Timedelta(hours=24)]["volume"].fillna(0).sum())
    oi = float(last["open_interest"]) if pd.notna(last["open_interest"]) else 0.0
    mid_c = min(max(mid, 0.005), 0.995)
    return {
        "mid": mid,
        "spread": ask - bid,
        "mid_logit": math.log(mid_c / (1 - mid_c)),
        "chg_24h": mid - m24 if m24 is not None else 0.0,
        "chg_72h": mid - m72 if m72 is not None else 0.0,
        "vol_24h_log": math.log1p(vol24),
        "oi_log": math.log1p(oi),
        "hours_to_close": (close_time - asof).total_seconds() / 3600,
        "age_hours": (asof - open_time).total_seconds() / 3600,
        "longshot": 1.0 if mid < 0.15 else 0.0,
        # not features, but needed to evaluate trades at this moment:
        "_bid": bid,
        "_ask": ask,
    }
