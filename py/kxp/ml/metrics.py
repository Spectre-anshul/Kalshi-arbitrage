"""How good is a probability? Three questions, three numbers.

* Brier score   = mean (p - y)^2.  Lower is better. Always-0.5 scores 0.25.
* Log loss      = punishes confident mistakes hard (p=0.99 and wrong is a disaster).
* Calibration   = when we say 70%, does it happen ~70% of the time? (ECE = average gap)

And the one that matters for trading: does the model beat THE MARKET's own
price on the same rows? If not, it has no edge, however good it looks alone.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FEE_RATE = 0.07  # Kalshi taker fee coefficient (see C++ fees.hpp)


def brier(p, y) -> float:
    p, y = np.asarray(p, float), np.asarray(y, float)
    return float(np.mean((p - y) ** 2))


def log_loss(p, y, eps=1e-6) -> float:
    p = np.clip(np.asarray(p, float), eps, 1 - eps)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def rps(p, y, groups, order) -> float:
    """Ranked probability score, averaged over groups (lower is better, 0 = perfect).

    For ordered outcomes like temperature brackets. Brier scores each bracket alone, so
    being one bracket off costs as much as being five off. RPS compares CUMULATIVE
    probabilities ("P(high <= 49F)", "P(high <= 51F)", ...) with what happened, so a
    near miss costs less than a far one:
        RPS = 1/(K-1) * sum_{k=1..K-1} (P_1 + ... + P_k  -  O_1 - ... - O_k)^2
    Each group's probabilities are rescaled to sum to 1 first (market mids sum to ~1.02).
    """
    df = pd.DataFrame({"p": np.asarray(p, float), "y": np.asarray(y, float), "g": list(groups),
                       "o": np.asarray(order, float)})
    scores = []
    for _, d in df.groupby("g"):
        d = d.sort_values("o")
        if len(d) < 2 or d["p"].sum() <= 0:
            continue
        cp = np.cumsum(d["p"].to_numpy() / d["p"].sum())[:-1]
        co = np.cumsum(d["y"].to_numpy())[:-1]
        scores.append(float(np.mean((cp - co) ** 2)))
    return float(np.mean(scores)) if scores else float("nan")


def calibration_table(p, y, bins: int = 10) -> list[dict]:
    p, y = np.asarray(p, float), np.asarray(y, float)
    edges = np.linspace(0, 1, bins + 1)
    rows = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & (p < hi) if hi < 1 else (p >= lo) & (p <= hi)
        if m.sum():
            rows.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": int(m.sum()),
                         "predicted": float(p[m].mean()), "actual": float(y[m].mean())})
    return rows


def ece(p, y, bins: int = 10) -> float:
    t = calibration_table(p, y, bins)
    n = sum(r["n"] for r in t)
    return float(sum(r["n"] * abs(r["predicted"] - r["actual"]) for r in t) / n) if n else 0.0


def taker_fee(price: float, mult: float = 1.0) -> float:
    """Per-contract taker fee, rounded up to the cent (pessimistic, like the C++ side).
    mult = the series' fee multiplier from Kalshi (series.fee_multiplier; 1 for most series)."""
    return float(np.ceil(mult * FEE_RATE * price * (1 - price) * 100 - 1e-9) / 100)


def trade_backtest(p, y, bid, ask, threshold: float = 0.03, mult=None) -> dict:
    """Buy 1 contract when the model's edge beats the price by `threshold` AFTER fees.
    YES at the ask if p - ask - fee > thr;  NO at (1 - bid) if (1-p) - (1-bid) - fee > thr."""
    p, y, bid, ask = map(lambda a: np.asarray(a, float), (p, y, bid, ask))
    mult = np.ones(len(p)) if mult is None else np.asarray(mult, float)  # per-row series fee multiplier
    pnl, n_trades = 0.0, 0
    pnls = []
    for pi, yi, b, a, m in zip(p, y, bid, ask, mult):
        if pi - a - taker_fee(a, m) > threshold:
            r = (1.0 if yi == 1 else 0.0) - a - taker_fee(a, m)
        elif (1 - pi) - (1 - b) - taker_fee(1 - b, m) > threshold:
            r = (1.0 if yi == 0 else 0.0) - (1 - b) - taker_fee(1 - b, m)
        else:
            continue
        n_trades += 1
        pnl += r
        pnls.append(r)
    se = float(np.std(pnls, ddof=1) / np.sqrt(len(pnls))) if len(pnls) > 1 else None
    return {"trades": n_trades, "pnl": round(pnl, 4),
            "pnl_per_trade": round(pnl / n_trades, 4) if n_trades else 0.0,
            "pnl_per_trade_se": round(se, 4) if se is not None else None}


def report(p, y, market_p, bid=None, ask=None, fee_mult=None) -> dict:
    out = {
        "n": int(len(y)),
        "model": {"brier": brier(p, y), "log_loss": log_loss(p, y), "ece": ece(p, y)},
        "market": {"brier": brier(market_p, y), "log_loss": log_loss(market_p, y), "ece": ece(market_p, y)},
    }
    out["brier_skill_vs_market"] = 1 - out["model"]["brier"] / out["market"]["brier"] if out["market"]["brier"] else 0.0
    if bid is not None and ask is not None:
        out["trading"] = trade_backtest(p, y, bid, ask, mult=fee_mult)
    return out
