import json
import os
from decimal import Decimal as D

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from kxp.exec import broker, fees, ledger, live, reconcile, risk
from kxp.exec.book import Book
from kxp.exec.risk import OrderRequest

# YES bids 0.40 x 10, 0.38 x 20 | NO bids 0.55 x 5, 0.53 x 50   => YES asks 0.45 x 5, 0.47 x 50
BOOK = Book.from_rest({"orderbook_fp": {"yes_dollars": [["0.4000", "10.00"], ["0.3800", "20.00"]],
                                        "no_dollars": [["0.5300", "50.00"], ["0.5500", "5.00"]]}})


@pytest.fixture(autouse=True)
def isolated_files(tmp_path, monkeypatch):
    monkeypatch.setattr(risk, "KILL_FILE", tmp_path / "KILL")
    monkeypatch.setattr(risk, "RISK_FILE", tmp_path / "risk.json")
    monkeypatch.delenv("KX_LIVE_TRADING", raising=False)
    return tmp_path


def buy(conn, side, qty, limit, t="M1", book=BOOK):
    return broker.submit(conn, OrderRequest(t, side, "buy", D(qty), D(limit)), "paper", book)


def test_fee_matches_cpp_rounding():
    assert fees.order_fee([(D("0.33"), D("1"))]) == D("0.02")   # 1.5c -> 2c (Lesson 2's example)
    assert fees.order_fee([(D("0.50"), D("100"))]) == D("1.75")


def test_ioc_walks_levels_respects_limit_and_cancels_rest(conn):
    r = buy(conn, "yes", "20", "0.46")          # only the 0.45 level crosses
    assert r["status"] == "partially_filled" and r["filled"] == D("5") and r["avg_price"] == D("0.45")
    r = buy(conn, "yes", "20", "0.47")          # the paper book is a fixed snapshot: 5 @0.45 + 15 @0.47
    assert r["filled"] == D("20") and r["avg_price"] == (5 * D("0.45") + 15 * D("0.47")) / 20


def test_netting_and_settlement_pnl(conn):
    buy(conn, "yes", "5", "0.45")                # 5 YES @0.45 = 2.25 + fee
    buy(conn, "no", "5", "0.60")                 # 5 NO  @0.60 (hits YES bid 0.40) -> nets to 0, pays $5
    p = ledger.load(conn, "paper").positions["M1"]
    assert p.signed == 0 and p.cost_at_risk == 0
    fee_total = fees.order_fee([(D("0.45"), D(5))]) + fees.order_fee([(D("0.60"), D(5))])
    assert p.realized == D(5) - D("2.25") - D("3.00") - fee_total
    buy(conn, "yes", "4", "0.45")
    broker.settle_paper(conn, "M1", "yes")
    p = ledger.load(conn, "paper").positions["M1"]
    assert p.signed == 0
    assert p.realized == D(5) - D("2.25") - D("3.00") - fee_total + (4 - 4 * D("0.45")) - fees.order_fee([(D("0.45"), D(4))])


def test_risk_limits_and_no_naked_selling(conn, isolated_files):
    (isolated_files / "risk.json").write_text(json.dumps({"max_order_cost": 5, "max_position_contracts": 8}))
    r = buy(conn, "yes", "20", "0.47")
    assert r["status"] == "rejected" and any("max_order_cost" in v for v in r["violations"])
    assert buy(conn, "yes", "5", "0.45")["status"] == "filled"
    r = buy(conn, "yes", "5", "0.47")
    assert any("max_position_contracts" in v for v in r["violations"])
    r = broker.submit(conn, OrderRequest("M1", "no", "sell", D(1), D("0.50")), "paper", BOOK)
    assert any("no naked selling" in v for v in r["violations"])
    r = buy(conn, "yes", "1", "0.99")
    assert any("outside" in v for v in r["violations"])
    n = conn.execute("SELECT count(*) AS n FROM risk_events WHERE kind='rejected'").fetchone()["n"]
    assert n == 4


def test_both_kill_switches_block_everything(conn, isolated_files):
    risk.set_kill(conn, True, "test")
    assert "KILL SWITCH" in buy(conn, "yes", "1", "0.45")["violations"][0]
    risk.set_kill(conn, False, "")
    (isolated_files / "KILL").touch()          # the file works even if the DB says "off"
    assert "kill file" in buy(conn, "yes", "1", "0.45")["violations"][0]


