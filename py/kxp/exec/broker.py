"""Order flow for paper AND live. Same risk checks, same tables, different last step.

    paper: risk check -> simulate an immediate-or-cancel fill against a real order book
    live : risk check -> status 'pending_approval' -> a HUMAN runs `approve` ->
           risk check AGAIN (things change) -> kill switch check -> send to Kalshi
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from psycopg.types.json import Jsonb

from . import ledger, risk
from .book import Book
from .fees import order_fee
from .risk import OrderRequest

ONE = Decimal(1)


def _insert(conn, o: OrderRequest, mode: str, status: str, reason=None, source="manual", basket_id=None) -> int:
    return conn.execute(
        """INSERT INTO orders (client_order_id, mode, ticker, side, action, qty, limit_price, status, reason,
                               source, basket_id)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING order_id""",
        (uuid.uuid4().hex, mode, o.ticker, o.side, o.action, o.qty, o.limit_price, status, reason, source,
         basket_id)).fetchone()["order_id"]


def simulate_ioc(o: OrderRequest, book: Book) -> list[tuple[Decimal, Decimal]]:
    """Walk the book until the limit price or the quantity runs out. The rest is cancelled (IOC)."""
    fills, left = [], o.qty
    for px, q in book.liquidity(o.side, o.action):
        if left <= 0:
            break
        crosses = px <= o.limit_price if o.action == "buy" else px >= o.limit_price
        if not crosses:
            break
        take = min(q, left)
        fills.append((px, take))
        left -= take
    return fills


def _record_fills(conn, order_id: int, mode: str, o: OrderRequest, fills, fee: Decimal) -> Decimal:
    filled = sum((q for _, q in fills), Decimal(0))
    first = True
    for px, q in fills:  # the whole order's fee is booked on its first fill
        conn.execute("""INSERT INTO fills (order_id, mode, ticker, side, action, qty, price, fee)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                     (order_id, mode, o.ticker, o.side, o.action, q, px, fee if first else Decimal(0)))
        first = False
    status = "filled" if filled == o.qty else ("partially_filled" if filled > 0 else "cancelled")
    conn.execute("UPDATE orders SET status=%s, filled_qty=%s WHERE order_id=%s", (status, filled, order_id))
    return filled


def submit(conn, o: OrderRequest, mode: str, book: Book | None = None, source: str = "manual",
           basket_id: str | None = None, limits: risk.Limits | None = None) -> dict:
    pf = ledger.load(conn, mode)
    violations = risk.check(conn, o, pf, mode, limits)
    # A live order that fails ONLY because live is switched off is still queued for approval.
    blocking = [v for v in violations if not (mode == "live" and v.startswith("live trading is disabled"))]
    if blocking:
        oid = _insert(conn, o, mode, "rejected", "; ".join(blocking), source, basket_id)
        conn.execute("INSERT INTO risk_events (kind, detail) VALUES ('rejected', %s)",
                     (Jsonb({"order_id": oid, "violations": blocking}),))
        conn.commit()
        return {"order_id": oid, "status": "rejected", "violations": blocking}

    if mode == "live":
        oid = _insert(conn, o, mode, "pending_approval", None, source, basket_id)
        conn.commit()
        return {"order_id": oid, "status": "pending_approval"}

    assert book is not None, "paper orders need an order book to fill against"
    oid = _insert(conn, o, mode, "new", None, source, basket_id)
    fills = simulate_ioc(o, book)
    fee = order_fee(fills) if fills else Decimal(0)
    filled = _record_fills(conn, oid, mode, o, fills, fee)
    conn.commit()
    avg = (sum(p * q for p, q in fills) / filled) if filled else None
    return {"order_id": oid, "status": "filled" if filled == o.qty else ("partially_filled" if filled else "cancelled"),
            "filled": filled, "avg_price": avg, "fee": fee}


