"""Regression tests for bugs found by checking the pipeline against live Kalshi data."""
import datetime as dt
import pathlib
import subprocess
import sys

import httpx
import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression

from kxp import db
from kxp.ml import metrics, predict, train
from kxp.ml.model import Calibrated, normalize_exclusive
from kxp.rest import KalshiREST

from .conftest import fresh_db

PY_ROOT = pathlib.Path(__file__).resolve().parents[1]


# --- saved models must load in a process that never imported train.py -----------------
def test_saved_model_loads_without_train(tmp_path):
    assert train.Calibrated is Calibrated and Calibrated.__module__ == "kxp.ml.model"
    X = np.array([[0.1], [0.9], [0.2], [0.8]])
    cm = Calibrated("logreg", LogisticRegression().fit(X, [0, 1, 0, 1]), None, ["mid"])
    path = tmp_path / "m.joblib"
    joblib.dump(cm, path)
    # A fresh interpreter, like `python -m kxp.ml.predict` after `python -m kxp.ml.train`.
    out = subprocess.run([sys.executable, "-c", f"import joblib, sys; m = joblib.load({str(path)!r}); "
                          "print(type(m).__module__, 'kxp.ml.train' in sys.modules)"],
                         cwd=PY_ROOT, capture_output=True, text=True, check=True).stdout.split()
    assert out == ["kxp.ml.model", "False"]


def test_train_module_defines_no_pickled_classes():
    src = (PY_ROOT / "kxp" / "ml" / "train.py").read_text(encoding="utf-8")
    assert "class Calibrated" not in src and "class Platt" not in src


# --- exclusive brackets must sum to 1 --------------------------------------------------
def test_normalize_exclusive_sums_to_one_per_group():
    p = normalize_exclusive([0.2, 0.3, 0.1, 0.6, 0.6], ["A", "A", "A", "B", "B"], [True, True, True, False, False])
    assert abs(p[:3].sum() - 1) < 1e-12
    assert np.allclose(p[:3], [1 / 3, 1 / 2, 1 / 6])
    assert np.allclose(p[3:], [0.6, 0.6])  # not exclusive: untouched


def test_predict_rows_are_consistent_and_fee_aware():
    rows = [{"ticker": f"E-{i}", "event_ticker": "E", "title": "", "mid": m, "bid": m - 0.01, "ask": m + 0.01,
             "model_prob": p} for i, (p, m) in enumerate([(0.29, 0.455), (0.36, 0.46), (0.03, 0.085)])]
    out = predict.make_exclusive_consistent(rows, {"E"})
    assert abs(sum(r["model_prob"] for r in out) - 1) < 1e-9
    # raw sum was 0.68 -> every bracket looked overpriced; scaled, the first one is ~0.426
    r = out[0]
    assert abs(r["model_prob"] - 0.29 / 0.68) < 1e-9
    yes = r["model_prob"] - r["ask"] - metrics.taker_fee(r["ask"])
    no = (1 - r["model_prob"]) - (1 - r["bid"]) - metrics.taker_fee(1 - r["bid"])
    assert r["exec_edge"] == max(yes, no) and r["fair_edge"] == r["model_prob"] - r["mid"]


def test_whole_events_never_splits_an_event():
    mk = [{"ticker": f"{e}-{i}", "event_ticker": e} for e in ("A", "B", "C") for i in range(6)]
    assert [m["event_ticker"] for m in predict.whole_events(mk, 10)] == ["A"] * 6
    assert len(predict.whole_events(mk, 12)) == 12
    assert len(predict.whole_events(mk, 3)) == 6  # always at least one whole event


def test_train_evaluates_with_normalized_probabilities():
    class Const:  # predicts 0.2 for every bracket of a 3-bracket exclusive event
        def predict(self, df):
            return np.full(len(df), 0.2)
    df = pd.DataFrame({"event": ["E"] * 3 + ["F"] * 3, "horizon_h": [6] * 6,
                       "exclusive": [True] * 3 + [False] * 3})
    p = train.predict_rows(Const(), df)
    assert np.allclose(p[:3], 1 / 3) and np.allclose(p[3:], 0.2)


