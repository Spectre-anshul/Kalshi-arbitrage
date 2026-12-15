import datetime as dt

import numpy as np
import pandas as pd

from kxp.ml import dataset, metrics, synth, train
from kxp.ml.features import features_from_candles

UTC = dt.timezone.utc


def test_no_lookahead():
    """Changing a candle AFTER asof must not change any feature."""
    t0 = dt.datetime(2026, 1, 1, tzinfo=UTC)
    c = pd.DataFrame({"end_ts": [t0 + dt.timedelta(hours=h) for h in range(1, 100)],
                      "yes_bid_close": 0.40, "yes_ask_close": 0.42, "volume": 10.0, "open_interest": 100.0})
    asof = t0 + dt.timedelta(hours=50)
    a = features_from_candles(c, asof, t0, t0 + dt.timedelta(hours=100))
    c2 = c.copy()
    c2.loc[c2["end_ts"] > asof, ["yes_bid_close", "yes_ask_close", "volume"]] = [0.90, 0.95, 9999.0]
    b = features_from_candles(c2, asof, t0, t0 + dt.timedelta(hours=100))
    assert a == b


def test_metrics_basics():
    y = np.array([1, 0, 1, 0])
    assert metrics.brier([0.5] * 4, y) == 0.25
    assert metrics.brier(y, y) == 0
    assert metrics.taker_fee(0.50) == 0.02  # 0.07*0.25 = 0.0175 -> rounds up to 2c
    assert metrics.ece([0.7] * 10, [1] * 7 + [0] * 3) < 1e-9


def test_time_split_keeps_future_out_of_training():
    t0 = dt.datetime(2026, 1, 1, tzinfo=UTC)
    df = pd.DataFrame({"event": [f"E{i}" for i in range(100)],
                       "close_time": [t0 + dt.timedelta(days=i) for i in range(100)], "y": [0, 1] * 50})
    tr, va, te = dataset.time_split(df)
    assert tr["close_time"].max() < va["close_time"].min() <= va["close_time"].max() < te["close_time"].min()


def test_models_learn_the_planted_bias(conn):
    synth.generate(conn, n_markets=900, hours=96, seed=3)
    df = dataset.build(conn, 60, horizons_h=(6, 24, 72))
    assert len(df) > 2000
    # ~300 markets in validation -> 'auto' skips calibration (too little data to learn it).
    cm, rep, tr = train.fit(df, "logreg")
    assert rep["calibration"] == "none"
    assert rep["brier_skill_vs_market"] > 0.03          # learned the planted bias
    assert rep["model"]["ece"] < rep["market"]["ece"]   # better calibrated than the market
    assert rep["trading"]["pnl"] > 0
    # XGBoost has far more freedom; on ~2,000 rows it should at least not be much worse.
    _, rep_x, _ = train.fit(df, "xgboost")
    assert rep_x["brier_skill_vs_market"] > -0.02
    model_id = train.save(conn, cm, rep, tr, rep["calibration"])
    assert conn.execute("SELECT count(*) AS n FROM model_runs WHERE model_id=%s", (model_id,)).fetchone()["n"] == 1


def test_predict_scores_an_open_market(conn):
    from kxp.ml import predict
    synth.generate(conn, n_markets=400, hours=96, seed=5)
    df = dataset.build(conn, 60)
    cm, rep, tr = train.fit(df, "logreg", "none")
    now = dt.datetime(2026, 6, 1, 12, tzinfo=UTC)
    raw = [{"end_period_ts": int((now - dt.timedelta(hours=h)).timestamp()),
            "yes_bid": {"close_dollars": "0.0800"}, "yes_ask": {"close_dollars": "0.1000"},
            "volume_fp": "30.00", "open_interest_fp": "280.00"} for h in range(48, 0, -1)]  # like SYNTH
    mk = {"ticker": "X", "open_time": "2026-05-29T00:00:00Z", "close_time": "2026-06-02T00:00:00Z"}
    r = predict.score_market(cm, mk, predict.candles_df(raw), now)
    assert abs(r["mid"] - 0.09) < 1e-9
    assert r["model_prob"] < r["mid"]  # learned: longshots are overpriced in SYNTH
    assert r["best_side"] == "NO"
