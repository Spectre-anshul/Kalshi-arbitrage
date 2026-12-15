"""Authenticated Kalshi client for REAL orders. Only broker.approve() uses it.

Signing = the same rule as C++ auth.cpp: sign(timestamp_ms + METHOD + path).
Orders use the V2 endpoint POST /portfolio/events/orders, where `side` is on
the YES leg: bid = buy YES, ask = sell YES. Buying NO at q is the same trade as
selling YES at 1 - q, so we translate.
"""
from __future__ import annotations

import base64
import time
import urllib.parse
from decimal import Decimal

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from .. import config


class Signer:
    def __init__(self, key_id: str, pem_path: str):
        self.key_id = key_id
        with open(pem_path, "rb") as f:
            self.key = serialization.load_pem_private_key(f.read(), password=None)

    def sign(self, msg: str) -> str:
        if isinstance(self.key, rsa.RSAPrivateKey):
            sig = self.key.sign(msg.encode(), padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                          salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
        elif isinstance(self.key, ed25519.Ed25519PrivateKey):
            sig = self.key.sign(msg.encode())
        else:
            raise ValueError("unsupported key type")
        return base64.b64encode(sig).decode()

    def headers(self, method: str, url: str) -> dict:
        ts = str(int(time.time() * 1000))
        path = urllib.parse.urlparse(url).path  # signed path has no query string
        return {"KALSHI-ACCESS-KEY": self.key_id, "KALSHI-ACCESS-TIMESTAMP": ts,
                "KALSHI-ACCESS-SIGNATURE": self.sign(ts + method + path)}


def to_v2(side: str, action: str, price: Decimal) -> tuple[str, Decimal]:
    """(our side/action/price of that side) -> (V2 'bid'|'ask', YES price)."""
    yes_price = price if side == "yes" else Decimal(1) - price
    buying_yes = (side == "yes") == (action == "buy")
    return ("bid" if buying_yes else "ask"), yes_price


class LiveClient:
    def __init__(self, signer: Signer, base_url: str | None = None, transport=None):
        self.signer, self.base = signer, (base_url or config.REST_BASE).rstrip("/")
        self.http = httpx.Client(timeout=15, transport=transport)

    def _req(self, method: str, path: str, **kw) -> dict:
        url = self.base + path
        r = self.http.request(method, url, headers=self.signer.headers(method, url), **kw)
        r.raise_for_status()
        return r.json()

    def create_order(self, ticker: str, side: str, action: str, qty: Decimal, price: Decimal,
                     client_order_id: str) -> dict:
        v2_side, yes_price = to_v2(side, action, price)
        body = {"ticker": ticker, "client_order_id": client_order_id, "side": v2_side,
                "count": f"{qty:.2f}", "price": f"{yes_price:.4f}", "time_in_force": "immediate_or_cancel",
                "self_trade_prevention_type": "taker_at_cross"}
        return self._req("POST", "/portfolio/events/orders", json=body)

    def positions(self) -> dict[str, Decimal]:
        out, cursor = {}, None
        while True:
            page = self._req("GET", "/portfolio/positions", params={k: v for k, v in
                                                                     {"limit": 1000, "cursor": cursor}.items() if v})
            for p in page.get("market_positions", []):
                out[p["ticker"]] = Decimal(p.get("position_fp") or "0")
            cursor = page.get("cursor")
            if not cursor:
                return out
