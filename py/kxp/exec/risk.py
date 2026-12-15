"""The risk engine: the ONLY component allowed to say yes to an order.

Limits live in ~/.kalshi/risk.json (or KX_RISK_FILE), not in code, so you can
tighten them without a deploy. Two kill switches, on purpose:
  * a database flag (set by you, the CLI, or automatically by reconciliation)
  * a FILE (~/.kalshi/KILL): works even if the database is down or wrong.
Either one blocks every new order.
"""
from __future__ import annotations

import json
import os
import pathlib
from dataclasses import dataclass, fields
from decimal import Decimal

from psycopg.types.json import Jsonb

from .ledger import Portfolio

KILL_FILE = pathlib.Path(os.environ.get("KX_KILL_FILE", pathlib.Path.home() / ".kalshi" / "KILL"))
RISK_FILE = pathlib.Path(os.environ.get("KX_RISK_FILE", pathlib.Path.home() / ".kalshi" / "risk.json"))


@dataclass
class Limits:
    max_order_contracts: Decimal = Decimal("100")
    max_order_cost: Decimal = Decimal("50")            # dollars
    max_position_contracts: Decimal = Decimal("300")   # per market, either side
    max_total_at_risk: Decimal = Decimal("500")        # sum of cost of everything held
    max_daily_spend: Decimal = Decimal("250")
    min_price: Decimal = Decimal("0.02")               # avoid the dust at the edges
    max_price: Decimal = Decimal("0.98")
    live_max_order_cost: Decimal = Decimal("10")       # extra cap for real money

    @classmethod
    def load(cls) -> "Limits":
        if not RISK_FILE.exists():
            return cls()
        raw = json.loads(RISK_FILE.read_text())
        known = {f.name for f in fields(cls)}
        return cls(**{k: Decimal(str(v)) for k, v in raw.items() if k in known})


@dataclass
class OrderRequest:
    ticker: str
    side: str      # 'yes' | 'no'
    action: str    # 'buy' | 'sell'
    qty: Decimal
    limit_price: Decimal


def kill_state(conn) -> tuple[bool, str | None]:
    if KILL_FILE.exists():
        return True, f"kill file present: {KILL_FILE}"
    r = conn.execute("SELECT engaged, reason FROM kill_switch WHERE id=1").fetchone()
    return (bool(r["engaged"]), r["reason"]) if r else (False, None)


def set_kill(conn, engaged: bool, reason: str) -> None:
    conn.execute("UPDATE kill_switch SET engaged=%s, reason=%s, at=now() WHERE id=1", (engaged, reason))
    conn.execute("INSERT INTO risk_events (kind, detail) VALUES ('kill_switch', %s)",
                 (Jsonb({"engaged": engaged, "reason": reason}),))
    conn.commit()


def check(conn, o: OrderRequest, pf: Portfolio, mode: str, lim: Limits | None = None) -> list[str]:
    """Returns the list of violated rules. Empty list = approved."""
    lim = lim or Limits.load()
    v: list[str] = []
    killed, why = kill_state(conn)
    if killed:
        return [f"KILL SWITCH ENGAGED ({why})"]
    if mode == "live" and os.environ.get("KX_LIVE_TRADING") != "1":
        v.append("live trading is disabled (set KX_LIVE_TRADING=1 to allow sending)")
    if o.side not in ("yes", "no") or o.action not in ("buy", "sell"):
        v.append("bad side/action")
    if o.qty <= 0 or o.qty != o.qty.quantize(Decimal("0.01")):
        v.append("qty must be positive with at most 2 decimals")
    if not (lim.min_price <= o.limit_price <= lim.max_price):
        v.append(f"limit {o.limit_price} outside [{lim.min_price}, {lim.max_price}]")
    if o.qty > lim.max_order_contracts:
        v.append(f"qty {o.qty} > max_order_contracts {lim.max_order_contracts}")

    pos = pf.positions.get(o.ticker)
    if o.action == "buy":
        worst = o.qty * o.limit_price
        if worst > lim.max_order_cost:
            v.append(f"order cost up to ${worst} > max_order_cost ${lim.max_order_cost}")
        if mode == "live" and worst > lim.live_max_order_cost:
            v.append(f"order cost up to ${worst} > live_max_order_cost ${lim.live_max_order_cost}")
        if pf.cost_at_risk + worst > lim.max_total_at_risk:
            v.append(f"total at risk would be ${pf.cost_at_risk + worst} > ${lim.max_total_at_risk}")
        if pf.spent_today + worst > lim.max_daily_spend:
            v.append(f"today's spend would be ${pf.spent_today + worst} > ${lim.max_daily_spend}")
        signed = pos.signed if pos else Decimal(0)
        new = signed + o.qty if o.side == "yes" else signed - o.qty
        if abs(new) > lim.max_position_contracts:
            v.append(f"position would be {new} > max_position_contracts {lim.max_position_contracts}")
    else:
        held = (pos.yes_q if o.side == "yes" else pos.no_q) if pos else Decimal(0)
        if o.qty > held:
            v.append(f"can't sell {o.qty} {o.side}: only {held} held (no naked selling)")
    return v