# --- fees honour the series multiplier --------------------------------------------------
def test_taker_fee_uses_series_multiplier():
    assert metrics.taker_fee(0.50) == 0.02            # 0.0175 -> 2c
    assert metrics.taker_fee(0.50, 0.5) == 0.01       # 0.00875 -> 1c
    assert metrics.taker_fee(0.50, 0.0) == 0.0        # fee-free series
    # same trade, cheaper series: P&L differs by exactly the fee difference
    a = metrics.trade_backtest([0.9], [1], [0.49], [0.50])
    b = metrics.trade_backtest([0.9], [1], [0.49], [0.50], mult=[0.5])
    assert a["trades"] == b["trades"] == 1 and abs((b["pnl"] - a["pnl"]) - 0.01) < 1e-9


# --- the REST client survives dropped connections ---------------------------------------
def test_rest_retries_dropped_connections_and_redirects():
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        if n["i"] == 1:
            raise httpx.ConnectError("connection reset", request=req)
        if n["i"] == 2:
            return httpx.Response(301)
        return httpx.Response(200, json={"series": {"ticker": "S"}})

    api = KalshiREST("https://fake/v2", transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert api.series("S") == {"ticker": "S"} and n["i"] == 3


def test_rest_gives_up_after_max_retries():
    def handler(req):
        raise httpx.ConnectError("down", request=req)
    api = KalshiREST("https://fake/v2", transport=httpx.MockTransport(handler), max_retries=2, sleep=lambda s: None)
    with pytest.raises(httpx.ConnectError):
        api.series("S")


# --- a failed migration must not hang the next test --------------------------------------
def test_failed_migration_releases_its_locks(conn, monkeypatch):
    conn.close()

    def broken_migrate(c):
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")  # takes locks
        c.execute("SELECT nonexistent_type_column::vector_that_does_not_exist")             # fails

    monkeypatch.setattr(db, "migrate", broken_migrate)
    with pytest.raises(Exception):
        fresh_db()
    monkeypatch.undo()
    t0 = dt.datetime.now()
    c = fresh_db()  # used to block forever on DROP SCHEMA
    c.close()
    assert (dt.datetime.now() - t0).total_seconds() < 10


# --- ranked probability score -----------------------------------------------------------
def test_rps_hand_example():
    # brackets low/mid/high, forecast 20/50/30, mid happened:
    # cumulative forecast 0.2, 0.7 vs cumulative outcome 0, 1 -> (0.04 + 0.09) / 2 = 0.065
    assert abs(metrics.rps([0.2, 0.5, 0.3], [0, 1, 0], ["E"] * 3, [1, 2, 3]) - 0.065) < 1e-12
    assert metrics.rps([0, 1, 0], [0, 1, 0], ["E"] * 3, [1, 2, 3]) == 0  # perfect


def test_rps_punishes_far_misses_more_than_brier_does():
    p = [1.0, 0.0, 0.0]  # all-in on the lowest bracket
    near = metrics.rps(p, [0, 1, 0], ["E"] * 3, [1, 2, 3])
    far = metrics.rps(p, [0, 0, 1], ["E"] * 3, [1, 2, 3])
    assert near == 0.5 and far == 1.0
    assert metrics.brier(p, [0, 1, 0]) == metrics.brier(p, [0, 0, 1])  # Brier can't tell them apart


def test_rps_uses_order_not_row_order_and_rescales():
    a = metrics.rps([0.2, 0.5, 0.3], [0, 1, 0], ["E"] * 3, [1, 2, 3])
    b = metrics.rps([0.3, 0.2, 0.5], [0, 0, 1], ["E"] * 3, [3, 1, 2])  # same thing, shuffled
    c = metrics.rps([0.4, 1.0, 0.6], [0, 1, 0], ["E"] * 3, [1, 2, 3])  # same thing, sums to 2
    assert abs(a - b) < 1e-12 and abs(a - c) < 1e-12


def test_ladder_rows_need_a_complete_ordered_ladder():
    from kxp.ml import dataset

    def ladder(event, rows, exclusive=True):
        return [{"event": event, "horizon_h": 6, "exclusive": exclusive, "strike_type": t,
                 "floor_strike": f, "cap_strike": c} for t, f, c in rows]
    full = [("less", None, 47), ("between", 47, 48), ("between", 49, 50), ("greater", 50, None)]
    gap = [("less", None, 47), ("between", 47, 48), ("greater", 52, None)]   # 49-51 missing
    no_top = [("less", None, 47), ("between", 47, 48), ("between", 49, 50)]
    df = pd.DataFrame(ladder("A", full) + ladder("B", gap) + ladder("C", no_top) + ladder("D", full, False))
    ok = dataset.ladder_rows(df)
    assert list(df[ok]["event"].unique()) == ["A"]
