"""Kalshi public REST client (Python twin of the C++ KalshiClient).

Only public market data: no key needed. Retries 429 and 5xx with backoff.
"""
from __future__ import annotations

import time
from typing import Any, Iterator

import httpx

from . import config


class KalshiREST:
    def __init__(self, base_url: str | None = None, transport: httpx.BaseTransport | None = None,
                 max_retries: int = 5, sleep=time.sleep):
        self.base = (base_url or config.REST_BASE).rstrip("/")
        self.http = httpx.Client(timeout=20, transport=transport, headers={"Accept": "application/json"})
        self.max_retries = max_retries
        self.sleep = sleep  # injectable so tests don't actually wait

    def get(self, path: str, **params: Any) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        delay = 0.5
        for attempt in range(self.max_retries + 1):
            r = self.http.get(self.base + path, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == self.max_retries:
                    r.raise_for_status()
                self.sleep(delay)
                delay *= 2
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError("unreachable")

    def paginate(self, path: str, key: str, max_pages: int = 50, **params: Any) -> Iterator[dict]:
        cursor = None
        for _ in range(max_pages):
            page = self.get(path, cursor=cursor, **params)
            yield from page.get(key, [])
            cursor = page.get("cursor")
            if not cursor:
                return

    # ---- endpoints ----------------------------------------------------------
    def series(self, series_ticker: str) -> dict:
        return self.get(f"/series/{series_ticker}")["series"]

    def event(self, event_ticker: str) -> dict:
        return self.get(f"/events/{event_ticker}")

    def markets(self, **filters: Any) -> Iterator[dict]:
        return self.paginate("/markets", "markets", limit=1000, **filters)

    def historical_markets(self, **filters: Any) -> Iterator[dict]:
        """Markets settled before Kalshi's historical cutoff live under /historical."""
        return self.paginate("/historical/markets", "markets", limit=1000, **filters)

    def candlesticks(self, series_ticker: str, ticker: str, start_ts: int, end_ts: int,
                     period_min: int = 1440) -> list[dict]:
        """start_ts/end_ts are SECONDS. Falls back to /historical for old markets."""
        args = dict(start_ts=start_ts, end_ts=end_ts, period_interval=period_min)
        try:
            out = self.get(f"/series/{series_ticker}/markets/{ticker}/candlesticks", **args)
            if out.get("candlesticks"):
                return out["candlesticks"]
        except httpx.HTTPStatusError as e:
            if e.response.status_code not in (400, 404):
                raise
        return self.get(f"/historical/markets/{ticker}/candlesticks", **args).get("candlesticks", [])
