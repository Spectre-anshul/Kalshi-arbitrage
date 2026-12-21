import json
import pathlib

import httpx

from kxp import collect, load_arb
from kxp.rest import KalshiREST

FIX = pathlib.Path(__file__).parent / "fixtures"


def fake_kalshi(calls: list):
    """A pretend Kalshi server: answers from dictionaries, records every request."""
    market = {"ticker": "KXT-1", "event_ticker": "KXT", "title": "Test", "status": "settled", "result": "yes",
              "open_time": "2026-01-01T00:00:00Z", "close_time": "2026-01-03T00:00:00Z",
              "settlement_ts": "2026-01-03T01:00:00Z", "rules_primary": "If X happens, resolves Yes."}
    old = dict(market, ticker="KXT-0", result="no", close_time="2025-06-01T00:00:00Z", open_time="2025-05-30T00:00:00Z")
    flaky = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        p = req.url.path.removeprefix("/v2")
        if p == "/series/KXT":
            flaky["n"] += 1
            if flaky["n"] == 1:
                return httpx.Response(429)  # first call is rate-limited: client must retry
            return httpx.Response(200, json={"series": {"ticker": "KXT", "title": "T", "category": "x",
                                                        "fee_multiplier": 0.5}})
        if p == "/markets":
            if req.url.params.get("cursor") == "c2":
                return httpx.Response(200, json={"markets": [], "cursor": ""})
            return httpx.Response(200, json={"markets": [market], "cursor": "c2"})
        if p == "/events/KXT":
            return httpx.Response(200, json={"event": {"event_ticker": "KXT", "series_ticker": "KXT", "title": "T",
                                                       "mutually_exclusive": True}, "markets": []})
        if p == "/historical/markets":
            return httpx.Response(200, json={"markets": [old], "cursor": ""})
        if p == "/series/KXT/markets/KXT-1/candlesticks":
            return httpx.Response(200, json={"candlesticks": [
                {"end_period_ts": 1767312000, "yes_bid": {"close_dollars": "0.4100"},
                 "yes_ask": {"close_dollars": "0.4300"}, "price": {"close_dollars": "0.4200"},
                 "volume_fp": "120.00", "open_interest_fp": "300.00"},
                {"end_period_ts": 1767398400, "yes_bid": {"close_dollars": "0.9000"},
                 "yes_ask": {"close_dollars": "0.9300"}, "price": {}, "volume_fp": "0.00",
                 "open_interest_fp": "310.00"}]})
        if p == "/series/KXT/markets/KXT-0/candlesticks":
            return httpx.Response(404)  # too old: must fall back to /historical
        if p == "/historical/markets/KXT-0/candlesticks":
            return httpx.Response(200, json={"candlesticks": [
                {"end_period_ts": 1748736000, "yes_bid": {"close_dollars": "0.1000"},
                 "yes_ask": {"close_dollars": "0.1200"}, "price": {"close_dollars": "0.1100"},
                 "volume_fp": "5.00", "open_interest_fp": "50.00"}]})
        return httpx.Response(404)

    return KalshiREST("https://fake/v2", transport=httpx.MockTransport(handler), sleep=lambda s: None)


def test_collect_series_end_to_end(conn):
    calls = []
    api = fake_kalshi(calls)
    out = collect.collect_series(conn, api, "KXT", period_min=1440, log=lambda *_: None)
    assert out == {"markets": 2, "candles": 3}
    assert calls.count("/v2/series/KXT") == 2  # retried after the 429
    assert "/v2/historical/markets/KXT-0/candlesticks" in calls

    ev = conn.execute("SELECT mutually_exclusive FROM events WHERE event_ticker='KXT'").fetchone()
    assert ev["mutually_exclusive"] is True  # the model needs this to make brackets sum to 1
    s = conn.execute("SELECT taker_mult_milli FROM series").fetchone()
    assert s["taker_mult_milli"] == 500
    rows = conn.execute("SELECT ticker, result FROM markets ORDER BY ticker").fetchall()
    assert [(r["ticker"], r["result"]) for r in rows] == [("KXT-0", "no"), ("KXT-1", "yes")]
    c = conn.execute("SELECT * FROM candles WHERE ticker='KXT-1' ORDER BY end_ts").fetchall()
    assert str(c[0]["yes_ask_close"]) == "0.4300"
    assert c[1]["price_close"] is None  # no trade that day stays NULL, not 0

    # Running again must not duplicate anything.
    collect.collect_series(conn, fake_kalshi([]), "KXT", period_min=1440, log=lambda *_: None)
    assert conn.execute("SELECT count(*) AS n FROM candles").fetchone()["n"] == 3


def test_load_replay_output(conn):
    signals = [json.loads(l) for l in (FIX / "sig.jsonl").read_text().splitlines()]
    episodes = [json.loads(l) for l in (FIX / "ep.jsonl").read_text().splitlines()]
    load_arb.load(conn, "t1", "replay", signals, episodes, "recording.jsonl", 250)
    s = load_arb.summary(conn, "t1", 250)
    assert s["episodes"] == 2 and s["catchable"] == 1
    assert str(s["catchable_edge"]) == "2.840000"
    load_arb.load(conn, "t1", "replay", signals, episodes)  # reload replaces, no duplicates
    assert conn.execute("SELECT count(*) AS n FROM arb_episodes").fetchone()["n"] == 2
