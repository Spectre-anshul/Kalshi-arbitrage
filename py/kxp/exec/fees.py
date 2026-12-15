"""Kalshi taker fee, same rule as C++ fees.cpp: per fill to $0.0001 up, per order to $0.01 up."""
from __future__ import annotations

from decimal import ROUND_CEILING, Decimal


def fill_fee(price: Decimal, qty: Decimal, mult: Decimal = Decimal("1")) -> Decimal:
    return (mult * Decimal("0.07") * qty * price * (1 - price)).quantize(Decimal("0.0001"), ROUND_CEILING)


def order_fee(fills: list[tuple[Decimal, Decimal]], mult: Decimal = Decimal("1")) -> Decimal:
    return sum((fill_fee(p, q, mult) for p, q in fills), Decimal("0")).quantize(Decimal("0.01"), ROUND_CEILING)
