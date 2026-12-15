"""Order-book helpers for fills (Python twin of the C++ OrderBook, Decimal only).

Kalshi publishes only BIDS. To BUY YES you hit NO bids: ask = 1 - NO bid.
To BUY NO you hit YES bids. To SELL YES you hit YES bids, to SELL NO, NO bids.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

ONE = Decimal("1")


@dataclass
class Book:
    yes_bids: list[tuple[Decimal, Decimal]]  # (price, qty), any order
    no_bids: list[tuple[Decimal, Decimal]]

    @classmethod
    def from_rest(cls, resp: dict) -> "Book":
        ob = resp.get("orderbook_fp", resp)
        side = lambda k: [(Decimal(p), Decimal(q)) for p, q in (ob.get(k) or [])]  # noqa: E731
        return cls(side("yes_dollars"), side("no_dollars"))

    def liquidity(self, side: str, action: str) -> list[tuple[Decimal, Decimal]]:
        """Levels you can trade against, best first, as (price of `side`, qty)."""
        if action == "buy":
            opp = self.no_bids if side == "yes" else self.yes_bids
            return sorted(((ONE - p, q) for p, q in opp), key=lambda x: x[0])
        own = self.yes_bids if side == "yes" else self.no_bids
        return sorted(own, key=lambda x: -x[0])

    def best_bid(self, side: str) -> Decimal | None:
        b = self.yes_bids if side == "yes" else self.no_bids
        return max((p for p, _ in b), default=None)
