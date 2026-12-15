"""Reconciliation: do OUR books agree with the EXCHANGE's? If not, stop trading.

Causes in real life: a crash between sending an order and recording its fill,
a manual trade on the website, a bug in our netting. Any mismatch engages the
kill switch automatically: you don't trade on a position you don't understand.
"""
from __future__ import annotations

from decimal import Decimal

from psycopg.types.json import Jsonb

from . import ledger, risk


def compare(ours: dict[str, Decimal], theirs: dict[str, Decimal]) -> list[dict]:
    out = []
    for t in sorted(set(ours) | set(theirs)):
        a, b = ours.get(t, Decimal(0)), theirs.get(t, Decimal(0))
        if a != b:
            out.append({"ticker": t, "ours": str(a), "exchange": str(b)})
    return out


def run(conn, client) -> list[dict]:
    pf = ledger.load(conn, "live")
    ours = {t: p.signed for t, p in pf.positions.items() if p.signed != 0}
    diffs = compare(ours, {t: q for t, q in client.positions().items() if q != 0})
    if diffs:
        conn.execute("INSERT INTO risk_events (kind, detail) VALUES ('reconcile_mismatch', %s)", (Jsonb(diffs),))
        conn.commit()
        risk.set_kill(conn, True, f"reconciliation mismatch on {len(diffs)} market(s)")
    return diffs
