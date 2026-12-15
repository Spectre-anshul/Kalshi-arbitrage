"""Command line for Lesson 8.

  python -m kxp.exec.cli paper buy  TICKER yes 10 0.45      # IOC against the live book, on paper
  python -m kxp.exec.cli paper sell TICKER yes 10 0.40
  python -m kxp.exec.cli basket EVENT_TICKER 5               # paper-execute the engine's best basket
  python -m kxp.exec.cli positions [--mode live]
  python -m kxp.exec.cli settle                              # settle paper positions whose markets resolved
  python -m kxp.exec.cli kill on "reason" | kill off | kill status
  python -m kxp.exec.cli live buy TICKER yes 1 0.30          # queued: pending_approval
  python -m kxp.exec.cli approve ORDER_ID                    # YOU confirm; needs KX_LIVE_TRADING=1, KX_KEY_ID, KX_KEY_PATH
  python -m kxp.exec.cli reconcile
"""
from __future__ import annotations

import argparse
import getpass
import os
from decimal import Decimal

from .. import db
from ..agent.tools import run_cpp_event_arb
from ..rest import KalshiREST
from . import broker, ledger, reconcile, risk
from .book import Book
from .risk import OrderRequest


def live_client():
    from .live import LiveClient, Signer
    kid, path = os.environ.get("KX_KEY_ID"), os.environ.get("KX_KEY_PATH")
    if not kid or not path:
        raise SystemExit("set KX_KEY_ID and KX_KEY_PATH for live commands")
    return LiveClient(Signer(kid, path))


def book_for(api: KalshiREST, ticker: str) -> Book:
    return Book.from_rest(api.get(f"/markets/{ticker}/orderbook"))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("paper", "live"):
        p = sub.add_parser(name)
        p.add_argument("action", choices=["buy", "sell"])
        p.add_argument("ticker")
        p.add_argument("side", choices=["yes", "no"])
        p.add_argument("qty", type=Decimal)
        p.add_argument("limit", type=Decimal)
    b = sub.add_parser("basket")
    b.add_argument("event")
    b.add_argument("qty", type=Decimal)
    b.add_argument("--no-unwind", action="store_true")
    ps = sub.add_parser("positions")
    ps.add_argument("--mode", default="paper", choices=["paper", "live"])
    sub.add_parser("settle")
    k = sub.add_parser("kill")
    k.add_argument("state", choices=["on", "off", "status"])
    k.add_argument("reason", nargs="?", default="manual")
    a_ = sub.add_parser("approve")
    a_.add_argument("order_id", type=int)
    sub.add_parser("reconcile")
    a = ap.parse_args()

    api = KalshiREST()
    with db.connect() as conn:
        db.migrate(conn)
        if a.cmd in ("paper", "live"):
            o = OrderRequest(a.ticker.upper(), a.side, a.action, a.qty, a.limit)
            print(broker.submit(conn, o, a.cmd, book_for(api, o.ticker) if a.cmd == "paper" else None))
        elif a.cmd == "basket":
            res = run_cpp_event_arb(a.event.upper())
            live = [x for x in res.get("baskets", []) if x["verdict"] != "REJECTED"]
            if not live:
                raise SystemExit(f"engine found no basket: {res.get('error') or 'all REJECTED'}")
            best = max(live, key=lambda x: Decimal(x["net_edge"]))
            side = "yes" if best["kind"] == "yes_basket" else "no"
            legs = [(l["ticker"], side) for l in best["legs"]]
            maxp = {l["ticker"]: Decimal(l["worst_px"]) for l in best["legs"]}
            books = {t: book_for(api, t) for t, _ in legs}
            print(broker.execute_basket(conn, legs, a.qty, books, maxp, unwind=not a.no_unwind))
        elif a.cmd == "positions":
            pf = ledger.load(conn, a.mode)
            print(f"{'ticker':34s} {'pos':>8s} {'at risk':>9s} {'realized':>9s} {'unrealized':>10s}")
            for t, p in sorted(pf.positions.items()):
                if p.signed == 0 and p.realized == 0:
                    continue
                unreal = Decimal(0)
                if p.signed != 0:
                    bk = book_for(api, t)
                    unreal = p.unrealized(bk.best_bid("yes"), bk.best_bid("no"))
                print(f"{t[:34]:34s} {p.signed:>8} {p.cost_at_risk:>9.2f} {p.realized:>9.2f} {unreal:>10.2f}")
            print(f"total at risk ${pf.cost_at_risk:.2f} | realized ${pf.realized:.2f} | spent today ${pf.spent_today:.2f}")
        elif a.cmd == "settle":
            for t, p in ledger.load(conn, "paper").positions.items():
                if p.signed != 0:
                    res = api.get(f"/markets/{t}")["market"].get("result", "")
                    if res in ("yes", "no"):
                        print(t, res, "payout", broker.settle_paper(conn, t, res))
        elif a.cmd == "kill":
            if a.state == "status":
                print(risk.kill_state(conn))
            else:
                risk.set_kill(conn, a.state == "on", a.reason)
                print("kill switch", a.state)
        elif a.cmd == "approve":
            r = conn.execute("SELECT * FROM orders WHERE order_id=%s", (a.order_id,)).fetchone()
            if not r:
                raise SystemExit("no such order")
            print(f"LIVE ORDER {r['order_id']}: {r['action']} {r['qty']} {r['side'].upper()} {r['ticker']} "
                  f"limit {r['limit_price']} (max ${r['qty'] * r['limit_price']:.2f})")
            if input("type the ticker to confirm: ").strip().upper() != r["ticker"]:
                raise SystemExit("not confirmed")
            print(broker.approve(conn, a.order_id, getpass.getuser(), live_client()))
        elif a.cmd == "reconcile":
            diffs = reconcile.run(conn, live_client())
            print("OK: positions match" if not diffs else f"MISMATCH (kill switch engaged): {diffs}")


if __name__ == "__main__":
    main()