def approve(conn, order_id: int, who: str, client) -> dict:
    """Human approval for a live order. Everything is re-checked right before sending."""
    r = conn.execute("SELECT * FROM orders WHERE order_id=%s FOR UPDATE", (order_id,)).fetchone()
    if not r or r["status"] != "pending_approval":
        return {"error": f"order {order_id} is not pending approval"}
    o = OrderRequest(r["ticker"], r["side"], r["action"], r["qty"], r["limit_price"])
    violations = risk.check(conn, o, ledger.load(conn, "live"), "live")
    if violations:
        conn.execute("UPDATE orders SET status='rejected', reason=%s WHERE order_id=%s", ("; ".join(violations), order_id))
        conn.commit()
        return {"order_id": order_id, "status": "rejected", "violations": violations}
    conn.execute("UPDATE orders SET status='sent', approved_by=%s, approved_at=now() WHERE order_id=%s", (who, order_id))
    conn.commit()  # recorded as sent BEFORE the network call: if we crash, reconciliation finds out
    try:
        resp = client.create_order(o.ticker, o.side, o.action, o.qty, o.limit_price, r["client_order_id"])
    except Exception as e:
        conn.execute("UPDATE orders SET status='error', reason=%s WHERE order_id=%s", (str(e)[:500], order_id))
        conn.commit()
        return {"order_id": order_id, "status": "error", "error": str(e)}
    filled = Decimal(resp.get("fill_count") or "0")
    fills = []
    if filled > 0:
        yes_px = Decimal(resp["average_fill_price"])  # V2 reports prices on the YES leg
        fills = [(yes_px if o.side == "yes" else ONE - yes_px, filled)]
    fee = Decimal(resp.get("average_fee_paid") or "0") * filled
    conn.execute("UPDATE orders SET exchange_order_id=%s WHERE order_id=%s", (resp.get("order_id"), order_id))
    _record_fills(conn, order_id, "live", o, fills, fee.quantize(Decimal("0.0001")))
    conn.commit()
    return {"order_id": order_id, "status": "filled" if filled == o.qty else "partially_filled" if filled else "cancelled",
            "filled": filled, "exchange_order_id": resp.get("order_id")}


def execute_basket(conn, legs: list[tuple[str, str]], qty: Decimal, books: dict[str, Book],
                   max_prices: dict[str, Decimal], mode: str = "paper", unwind: bool = True) -> dict:
    """Buy `qty` of every leg (ticker, side). The danger is LEGGING: some legs fill,
    others don't, and you hold an unhedged position. We measure it and (optionally)
    sell back the excess so every leg ends with the same quantity."""
    if mode != "paper":
        return {"error": "basket execution is paper-only in this lesson"}
    basket_id = uuid.uuid4().hex[:10]
    # 1) pre-check the WHOLE basket against risk before sending any leg
    worst = sum(qty * max_prices[t] for t, _ in legs)
    pf = ledger.load(conn, mode)
    lim = risk.Limits.load()
    if pf.cost_at_risk + worst > lim.max_total_at_risk:
        return {"basket_id": basket_id, "status": "rejected",
                "violations": [f"basket at risk ${worst} would exceed max_total_at_risk"]}
    # 2) send legs
    results = {}
    for t, side in legs:
        results[t] = submit(conn, OrderRequest(t, side, "buy", qty, max_prices[t]), mode, books[t], "basket", basket_id)
    filled = {t: Decimal(r.get("filled", 0)) for t, r in results.items()}
    hedged = min(filled.values())
    excess = {t: f - hedged for t, f in filled.items() if f > hedged}
    out = {"basket_id": basket_id, "legs": results, "hedged_qty": hedged, "excess": excess, "unwound": {}}
    if excess:
        conn.execute("INSERT INTO risk_events (kind, detail) VALUES ('legging', %s)",
                     (Jsonb({"basket_id": basket_id, "filled": {k: str(v) for k, v in filled.items()}}),))
        conn.commit()
        if unwind:
            side_of = dict(legs)
            for t, x in excess.items():
                out["unwound"][t] = submit(conn, OrderRequest(t, side_of[t], "sell", x, risk.Limits.load().min_price),
                                           mode, books[t], "basket", basket_id)
    out["status"] = "complete" if not excess else ("unwound" if unwind else "legged")
    return out


def settle_paper(conn, ticker: str, result: str) -> Decimal:
    pf = ledger.load(conn, "paper")
    p = pf.positions.get(ticker)
    payout = (p.yes_q if result == "yes" else p.no_q) if p else Decimal(0)
    conn.execute("INSERT INTO settlements (mode, ticker, result, payout) VALUES ('paper',%s,%s,%s) "
                 "ON CONFLICT DO NOTHING", (ticker, result, payout))
    conn.commit()
    return payout
