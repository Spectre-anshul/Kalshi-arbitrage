import json
import pathlib
import re
from decimal import Decimal as D

import pytest

from kxp.exec import broker, risk
from kxp.exec.book import Book
from kxp.exec.risk import OrderRequest
from kxp.ml import dataset, synth, train
from kxp.web import create_app
from kxp import load_arb

from .conftest import TEST_URL

FIX = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_files(tmp_path, monkeypatch):
    monkeypatch.setattr(risk, "KILL_FILE", tmp_path / "KILL")
    monkeypatch.setattr(risk, "RISK_FILE", tmp_path / "risk.json")


@pytest.fixture
def seeded(conn):
    synth.generate(conn, n_markets=300, hours=96, seed=1)
    cm, rep, tr = train.fit(dataset.build(conn, 60), "logreg", "none")
    mid = train.save(conn, cm, rep, tr, "none")
    conn.execute("""INSERT INTO predictions (model_id, ticker, asof, model_prob, market_mid, yes_ask, yes_bid)
                    VALUES (%s, 'SYNTH-1', now(), 0.70, 0.60, 0.61, 0.59)""", (mid,))
    sig = [json.loads(l) for l in (FIX / "sig.jsonl").read_text().splitlines()]
    ep = [json.loads(l) for l in (FIX / "ep.jsonl").read_text().splitlines()]
    load_arb.load(conn, "rec1", "replay", sig, ep, "rec.jsonl", 250)
    book = Book.from_rest({"orderbook_fp": {"yes_dollars": [["0.4000", "10.00"]], "no_dollars": [["0.5500", "10.00"]]}})
    broker.submit(conn, OrderRequest("SYNTH-1", "yes", "buy", D(3), D("0.45")), "paper", book)
    conn.execute("""INSERT INTO agent_runs (run_id, question, llm_model, status, report, validation)
                    VALUES ('r1', 'Is SYNTH-1 mispriced?', 'test', 'done', %s, %s)""",
                 (json.dumps({"ticker": "SYNTH-1", "analysis_status": "statistical_candidate", "market_probability": 0.6,
                              "model_probability": 0.7, "estimated_edge": 0.07, "arbitrage_net_edge": None,
                              "contract_summary": "x", "supporting_evidence": [], "key_risks": ["r"],
                              "assumptions": [], "missing_information": ["m"], "recommendation": "monitor",
                              "explanation": "because"}),
                  json.dumps({"passed": False, "issues": ["quote not found"]})))
    conn.commit()
    return conn


def client(runner=None):
    app = create_app(TEST_URL, copilot_runner=runner)
    app.config["TESTING"] = True
    return app.test_client()


def csrf_of(c):
    html = c.get("/").get_data(as_text=True)
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


def test_every_page_renders_with_data(seeded):
    c = client()
    for path, must in [("/", "Top opportunities"), ("/opportunities", "yes_basket"), ("/markets?q=SYNTH-1", "SYNTH-1"),
                       ("/reports", "Is SYNTH-1 mispriced?"), ("/reports/r1", "quote not found"),
                       ("/backtests", "rec1"), ("/positions", "SYNTH-1"), ("/risk", "max_order_cost"),
                       ("/healthz", "ok")]:
        r = c.get(path)
        assert r.status_code == 200, path
        assert must in r.get_data(as_text=True), path


def test_opportunities_keep_the_two_kinds_apart(seeded):
    rows = client().get("/api/opportunities").get_json()
    types = {r["type"] for r in rows}
    assert types == {"arbitrage", "statistical"}
    stat = next(r for r in rows if r["type"] == "statistical")
    # After the fee, like the arbitrage rows' net_edge, so the two rank on the same footing:
    # 0.70 - 0.61 ask - ceil(0.07 x 0.61 x 0.39 = 0.0167) = 0.09 - 0.02 = 0.07
    assert D(stat["edge"]) == D("0.07")


def test_posts_need_csrf_and_kill_only_engages(seeded):
    c = client()
    assert c.post("/risk/kill", data={"reason": "x"}).status_code == 400
    r = c.post("/risk/kill", data={"reason": "drill", "csrf": csrf_of(c)})
    assert r.status_code == 302 and risk.kill_state(seeded)[0] is True
    page = c.get("/risk").get_data(as_text=True)
    assert "KILL SWITCH ENGAGED" in page and "kill off" in page   # no 'off' button in the UI


def test_ask_runs_the_copilot_and_shows_the_report(seeded):
    asked = []

    def fake(conn, q):
        asked.append(q)
        return {"run_id": "r1"}

    c = client(fake)
    r = c.post("/ask", data={"question": "Is SYNTH-1 mispriced?", "csrf": csrf_of(c)})
    assert asked == ["Is SYNTH-1 mispriced?"] and r.headers["Location"].endswith("/reports/r1")


def test_empty_database_still_renders(conn):
    c = client()
    for path in ["/", "/opportunities", "/markets", "/reports", "/backtests", "/positions?mode=live", "/risk"]:
        assert c.get(path).status_code == 200, path