def test_basket_legging_is_detected_and_unwound(conn):
    thin = Book.from_rest({"orderbook_fp": {"yes_dollars": [["0.2000", "50.00"]], "no_dollars": [["0.7000", "3.00"]]}})
    deep = Book.from_rest({"orderbook_fp": {"yes_dollars": [["0.2000", "50.00"]], "no_dollars": [["0.7000", "50.00"]]}})
    out = broker.execute_basket(conn, [("A", "yes"), ("B", "yes")], D(10), {"A": thin, "B": deep},
                                {"A": D("0.30"), "B": D("0.30")})
    assert out["hedged_qty"] == D(3) and out["excess"] == {"B": D(7)}
    assert out["status"] == "unwound" and out["unwound"]["B"]["filled"] == D(7)
    pf = ledger.load(conn, "paper")
    assert pf.positions["A"].signed == pf.positions["B"].signed == D(3)   # balanced again
    assert pf.positions["B"].realized < 0                                 # unwinding cost money: that's legging risk


def test_live_orders_wait_for_a_human_then_recheck(conn, monkeypatch):
    sent = []

    class FakeClient:
        def create_order(self, *a):
            sent.append(a)
            return {"order_id": "ex-1", "fill_count": "2.00", "remaining_count": "0.00",
                    "average_fill_price": "0.4000", "average_fee_paid": "0.0168", "ts_ms": 1}

    r = broker.submit(conn, OrderRequest("M1", "no", "buy", D(2), D("0.62")), "live")
    assert r["status"] == "pending_approval" and sent == []
    # approval while live trading is OFF is refused
    assert broker.approve(conn, r["order_id"], "me", FakeClient())["status"] == "rejected"
    r = broker.submit(conn, OrderRequest("M1", "no", "buy", D(2), D("0.62")), "live")
    monkeypatch.setenv("KX_LIVE_TRADING", "1")
    res = broker.approve(conn, r["order_id"], "me", FakeClient())
    assert res["status"] == "filled" and len(sent) == 1
    f = conn.execute("SELECT price FROM fills WHERE mode='live'").fetchone()
    assert f["price"] == D("0.6000")   # NO price = 1 - YES fill price 0.40
    assert ledger.load(conn, "live").positions["M1"].signed == D(-2)


def test_v2_translation():
    assert live.to_v2("yes", "buy", D("0.45")) == ("bid", D("0.45"))
    assert live.to_v2("no", "buy", D("0.60")) == ("ask", D("0.40"))
    assert live.to_v2("yes", "sell", D("0.50")) == ("ask", D("0.50"))
    assert live.to_v2("no", "sell", D("0.30")) == ("bid", D("0.70"))


@pytest.mark.parametrize("kind", ["rsa", "ed25519"])
def test_python_signer_verifies(tmp_path, kind):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048) if kind == "rsa" else ed25519.Ed25519PrivateKey.generate()
    pem = tmp_path / "k.pem"
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    s = live.Signer("kid", str(pem))
    h = s.headers("GET", "https://x/trade-api/v2/portfolio/positions?limit=5")
    msg = (h["KALSHI-ACCESS-TIMESTAMP"] + "GET/trade-api/v2/portfolio/positions").encode()
    import base64
    sig = base64.b64decode(h["KALSHI-ACCESS-SIGNATURE"])
    if kind == "rsa":
        key.public_key().verify(sig, msg, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                      salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
    else:
        key.public_key().verify(sig, msg)


def test_live_client_sends_v2_body_and_reconcile_trips_kill(conn, tmp_path):
    key = ed25519.Ed25519PrivateKey.generate()
    pem = tmp_path / "k.pem"
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    seen = {}

    def handler(req: httpx.Request):
        if req.method == "POST":
            seen["body"] = json.loads(req.content)
            seen["path"] = req.url.path
            return httpx.Response(201, json={"order_id": "o1", "fill_count": "0.00", "remaining_count": "0.00", "ts_ms": 1})
        return httpx.Response(200, json={"market_positions": [{"ticker": "M9", "position_fp": "-3.00"}], "cursor": ""})

    c = live.LiveClient(live.Signer("kid", str(pem)), "https://x/trade-api/v2", httpx.MockTransport(handler))
    c.create_order("M1", "no", "buy", D(2), D("0.62"), "cid-1")
    assert seen["path"] == "/trade-api/v2/portfolio/events/orders"
    assert seen["body"]["side"] == "ask" and seen["body"]["price"] == "0.3800" and seen["body"]["count"] == "2.00"
    diffs = reconcile.run(conn, c)          # we think we hold nothing, exchange says -3 on M9
    assert diffs == [{"ticker": "M9", "ours": "0", "exchange": "-3.00"}]
    assert risk.kill_state(conn)[0] is True
