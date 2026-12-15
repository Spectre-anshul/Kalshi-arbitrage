"""Synthetic markets with a KNOWN mispricing, so you can see the pipeline work
before you have real data (and so tests run offline).

Each market has a hidden "true" log-odds L that random-walks hour by hour.
The outcome is drawn from the final L. The market quotes a price that is
too close to 50% (favourite-longshot bias): logit(price) = 0.6 x L.
A good model should learn to "stretch" prices back out. A model that can't
beat the market on THIS data has a bug.

    python -m kxp.ml.synth --markets 1500        # writes series 'SYNTH' into the DB
"""
from __future__ import annotations

import argparse
import datetime as dt
import math

import numpy as np
import psycopg
from psycopg.types.json import Jsonb

from .. import db


def _sig(x):
    return 1 / (1 + math.exp(-x))


def generate(conn: psycopg.Connection, n_markets: int = 1500, hours: int = 120, bias: float = 0.6,
             seed: int = 7, start: dt.datetime | None = None) -> None:
    rng = np.random.default_rng(seed)
    start = start or dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc)
    conn.execute("INSERT INTO series (series_ticker, title, category) VALUES ('SYNTH','Synthetic','test') "
                 "ON CONFLICT DO NOTHING")
    for i in range(n_markets):
        open_t = start + dt.timedelta(hours=6 * i)          # markets spread over time
        close_t = open_t + dt.timedelta(hours=hours)
        L = rng.normal(0, 1.6)
        rows = []
        for h in range(1, hours + 1):
            L += rng.normal(0, 0.06)
            mid = _sig(bias * L + rng.normal(0, 0.05))
            half = rng.uniform(0.005, 0.02)
            bid = round(max(0.01, mid - half), 2)
            ask = round(min(0.99, mid + half), 2)
            if ask <= bid:
                ask = min(0.99, bid + 0.01)
            rows.append((f"SYNTH-{i}", 60, open_t + dt.timedelta(hours=h), bid, ask, None,
                         float(rng.poisson(30)), float(200 + h)))
        y = rng.random() < _sig(L)
        t = f"SYNTH-{i}"
        conn.execute(
            """INSERT INTO markets (ticker, event_ticker, series_ticker, title, status, result, open_time,
                                    close_time, raw) VALUES (%s,%s,'SYNTH',%s,'settled',%s,%s,%s,%s)
               ON CONFLICT (ticker) DO NOTHING""",
            (t, f"SYNTHEV-{i}", f"Synthetic market {i}", "yes" if y else "no", open_t, close_t, Jsonb({})))
        with conn.cursor() as cur:
            cur.executemany("""INSERT INTO candles VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""", rows)
    conn.commit()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--markets", type=int, default=1500)
    a = ap.parse_args()
    with db.connect() as c:
        db.migrate(c)
        generate(c, a.markets)
        print(f"wrote {a.markets} synthetic markets (series SYNTH)")
