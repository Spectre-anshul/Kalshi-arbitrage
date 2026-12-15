"""Load kx_replay / kx_live_arb output (JSON lines) into Postgres.

    ../build/kx_replay rec.jsonl --signals sig.jsonl --episodes ep.jsonl --latency-ms 250
    python -m kxp.load_arb --run-id rec1 --source replay --recording rec.jsonl \
        --latency-ms 250 --signals sig.jsonl --episodes ep.jsonl
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from decimal import Decimal

import psycopg

from . import db


def _ms(ms: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)


def load(conn: psycopg.Connection, run_id: str, source: str, signals: list[dict], episodes: list[dict],
         recording: str | None = None, latency_ms: int | None = None) -> None:
    with conn.transaction():  # all or nothing: never a half-loaded run
        conn.execute("DELETE FROM arb_runs WHERE run_id = %s", (run_id,))  # re-loading replaces
        conn.execute("INSERT INTO arb_runs (run_id, source, recording, latency_ms) VALUES (%s,%s,%s,%s)",
                     (run_id, source, recording, latency_ms))
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO arb_signals (run_id, ts, event_ticker, kind, verdict, top_cost, qty, net_edge, trigger)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                [(run_id, _ms(s["ts_ms"]), s["event"], s["kind"], s["verdict"], Decimal(s["top_cost"]),
                  Decimal(s["qty"]), Decimal(s["net_edge"]), s.get("trigger")) for s in signals])
            cur.executemany(
                """INSERT INTO arb_episodes (run_id, event_ticker, kind, start_ts, end_ts, duration_ms,
                                             max_net_edge, qty_at_max, updates)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                [(run_id, e["event"], e["kind"], _ms(e["start_ms"]), _ms(e["end_ms"]), e["duration_ms"],
                  Decimal(e["max_net_edge"]), Decimal(e["qty_at_max"]), e["updates"]) for e in episodes])


def summary(conn: psycopg.Connection, run_id: str, latency_ms: int) -> dict:
    return conn.execute(
        """SELECT count(*) AS episodes,
                  count(*) FILTER (WHERE duration_ms > %(lat)s) AS catchable,
                  coalesce(sum(max_net_edge) FILTER (WHERE duration_ms > %(lat)s), 0) AS catchable_edge,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) AS median_ms
           FROM arb_episodes WHERE run_id = %(run)s""",
        {"lat": latency_ms, "run": run_id}).fetchone()


def _read(path: str | None) -> list[dict]:
    if not path:
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--source", choices=["live", "replay"], default="replay")
    ap.add_argument("--recording")
    ap.add_argument("--latency-ms", type=int, default=250)
    ap.add_argument("--signals")
    ap.add_argument("--episodes")
    a = ap.parse_args()
    with db.connect() as conn:
        db.migrate(conn)
        load(conn, a.run_id, a.source, _read(a.signals), _read(a.episodes), a.recording, a.latency_ms)
        print(summary(conn, a.run_id, a.latency_ms))


if __name__ == "__main__":
    main()
