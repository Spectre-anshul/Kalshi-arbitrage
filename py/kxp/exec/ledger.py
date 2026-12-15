"""Positions and P&L, rebuilt from fills every time (fills are the truth).

Kalshi nets YES against NO: holding 1 YES + 1 NO of the same market is a
guaranteed $1, so the exchange pays it out immediately. We do the same, which
keeps our numbers comparable with the exchange's `position_fp`
(positive = YES contracts, negative = NO contracts).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

Z = Decimal("0")


@dataclass
class Position:
    ticker: str
    yes_q: Decimal = Z
    yes_cost: Decimal = Z
    no_q: Decimal = Z
    no_cost: Decimal = Z
    realized: Decimal = Z
    fees: Decimal = Z
    settled: bool = False

    @property
    def signed(self) -> Decimal:
        return self.yes_q - self.no_q

    @property
    def cost_at_risk(self) -> Decimal:
        """Worst case for a binary contract = everything you paid for what you still hold."""
        return self.yes_cost + self.no_cost

    def _reduce(self, side: str, q: Decimal) -> Decimal:
        """Remove q contracts at average cost; returns the cost removed."""
        held = self.yes_q if side == "yes" else self.no_q
        cost = self.yes_cost if side == "yes" else self.no_cost
        if q > held:
            raise ValueError(f"{self.ticker}: selling {q} {side} but only {held} held")
        removed = (cost * q / held) if held else Z
        if side == "yes":
            self.yes_q, self.yes_cost = held - q, cost - removed
        else:
            self.no_q, self.no_cost = held - q, cost - removed
        return removed

    def apply(self, side: str, action: str, q: Decimal, price: Decimal, fee: Decimal) -> None:
        self.fees += fee
        self.realized -= fee
        if action == "buy":
            if side == "yes":
                self.yes_q += q
                self.yes_cost += q * price
            else:
                self.no_q += q
                self.no_cost += q * price
        else:
            removed = self._reduce(side, q)
            self.realized += q * price - removed
        pairs = min(self.yes_q, self.no_q)  # netting
        if pairs > 0:
            c = self._reduce("yes", pairs) + self._reduce("no", pairs)
            self.realized += pairs - c

    def settle(self, result: str) -> Decimal:
        payout = self.yes_q if result == "yes" else self.no_q
        self.realized += payout - self.cost_at_risk
        self.yes_q = self.no_q = self.yes_cost = self.no_cost = Z
        self.settled = True
        return payout

    def unrealized(self, yes_bid: Decimal | None, no_bid: Decimal | None) -> Decimal:
        """Mark to what you could SELL for right now (bids), not the mid: honest, slightly pessimistic."""
        v = Z
        if self.yes_q:
            v += self.yes_q * (yes_bid or Z) - self.yes_cost
        if self.no_q:
            v += self.no_q * (no_bid or Z) - self.no_cost
        return v


@dataclass
class Portfolio:
    positions: dict[str, Position] = field(default_factory=dict)
    spent_today: Decimal = Z

    @property
    def cost_at_risk(self) -> Decimal:
        return sum((p.cost_at_risk for p in self.positions.values()), Z)

    @property
    def realized(self) -> Decimal:
        return sum((p.realized for p in self.positions.values()), Z)


def load(conn, mode: str) -> Portfolio:
    pf = Portfolio()
    today = dt.datetime.now(dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    events = conn.execute(
        """SELECT 'fill' AS k, ticker, side, action, qty, price, fee, ts, NULL AS result FROM fills WHERE mode=%(m)s
           UNION ALL
           SELECT 'settle', ticker, NULL, NULL, NULL, NULL, NULL, ts, result FROM settlements WHERE mode=%(m)s
           ORDER BY ts""", {"m": mode}).fetchall()
    for e in events:
        p = pf.positions.setdefault(e["ticker"], Position(e["ticker"]))
        if e["k"] == "fill":
            p.apply(e["side"], e["action"], e["qty"], e["price"], e["fee"])
            if e["action"] == "buy" and e["ts"] >= today:
                pf.spent_today += e["qty"] * e["price"] + e["fee"]
        else:
            p.settle(e["result"])
    return pf
